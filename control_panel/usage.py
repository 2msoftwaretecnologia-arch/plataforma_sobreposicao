"""Registro do que os usuários fazem na plataforma (`UsageEvent`).

Duas entradas:
- `UsageTrackingMiddleware`: páginas e downloads servidos pelo Django
  (relatório, compor mapa, histórico...), pelo nome da rota.
- `registrar_uso_view` (POST /uso/): o que só acontece no navegador, como
  trocar o satélite do mapa ou baixar a imagem (`registrarUso` no maps.js).

A mesma ação com o mesmo detalhe, repetida pela mesma pessoa em
`DEDUP_SECONDS`, conta uma vez: quem alterna entre dois satélites ou pede a
linha do tempo ano a ano não infla os números. Registrar nunca pode
atrapalhar a pessoa: qualquer falha é só logada.
"""
import hashlib
import json
import logging

from django.core.cache import cache
from django.http import HttpResponse, HttpResponseBadRequest
from django.views.decorators.http import require_POST

logger = logging.getLogger(__name__)

DEDUP_SECONDS = 10 * 60

# acao -> (nome no painel, ícone SVG em path)
ACOES = {
    'satelite': ('Imagens de satélite', 'M13 7 9 3 5 7l4 4M17 11l4 4-4 4-4-4M8 12l4 4 6-6-4-4ZM16 8l3-3M9 21a6 6 0 0 0-6-6'),
    'mapa_base': ('Mapas de referência', 'M9 4 3 6v14l6-2 6 2 6-2V4l-6 2-6-2zM9 4v14M15 6v14'),
    'tematica': ('Camadas temáticas', 'M12 3 3 8l9 5 9-5zM3 13l9 5 9-5'),
    'comparar': ('Comparar imagens', 'M12 3v18M5 7l-3 5 3 5M19 7l3 5-3 5'),
    'baixar_imagem': ('Baixar imagem de satélite', 'M12 4v11M7 10l5 5 5-5M5 20h14'),
    'visao_3d': ('Visão 3D', 'M12 3 4 7.5v9L12 21l8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9'),
    'relatorio': ('Relatório da análise', 'M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6'),
    'linha_do_tempo': ('Linha do tempo', 'M3 12h18M7 8v8M12 6v12M17 9v6'),
    'compor_mapa': ('Compor mapa', 'M4 4h16v16H4zM4 15l5-5 4 4 3-3 4 4'),
    'download': ('Download de arquivos', 'M12 4v11M7 10l5 5 5-5M5 20h14'),
    'historico': ('Histórico de buscas', 'M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5M12 7v5l3 3'),
    'localizacoes': ('Localizações (KML/KMZ)', 'M12 21s-7-6.2-7-11a7 7 0 0 1 14 0c0 4.8-7 11-7 11z'),
    'tela': ('Tela inicial', 'M3 5h18v12H3zM8 21h8M12 17v4'),
}

# O que o navegador pode registrar (o resto vem do servidor).
ACOES_DO_NAVEGADOR = {'satelite', 'mapa_base', 'tematica', 'comparar', 'baixar_imagem', 'visao_3d'}

# Nome da versão da imagem (maps.js `imageryFamilies`, map_3d_view.js
# `imageryCatalog`) -> satélite.
SATELITES = {
    'Google': 'Google',
    'Esri': 'Esri',
    'Esri Wayback': 'Esri',
    'Planet': 'Planet',
    'Satélite (Planet)': 'Planet',
    'Sentinel-2': 'Sentinel-2',
    'Copernicus': 'Sentinel-2',
    'Copernicus (Sentinel)': 'Sentinel-2',
    'Landsat': 'Landsat',
    'Landsat 8-9 mosaico': 'Landsat',
    'CBERS-4A': 'CBERS',
    'CBERS-2B': 'CBERS',
}

INTERFACES = {'livre': 'Explorar', '3d': '3D', 'simples': 'Simples'}


def satelite_de(nome):
    """Satélite (a "família") de uma versão de imagem."""
    if nome in SATELITES:
        return SATELITES[nome]
    for prefixo, familia in (('Landsat', 'Landsat'), ('CBERS', 'CBERS'), ('Sentinel', 'Sentinel-2'),
                             ('Copernicus', 'Sentinel-2'), ('Esri', 'Esri'), ('Planet', 'Planet'),
                             ('Google', 'Google')):
        if nome.startswith(prefixo):
            return familia
    return nome or 'Outro'


def _limpo(texto):
    return ' '.join(str(texto or '').split())[:80]


def registrar(user, acao, detalhe=''):
    """Grava `acao` (chave de `ACOES`) para `user`. Devolve True se gravou."""
    if user is None or not getattr(user, 'is_authenticated', False) or acao not in ACOES:
        return False
    detalhe = _limpo(detalhe)
    chave = 'uso:' + hashlib.sha1(f'{user.pk}|{acao}|{detalhe}'.encode()).hexdigest()
    try:
        if not cache.add(chave, 1, DEDUP_SECONDS):
            return False
        from .models import UsageEvent
        UsageEvent.objects.create(user=user, acao=acao, detalhe=detalhe)
        return True
    except Exception:  # noqa: BLE001 - registrar uso nunca derruba a página
        logger.warning('Falha ao registrar uso %s/%s', acao, detalhe, exc_info=True)
        return False


@require_POST
def registrar_uso_view(request):
    """POST {acao, detalhe} do navegador. 204 sempre que o pedido é válido."""
    try:
        payload = json.loads(request.body or b'{}')
    except ValueError:
        return HttpResponseBadRequest()
    if not isinstance(payload, dict) or payload.get('acao') not in ACOES_DO_NAVEGADOR:
        return HttpResponseBadRequest()
    registrar(request.user, payload['acao'], payload.get('detalhe', ''))
    return HttpResponse(status=204)


# --------------------------------------------------------------------------
# Rotas do servidor
# --------------------------------------------------------------------------

def _interface(request):
    from analysis.views import _interface_of
    return INTERFACES.get(_interface_of(request), '')


def _formato_base(request):
    return 'Base em ' + ('KML' if request.GET.get('fmt') == 'kml' else 'Shapefile')


# (nome da rota, método) -> (acao, detalhe ou função(request) -> detalhe)
ROTAS = {
    ('upload_zip_car', 'GET'): ('tela', _interface),
    ('report_print', 'GET'): ('relatorio', ''),
    ('report_timeline', 'GET'): ('linha_do_tempo', ''),
    ('compor_mapa', 'GET'): ('compor_mapa', ''),
    ('download_property_kml', 'GET'): ('download', 'KML do imóvel'),
    ('download_property_shp', 'GET'): ('download', 'Shapefile do imóvel'),
    ('download_base', 'GET'): ('download', _formato_base),
    ('historico', 'GET'): ('historico', ''),
    ('historico_detalhe', 'GET'): ('historico', ''),
    ('localizacoes_kmz', 'POST'): ('localizacoes', ''),
}


class UsageTrackingMiddleware:
    """Registra as rotas de `ROTAS` que responderam sem erro (200)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        try:
            match = getattr(request, 'resolver_match', None)
            user = getattr(request, 'user', None)
            if match and response.status_code == 200 and user is not None and user.is_authenticated:
                rota = ROTAS.get((match.url_name, request.method))
                if rota:
                    acao, detalhe = rota
                    registrar(user, acao, detalhe(request) if callable(detalhe) else detalhe)
        except Exception:  # noqa: BLE001
            logger.warning('Falha ao registrar uso da rota', exc_info=True)
        return response
