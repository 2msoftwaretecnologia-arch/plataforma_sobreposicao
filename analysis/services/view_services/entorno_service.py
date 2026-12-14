"""
Entorno do imóvel na tela de resultados: o que uma base tem num raio em volta
da área analisada (imóveis do CAR vizinhos, PRODES, hidrografia...).

É só para ver no mapa e na lista: não é sobreposição e não entra em nenhuma
contagem, veredito, relatório ou download do resultado.
"""

import hashlib
import json

from django.contrib.gis.db.models.functions import Distance, Intersection
from django.contrib.gis.geos import GEOSGeometry
from django.core.cache import cache

from analysis.services.analyze_coordinates.overlap import live_layers
from analysis.services.analyze_coordinates.overlap.overlap_service import NOT_AN_OVERLAP
from car_system.models import SicarRecord
from car_system.services import sicar_wfs
from control_panel.bases_config import BASES_CONFIG
from control_panel.layer_registry import LAYER_REGISTRY
from kernel.service.utm import utm_srid_for

# Raios oferecidos na tela (km). O padrão fica pequeno: em volta de um imóvel
# do Tocantins, 2 km de CAR já são dezenas de vizinhos.
RAIOS_KM = (0.5, 1, 2, 5, 10, 20)
RAIO_PADRAO_KM = 2
BASE_PADRAO = 'SicarRecord'

# Mais que isso não cabe numa lista nem num mapa legível; ficam os mais perto.
MAX_FEICOES = 300
# Até onde a distância conta como "encosta" (erro de vértice entre bases).
ENCOSTA_M = 1
# Colunas extraídas mostradas em cada item (a 1ª vira o título).
MAX_COLUNAS = 3
CACHE_SECONDS = 60 * 10

_PREFIXOS = ('Base de Dados de ', 'Base de Dados ', 'Base de ')


class EntornoError(ValueError):
    """Pedido inválido (base desconhecida, raio fora da lista, sem área)."""


def _nome_curto(nome_base):
    for prefixo in _PREFIXOS:
        if nome_base.startswith(prefixo):
            nome_base = nome_base[len(prefixo):]
            break
    return {'Sicar': 'Imóveis do CAR (SICAR)', 'Sigef': 'SIGEF', 'Prodes': 'PRODES'}.get(nome_base, nome_base)


def bases_entorno(denied=()):
    """Bases que o usuário pode ver no entorno, com o CAR primeiro."""
    bases = [
        {'modelo': cfg['modelo'], 'nome': _nome_curto(cfg['nome_base']), 'cor': cfg.get('cor') or '#3a7a4b'}
        for cfg in BASES_CONFIG
        if cfg['modelo'] in LAYER_REGISTRY and cfg['modelo'] not in denied
    ]
    bases.sort(key=lambda b: b['modelo'] != BASE_PADRAO)
    return bases


def parse_raio(value):
    try:
        raio = float(str(value).replace(',', '.'))
    except (TypeError, ValueError):
        raise EntornoError('Raio inválido.')
    if raio not in RAIOS_KM:
        raise EntornoError('Raio inválido.')
    return raio


def _colunas(cfg, model):
    """(campo, rótulo) das colunas extraídas da base que existem no Model,
    sem CPF/CNPJ (os embargos trazem documento de pessoa física)."""
    out = []
    for col in cfg.get('colunas_extraidas', []):
        campo = col.get('campo') or ''
        if not campo or 'cpf' in campo.lower() or 'cnpj' in campo.lower():
            continue
        try:
            model._meta.get_field(campo)
        except Exception:
            continue
        out.append((campo, col.get('rotulo') or campo))
        if len(out) == MAX_COLUNAS:
            break
    return out


def area_do_raio(alvo, raio_km):
    """Área analisada alargada `raio_km` para todos os lados, medida em metros
    no fuso UTM do imóvel (como as áreas da análise)."""
    srid = utm_srid_for(alvo)
    return alvo.transform(srid, clone=True).buffer(raio_km * 1000, quadsegs=16).transform(alvo.srid or 4674, clone=True)


def _sincronizar(model, area):
    """Bases que vêm ao vivo (CAR via WFS do SICAR; PRODES/MapBiomas fora do
    TO): traz o retângulo do raio antes de consultar, como a análise faz com
    a área. Devolve o aviso, se a consulta falhou; nunca levanta exceção."""
    if model is SicarRecord:
        return sicar_wfs.sync_geometry(area).warning
    if model in live_layers.LIVE_LAYERS:
        return live_layers.sync_geometry(model, area)
    return None


def _valor(value):
    if value is None:
        return ''
    if hasattr(value, 'strftime'):
        return value.strftime('%d/%m/%Y')
    return str(value).strip()


def _feicao(obj, colunas, tolerancia):
    geom = obj.recorte
    if geom is None or geom.empty:
        return None
    if tolerancia:
        geom = geom.simplify(tolerancia, preserve_topology=True)
    campos = []
    for campo, rotulo in colunas:
        valor = _valor(getattr(obj, campo, None))
        if valor and valor.lower() not in ('none', 'nan'):
            campos.append({'rotulo': rotulo, 'valor': valor})
    distancia = obj.distancia.m if obj.distancia is not None else None
    return {
        'type': 'Feature',
        'geometry': json.loads(geom.json),
        'properties': {
            'id': obj.pk,
            'titulo': campos[0]['valor'] if campos else '',
            'campos': campos[1:],
            'area_ha': obj.area_ha,
            'distancia_m': round(distancia, 1) if distancia is not None else None,
            'encosta': distancia is not None and distancia <= ENCOSTA_M,
        },
    }


def entorno(alvo_wkt, modelo, raio_km, excluir_car='', sincronizar=True):
    """Feições da base `modelo` a até `raio_km` da área, da mais perto para
    a mais longe, recortadas no raio (uma UC ou zona do ZEE inteira não
    viaja para o navegador). O próprio CAR analisado fica de fora."""
    cfg = next((b for b in BASES_CONFIG if b['modelo'] == modelo), None)
    entry = LAYER_REGISTRY.get(modelo)
    if not cfg or not entry:
        raise EntornoError('Base desconhecida.')
    if not alvo_wkt:
        raise EntornoError('Esta análise não tem área para medir o entorno.')

    chave = 'entorno:v1:' + hashlib.md5(
        f'{alvo_wkt}|{modelo}|{raio_km}|{excluir_car}'.encode('utf-8')
    ).hexdigest()
    pronto = cache.get(chave)
    if pronto is not None:
        return pronto

    model = entry['model']
    alvo = GEOSGeometry(alvo_wkt, srid=4674)
    area = area_do_raio(alvo, raio_km)
    aviso = _sincronizar(model, area) if sincronizar else None

    colunas = _colunas(cfg, model)
    qs = model.objects.filter(usable_geometry__intersects=area)
    excluded = NOT_AN_OVERLAP.get(model)
    if excluded is not None:
        qs = qs.exclude(excluded)
    if model is SicarRecord and excluir_car:
        qs = qs.exclude(car_number__iexact=excluir_car)
    qs = (
        qs.annotate(recorte=Intersection('usable_geometry', area), distancia=Distance('usable_geometry', alvo))
        .only(model._meta.pk.name, 'area_ha', *[c for c, _ in colunas])
        .order_by('distancia', 'pk')
    )
    linhas = list(qs[:MAX_FEICOES + 1])
    truncado = len(linhas) > MAX_FEICOES

    # ~1 m de tolerância por km de raio: some no zoom em que o raio cabe na tela.
    tolerancia = raio_km * 0.00001
    features = [f for f in (_feicao(o, colunas, tolerancia) for o in linhas[:MAX_FEICOES]) if f]

    resultado = {
        'modelo': modelo,
        'nome': _nome_curto(cfg['nome_base']),
        'cor': cfg.get('cor') or '#3a7a4b',
        'raio_km': raio_km,
        'raio': json.loads(area.simplify(0.00005, preserve_topology=True).json),
        'features': features,
        'total': len(features),
        'truncado': truncado,
        'aviso': aviso or '',
    }
    if not aviso:
        cache.set(chave, resultado, CACHE_SECONDS)
    return resultado
