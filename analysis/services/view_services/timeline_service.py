"""Linha do tempo da propriedade no relatório impresso: uma foto de satélite
por ano, recortada em volta da área, com a vegetação nativa que o MapBiomas
mediu dentro dela no mesmo ano.

As fotos vêm do Microsoft Planetary Computer (público, sem chave), o mesmo
acervo do Landsat e do Sentinel-2 do mapa:

- até 2015: Landsat 4, 5, 7 e 8 (30 m; o primeiro ano útil é 1984);
- de 2016 em diante: Sentinel-2 (10 m).

Antes de 1984 não há imagem de satélite que sirva para uma propriedade.

A foto de cada ano é a passagem do satélite mais limpa dentro da
propriedade, de preferência na seca (junho a setembro), quando quase não há
nuvem no Tocantins e as fotos de anos diferentes ficam comparáveis. A nuvem
informada no catálogo vale para a cena inteira (185 km no Landsat), então
cada candidata é conferida na própria área pela máscara de qualidade que
vem com a cena.
"""
import base64
import hashlib
import io
import json
import logging
import math
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from django.core.cache import cache
from PIL import Image
from shapely.geometry import shape

from analysis.services.view_services import imagery_service as img
from analysis.services.view_services import land_use_service as lu
from analysis.services.view_services.imagery_service import ImageryError

logger = logging.getLogger(__name__)

ANO_MINIMO = img.LANDSAT_FIRST_YEAR
ANO_SENTINEL = 2016
# Sugeridos no relatório (mais o ano corrente); o usuário troca na tela.
ANOS_SUGERIDOS = (2000, 2004, 2008, 2010, 2016)
MAX_ANOS = 12

SECA = ('06-01', '09-30')
# Candidatas conferidas na área (as de menos nuvem na cena) e em paralelo.
MAX_CANDIDATAS = 8
CONFERENCIAS_EM_PARALELO = 4
# Tamanho da amostra da máscara de qualidade, em pixels por lado.
AMOSTRA_QA = 48
# Fração da propriedade com imagem limpa a partir da qual a busca para.
LIMPA = 0.98
# Na seca, basta isso para não trocar por uma foto da chuva mais limpa
# (a da seca é a comparável com os outros anos).
LIMPA_SECA = 0.95
# Abaixo disso, avisa que parte da área está encoberta ou sem imagem.
LIMPA_AVISO = 0.9
# Fração do recorte sem imagem a partir da qual a legenda avisa.
VAZIO_AVISO = 0.02
# Abaixo disso, a foto não serve: o ano fica sem imagem.
LIMPA_MINIMA = 0.4

# Recorte quadrado: a propriedade mais essa margem de cada lado (fração do
# maior lado), nunca menor que LADO_MINIMO_M no chão.
MARGEM = 0.25
LADO_MINIMO_M = 600
LADO_PX = 640

CACHE_VERSION = 1
CACHE_TTL = 30 * 24 * 60 * 60
# O ano corrente ainda ganha cena nova.
CACHE_TTL_ANO_CORRENTE = 24 * 60 * 60

LANDSAT = 'landsat'
SENTINEL2 = 'sentinel2'
SENSORES = {
    LANDSAT: {'colecao': img.LANDSAT_LEGACY_COLLECTION, 'qa': 'qa_pixel', 'resolucao': 30, 'nome': 'Landsat'},
    SENTINEL2: {'colecao': img.SENTINEL2_COLLECTION, 'qa': 'SCL', 'resolucao': 10, 'nome': 'Sentinel-2'},
}
PC_BBOX = 'https://planetarycomputer.microsoft.com/api/data/v1/item/bbox/{oeste},{sul},{leste},{norte}/{largura}x{altura}.{formato}'

# QA_PIXEL do Landsat (Collection 2): bit 0 sem dado, 1 nuvem dilatada,
# 2 cirrus, 3 nuvem, 4 sombra de nuvem.
LANDSAT_QA_RUIM = 0b11111
# SCL do Sentinel-2: 0 sem dado, 1 saturado, 3 sombra de nuvem, 8 e 9
# nuvem, 10 cirrus.
SENTINEL2_SCL_RUIM = [0, 1, 3, 8, 9, 10]


def ano_corrente():
    return img._today().year


def anos_sugeridos():
    return [*ANOS_SUGERIDOS, ano_corrente()]


def ano_valido(ano):
    return isinstance(ano, int) and ANO_MINIMO <= ano <= ano_corrente()


def sensor_do_ano(ano):
    return SENTINEL2 if ano >= ANO_SENTINEL else LANDSAT


def _quadro(geom):
    """(oeste, sul, leste, norte) em lon/lat do recorte: um quadrado no
    Mercator (o mapa do relatório é quadrado) com a propriedade no centro."""
    minlon, minlat, maxlon, maxlat = geom.bounds
    minx, miny = lu._merc(minlon, minlat)
    maxx, maxy = lu._merc(maxlon, maxlat)
    k = math.cos(math.radians((minlat + maxlat) / 2))
    lado = max(maxx - minx, maxy - miny) * (1 + 2 * MARGEM)
    lado = max(lado, LADO_MINIMO_M / k)
    cx, cy = (minx + maxx) / 2, (miny + maxy) / 2
    oeste, sul = lu._lonlat(cx - lado / 2, cy - lado / 2)
    leste, norte = lu._lonlat(cx + lado / 2, cy + lado / 2)
    return oeste, sul, leste, norte


def _pedido(sensor, cena, caixa, largura, altura, formato, parametros):
    url = PC_BBOX.format(oeste=caixa[0], sul=caixa[1], leste=caixa[2], norte=caixa[3],
                         largura=largura, altura=altura, formato=formato)
    params = [('collection', SENSORES[sensor]['colecao']), ('item', cena), ('dst_crs', 'epsg:3857')]
    return img._get(url, params + parametros, timeout=img.CAPABILITIES_TIMEOUT)


def _buscar(sensor, ano, inicio, fim, caixa):
    """Passagens do satélite entre as datas sobre a caixa, da mais promissora
    (menos nuvem) para a menos.

    Uma passagem junta as cenas do mesmo dia e satélite: perto da divisa
    entre duas cenas (linhas da grade do Landsat, quadros do Sentinel-2)
    cada uma cobre só parte da propriedade, e juntas cobrem tudo. Cada
    passagem: {'date', 'platform', 'cloud', 'ids'} (ids da menos nublada
    para a mais)."""
    oeste, sul, leste, norte = caixa
    corpo = {
        'collections': [SENSORES[sensor]['colecao']],
        'intersects': {'type': 'Polygon', 'coordinates': [[[oeste, sul], [leste, sul], [leste, norte], [oeste, norte], [oeste, sul]]]},
        'datetime': f'{ano}-{inicio}T00:00:00Z/{ano}-{fim}T23:59:59Z',
        'fields': {'include': ['id', 'properties.datetime', 'properties.platform', 'properties.eo:cloud_cover']},
        'limit': 100,
    }
    if sensor == LANDSAT:
        corpo['query'] = {'platform': {'in': img.LANDSAT_PLATFORMS}}
    regex = img.LANDSAT_SCENE_RE if sensor == LANDSAT else img.SENTINEL2_SCENE_RE
    cenas = []
    for feature in img._pc_search(corpo, SENSORES[sensor]['nome']):
        props = feature.get('properties', {})
        if not regex.match(feature.get('id', '')) or not props.get('datetime'):
            continue
        cenas.append((max(0, round(props.get('eo:cloud_cover') or 0)), feature['id'],
                      props['datetime'][:10], props.get('platform', '')))
    passagens = {}
    for cloud, id_, date, platform in sorted(cenas):
        passagem = passagens.setdefault((date, platform), {'date': date, 'platform': platform, 'cloud': cloud, 'ids': []})
        passagem['ids'].append(id_)
    return sorted(passagens.values(), key=lambda p: (img._landsat_legacy_rank(p), p['date']))


def mascara_limpa(sensor, qa, mascara):
    """Pixels da amostra com imagem e sem nuvem nem sombra (booleano).
    `qa` é a banda de qualidade; `mascara`, a máscara de dado do servidor."""
    com_dado = mascara > 0
    if sensor == LANDSAT:
        return com_dado & ((qa & LANDSAT_QA_RUIM) == 0)
    return com_dado & ~np.isin(qa, SENTINEL2_SCL_RUIM)


def _amostra_limpa(sensor, cena, caixa_area):
    """mascara_limpa da cena no retângulo da propriedade, ou None se a
    máscara de qualidade não veio."""
    try:
        response = _pedido(sensor, cena, caixa_area, AMOSTRA_QA, AMOSTRA_QA, 'npy',
                           [('assets', SENSORES[sensor]['qa'])])
        if response.status_code != 200:
            return None
        bandas = np.load(io.BytesIO(response.content))
    except (ImageryError, ValueError, OSError):
        return None
    return mascara_limpa(sensor, bandas[0], bandas[-1])


def _conferir(sensor, passagem, caixa_area):
    """Fração do retângulo da propriedade limpa em alguma cena da passagem,
    ou None se nenhuma máscara veio."""
    amostras = [a for a in (_amostra_limpa(sensor, id_, caixa_area) for id_ in passagem['ids']) if a is not None]
    if not amostras:
        return None
    limpo = np.logical_or.reduce(amostras)
    return float(limpo.sum() / limpo.size) if limpo.size else 0.0


def _melhor(sensor, cenas, caixa_area):
    """(passagem, fração limpa) da primeira candidata limpa, na ordem da lista;
    sem nenhuma limpa, a de maior fração. Se nenhuma máscara veio, o acervo
    está fora do ar: levanta ImageryError (o "sem imagem" ficaria em cache)."""
    melhor, melhor_fracao, falhas = None, -1.0, 0
    cenas = cenas[:MAX_CANDIDATAS]
    with ThreadPoolExecutor(CONFERENCIAS_EM_PARALELO) as ex:
        for i in range(0, len(cenas), CONFERENCIAS_EM_PARALELO):
            lote = cenas[i:i + CONFERENCIAS_EM_PARALELO]
            fracoes = list(ex.map(lambda c: _conferir(sensor, c, caixa_area), lote))
            for cena, fracao in zip(lote, fracoes):
                if fracao is None:
                    falhas += 1
                    continue
                if fracao >= LIMPA:
                    return cena, fracao
                if fracao > melhor_fracao:
                    melhor, melhor_fracao = cena, fracao
    if cenas and falhas == len(cenas):
        raise ImageryError('O Planetary Computer não respondeu.')
    return melhor, melhor_fracao


def escolher_cena(sensor, ano, caixa_area):
    """(passagem, fração limpa) do ano: primeiro na seca, depois no ano todo."""
    cenas_seca = _buscar(sensor, ano, *SECA, caixa_area)
    cena, fracao = _melhor(sensor, cenas_seca, caixa_area)
    if fracao >= LIMPA_SECA:
        return cena, fracao
    vistas = {(c['date'], c['platform']) for c in cenas_seca[:MAX_CANDIDATAS]}
    resto = [c for c in _buscar(sensor, ano, '01-01', '12-31', caixa_area) if (c['date'], c['platform']) not in vistas]
    cena2, fracao2 = _melhor(sensor, resto, caixa_area)
    return (cena2, fracao2) if fracao2 > fracao else (cena, fracao)


def _parametros_cor(sensor, cena):
    """Parâmetros da cor natural. No Landsat, o contraste sai da `cena`
    (a primeira da passagem) e vale para as outras, sem emenda entre elas."""
    if sensor == SENTINEL2:
        # TCI: a cor natural de 8 bits que a própria ESA publica com a cena.
        return [('assets', 'visual'), ('asset_bidx', 'visual|1,2,3'), ('nodata', '0')]
    comp = img.LANDSAT_LEGACY_COMPOSITIONS['natural']
    lo, hi = img.landsat_legacy_stretch(cena, 'natural')
    params = [('assets', asset) for asset in comp['assets']]
    return params + [('nodata', '0'), ('rescale', f'{lo},{hi}'),
                     ('color_formula', img.LANDSAT_LEGACY_COLOR_FORMULA)]


def _foto(sensor, passagem, quadro):
    """(data URI WEBP, fração do recorte sem imagem) da cor natural da
    passagem: as cenas sobrepostas, a menos nublada por cima. A ampliação do
    pixel é bicúbica, como no "Melhorar imagem" do mapa."""
    params = _parametros_cor(sensor, passagem['ids'][0]) + [('resampling', 'cubic'), ('reproject', 'cubic')]
    camadas = []
    for id_ in passagem['ids']:
        response = _pedido(sensor, id_, quadro, LADO_PX, LADO_PX, 'webp', params)
        if response.status_code != 200 or not response.content:
            raise ImageryError(f'O Planetary Computer respondeu com erro {response.status_code}.')
        camadas.append(response.content)
    foto = Image.new('RGBA', (LADO_PX, LADO_PX))
    for camada in reversed(camadas):
        foto.alpha_composite(Image.open(io.BytesIO(camada)).convert('RGBA').resize((LADO_PX, LADO_PX)))
    if len(camadas) == 1:
        webp = camadas[0]
    else:
        out = io.BytesIO()
        foto.save(out, format='WEBP', quality=85)
        webp = out.getvalue()
    vazio = float((np.asarray(foto.getchannel('A')) == 0).mean())
    return 'data:image/webp;base64,' + base64.b64encode(webp).decode('ascii'), vazio


def _nome_satelite(platform):
    nome = (platform or '').replace('-', ' ').title()  # landsat-5 → Landsat 5
    return nome.replace('Sentinel 2', 'Sentinel-2') if nome else ''


def _nativa(geom, tamanho_ha, ano):
    """Vegetação nativa do MapBiomas no ano (ou no último ano publicado);
    None antes de 1985 ou se o MapBiomas não responder."""
    primeiro, ultimo = lu.rt.MAPBIOMAS_PRODUCTS['cobertura']['years']
    if ano < primeiro:
        return None
    try:
        return lu.nativa_no_ano(geom, tamanho_ha, min(ano, ultimo))
    except ImageryError:
        return None
    except Exception:
        logger.exception('Falha ao medir a vegetação nativa de %s', ano)
        return None


def _calcular(geom, tamanho_ha, ano):
    sensor = sensor_do_ano(ano)
    minlon, minlat, maxlon, maxlat = geom.bounds
    passagem, fracao = escolher_cena(sensor, ano, (minlon, minlat, maxlon, maxlat))
    if passagem is None or fracao < LIMPA_MINIMA:
        return {'ano': ano, 'erro': f'Não há imagem de {ano} sem nuvem sobre a propriedade.',
                'nativa': _nativa(geom, tamanho_ha, ano)}

    quadro = _quadro(geom)
    url, vazio = _foto(sensor, passagem, quadro)
    avisos = []
    if fracao < LIMPA_AVISO:
        avisos.append(f'Cerca de {round((1 - fracao) * 100)}% da área está encoberta por nuvem ou sem imagem.')
    if vazio >= VAZIO_AVISO:
        if passagem['platform'] == 'landsat-7' and int(passagem['date'][:4]) >= img.LANDSAT7_SLC_OFF_YEAR:
            avisos.append('As faixas sem imagem são uma falha do Landsat 7, que existe desde 2003.')
        elif fracao >= LIMPA_AVISO:
            avisos.append('Parte do recorte em volta da propriedade ficou fora da faixa fotografada pelo satélite.')
    return {
        'ano': ano,
        'data': passagem['date'],
        'satelite': _nome_satelite(passagem['platform']) or SENSORES[sensor]['nome'],
        'resolucao': SENSORES[sensor]['resolucao'],
        'cenas': passagem['ids'],
        'limpa_pct': round(fracao * 100),
        'avisos': avisos,
        'imagem': {'url': url,
                   'bounds': [[quadro[1], quadro[0]], [quadro[3], quadro[2]]]},
        'nativa': _nativa(geom, tamanho_ha, ano),
    }


def foto_do_ano(propriedade_gj, tamanho_ha, ano):
    """Foto de satélite da propriedade no ano, com data, satélite e a
    vegetação nativa do MapBiomas; {'ano', 'erro'} quando não há foto boa.
    Levanta ImageryError se o acervo não responder (não fica em cache)."""
    chave = 'linha_tempo:v{}:{}:{}:{}'.format(
        CACHE_VERSION, ano, round(tamanho_ha or 0, 4),
        hashlib.md5(json.dumps(propriedade_gj, sort_keys=True).encode()).hexdigest(),
    )
    resultado = cache.get(chave)
    if resultado is not None:
        return resultado
    geom = shape(propriedade_gj)
    if geom.is_empty:
        return {'ano': ano, 'erro': 'A propriedade não tem desenho.'}
    resultado = _calcular(geom, tamanho_ha, ano)
    cache.set(chave, resultado, CACHE_TTL_ANO_CORRENTE if ano >= ano_corrente() else CACHE_TTL)
    return resultado
