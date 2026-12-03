"""Conversa com a API do portal do cliente da 2M (CRM, `projeto_2msoftware/portal/api.py`).

Configuração no .env:
    CRM2M_URL    endereço do CRM, ex.: https://crm.exemplo.com.br
    CRM2M_TOKEN  chave gerada lá por `python manage.py conectar_sistema TerraView ...`

Sem as duas, nada é enviado: os chamados ficam guardados aqui e saem quando o CRM for configurado.
"""
import json
import urllib.error
import urllib.request
from urllib.parse import urlencode

from django.conf import settings

ARQUIVO_MAX = 25 * 1024 * 1024


class ErroCRM(Exception):
    """O CRM não respondeu, recusou ou devolveu algo inesperado. `status` é o HTTP (0 = sem resposta)."""

    def __init__(self, texto, status=0):
        super().__init__(texto)
        self.status = status


def configurado():
    return bool(getattr(settings, 'CRM2M_URL', '') and getattr(settings, 'CRM2M_TOKEN', ''))


def _pedido(metodo, caminho, dados=None, params=None):
    url = settings.CRM2M_URL.rstrip('/') + '/portal/api/v1/' + caminho.lstrip('/')
    if params:
        url += '?' + urlencode(params)
    corpo = json.dumps(dados).encode() if dados is not None else None
    pedido = urllib.request.Request(url, data=corpo, method=metodo, headers={
        'Authorization': f'Bearer {settings.CRM2M_TOKEN}',
        'Accept': 'application/json',
        'User-Agent': 'TerraView-suporte/1.0',
        **({'Content-Type': 'application/json'} if corpo is not None else {}),
    })
    return pedido


def _abrir(pedido):
    try:
        return urllib.request.urlopen(pedido, timeout=getattr(settings, 'CRM2M_TIMEOUT', 8))
    except urllib.error.HTTPError as erro:
        try:
            texto = json.loads(erro.read() or b'{}').get('erro') or ''
        except ValueError:
            texto = ''
        raise ErroCRM(texto or f'O portal 2M respondeu {erro.code}.', erro.code) from erro
    except (urllib.error.URLError, TimeoutError, OSError) as erro:
        raise ErroCRM(f'Sem conexão com o portal 2M ({erro}).') from erro


def _json(metodo, caminho, dados=None, params=None):
    if not configurado():
        raise ErroCRM('Portal 2M não configurado (CRM2M_URL e CRM2M_TOKEN).')
    with _abrir(_pedido(metodo, caminho, dados, params)) as resposta:
        try:
            return json.loads(resposta.read() or b'{}')
        except ValueError as erro:
            raise ErroCRM('O portal 2M devolveu uma resposta inválida.', resposta.status) from erro


def abrir_solicitacao(dados):
    return _json('POST', 'solicitacoes/', dados)['solicitacao']


def responder(crm_id, usuario_id, texto):
    return _json('POST', f'solicitacoes/{crm_id}/mensagens/', {'usuario_id': str(usuario_id), 'texto': texto})


def novidades(mensagens_depois, eventos_depois):
    return _json('GET', 'novidades/', params={'mensagens_depois': mensagens_depois,
                                               'eventos_depois': eventos_depois})


def baixar_arquivo(crm_id):
    """(conteúdo, tipo, Content-Disposition) de um arquivo que a equipe mandou na conversa."""
    if not configurado():
        raise ErroCRM('Portal 2M não configurado (CRM2M_URL e CRM2M_TOKEN).')
    with _abrir(_pedido('GET', f'mensagens/{crm_id}/arquivo/')) as resposta:
        conteudo = resposta.read(ARQUIVO_MAX + 1)
        if len(conteudo) > ARQUIVO_MAX:
            raise ErroCRM('Arquivo grande demais para baixar por aqui.')
        return (conteudo, resposta.headers.get('Content-Type', 'application/octet-stream'),
                resposta.headers.get('Content-Disposition', 'attachment'))
