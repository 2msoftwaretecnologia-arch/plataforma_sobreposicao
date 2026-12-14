"""API de veredito para sistemas externos (hoje, o CRM da Agropassos).

POST /api/veredito/
    Authorization: Bearer <VEREDITO_API_TOKEN>
    {"geometria": "<conteúdo do KML, GeoJSON ou WKT>", "referencia": "opcional"}

Responde o veredito de `veredito_service.veredito_da_area`. Uma área por
chamada: quem chama controla quantas manda ao mesmo tempo (o CRM usa 3).
A análise roda como o usuário `VEREDITO_API_USER`, que define as bases
liberadas; sem ele, as bases restritas ficam de fora.
"""
import hmac
import json
import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from analysis.services.veredito_service import veredito_da_area
from mcp_connector.queries import QueryError, parse_geometry

logger = logging.getLogger(__name__)


def _erro(mensagem, status):
    return JsonResponse({'erro': mensagem}, status=status)


def _autorizado(request):
    token = settings.VEREDITO_API_TOKEN
    if not token:
        return False
    enviado = request.headers.get('Authorization', '')
    return hmac.compare_digest(enviado.encode(), f'Bearer {token}'.encode())


def _usuario():
    username = settings.VEREDITO_API_USER
    if not username:
        return None
    return get_user_model().objects.filter(username=username, is_active=True).first()


@csrf_exempt
@require_POST
def veredito(request):
    if not _autorizado(request):
        return _erro('Chave de acesso inválida.', 401)
    try:
        payload = json.loads(request.body or b'{}')
    except RequestDataTooBig:
        return _erro('Geometria grande demais.', 413)
    except ValueError:
        return _erro('Corpo da requisição não é um JSON válido.', 400)
    if not isinstance(payload, dict):
        return _erro('Corpo da requisição não é um JSON válido.', 400)

    try:
        geometria, _tipo = parse_geometry(payload.get('geometria'))
    except QueryError as exc:
        return _erro(str(exc), 422)

    try:
        resultado = veredito_da_area(geometria, _usuario())
    except Exception:
        logger.exception('Falha no veredito da área %s', payload.get('referencia') or '')
        return _erro('Falha ao analisar a área.', 500)
    if payload.get('referencia'):
        resultado['referencia'] = str(payload['referencia'])[:100]
    return JsonResponse(resultado)
