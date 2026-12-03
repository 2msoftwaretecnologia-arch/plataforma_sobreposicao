"""Botão flutuante de suporte, ligado ao portal do cliente da 2M (CRM).

O usuário abre um chamado aqui; ele vira uma solicitação no portal da 2M (`crm_2m.abrir_solicitacao`), onde a
equipe responde. As respostas e as mudanças de etapa voltam pela sincronização (`sincronizar`), que roda de
30 em 30 segundos no Celery e, de reserva, quando o usuário olha o botão. Se o CRM estiver fora do ar, o
chamado e as mensagens ficam guardados aqui e são reenviados na próxima sincronização.
"""
import logging
from datetime import timedelta

from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from . import crm_2m
from .models import ConversaSuporte, MensagemSuporte, SincroniaSuporte

logger = logging.getLogger(__name__)

TIPOS = dict(ConversaSuporte.TIPO_CHOICES)
MENSAGEM_MIN = 5
# Contra envio repetido (duplo clique, script): no máximo tantas mensagens por hora.
LIMITE_POR_HORA = 20
# Desiste de reenviar depois de tantas tentativas (o erro fica no admin).
TENTATIVAS_MAX = 50
# Sem o Celery rodando, a tela sincroniza se a última foi há mais que isto.
SINCRONIA_RESERVA = timedelta(minutes=2)
TRAVA = 'suporte:sincronizando'


# ------------------------------------------------------------------ validação

def validar_tipo(tipo):
    tipo = (tipo or '').strip()
    if tipo not in TIPOS:
        raise ValueError('Escolha o tipo da mensagem.')
    return tipo


def validar_texto(mensagem):
    mensagem = (mensagem or '').strip()
    if len(mensagem) < MENSAGEM_MIN:
        raise ValueError('Escreva a sua mensagem.')
    if len(mensagem) > ConversaSuporte.MENSAGEM_MAX:
        raise ValueError(f'A mensagem passou de {ConversaSuporte.MENSAGEM_MAX} caracteres.')
    return mensagem


def validar_pagina(pagina):
    pagina = (pagina or '').strip()
    # Só o caminho da própria plataforma: nada de endereço de outro site.
    if not pagina.startswith('/') or pagina.startswith('//'):
        return ''
    return pagina[:255]


def validar(tipo, mensagem, pagina=''):
    """(tipo, mensagem, pagina) limpos, ou ValueError com o texto que a tela mostra."""
    return validar_tipo(tipo), validar_texto(mensagem), validar_pagina(pagina)


def excedeu_limite(user, agora=None):
    agora = agora or timezone.now()
    recentes = MensagemSuporte.objects.filter(
        conversa__user=user, da_equipe=False, criada_em__gte=agora - timedelta(hours=1))
    return recentes.count() >= LIMITE_POR_HORA


# ------------------------------------------------------------------ usuário

def _perfil(user):
    # Sem perfil, o acesso levanta RelatedObjectDoesNotExist, que também é AttributeError.
    return getattr(user, 'profile', None)


def nome_do_usuario(user):
    perfil = _perfil(user)
    return (perfil.nome if perfil else '') or user.get_full_name() or user.get_username()


def _dados_do_usuario(user):
    perfil = _perfil(user)
    whatsapp = perfil.whatsapp if perfil else ''
    return {'id': str(user.pk), 'nome': nome_do_usuario(user)[:150], 'email': user.email or '',
            'whatsapp': whatsapp or ''}


def titulo_do_chamado(tipo, texto):
    primeira_linha = texto.strip().splitlines()[0] if texto.strip() else ''
    resumo = primeira_linha if len(primeira_linha) <= 110 else primeira_linha[:107].rstrip() + '...'
    return f'[{TIPOS.get(tipo, tipo)}] {resumo}'[:150]


# ------------------------------------------------------------------ abrir e responder

def abrir(user, tipo, mensagem, pagina='', navegador=''):
    """Guarda o chamado e tenta mandar ao portal na hora. Devolve a conversa (enviada ou na fila)."""
    tipo, mensagem, pagina = validar(tipo, mensagem, pagina)
    with transaction.atomic():
        conversa = ConversaSuporte.objects.create(
            user=user, tipo=tipo, pagina=pagina, navegador=(navegador or '')[:255])
        MensagemSuporte.objects.create(conversa=conversa, primeira=True, autor=nome_do_usuario(user)[:150],
                                       texto=mensagem, lida=True)
    enviar_conversa(conversa)
    return conversa


def responder(conversa, texto):
    """O usuário escreve de novo num chamado. Guarda e tenta mandar na hora."""
    texto = validar_texto(texto)
    mensagem = MensagemSuporte.objects.create(conversa=conversa, autor=nome_do_usuario(conversa.user)[:150],
                                              texto=texto, lida=True)
    ConversaSuporte.objects.filter(pk=conversa.pk).update(atualizada_em=timezone.now())
    enviar_conversa(conversa)
    mensagem.refresh_from_db()
    return mensagem


def _falhou(conversa, erro):
    conversa.tentativas = min(conversa.tentativas + 1, 32000)
    conversa.erro = str(erro)[:255]
    conversa.save(update_fields=['tentativas', 'erro', 'atualizada_em'])
    logger.warning('Suporte: chamado %s não chegou ao portal 2M: %s', conversa.pk, erro)


def _aplicar_situacao(conversa, dados):
    conversa.protocolo = dados.get('protocolo', conversa.protocolo)[:20]
    conversa.fase = dados.get('fase', conversa.fase)[:20]
    conversa.rotulo = dados.get('rotulo', conversa.rotulo)[:60]


def enviar_conversa(conversa):
    """Manda ao portal o que ainda não chegou lá: o chamado e as mensagens do usuário, na ordem.
    Devolve True se não sobrou nada pendente."""
    if not crm_2m.configurado() or conversa.user is None:
        return False
    try:
        if conversa.crm_id is None:
            primeira = conversa.mensagens.filter(primeira=True).first()
            if primeira is None:
                return False
            dados = crm_2m.abrir_solicitacao({
                'usuario': _dados_do_usuario(conversa.user),
                'tipo': ConversaSuporte.TIPO_NO_PORTAL[conversa.tipo],
                'titulo': titulo_do_chamado(conversa.tipo, primeira.texto),
                'descricao': primeira.texto,
                'contexto': {'pagina': conversa.pagina, 'navegador': conversa.navegador,
                             'tipo_original': conversa.get_tipo_display()},
            })
            conversa.crm_id = dados['id']
            _aplicar_situacao(conversa, dados)
            conversa.erro = ''
            conversa.save(update_fields=['crm_id', 'protocolo', 'fase', 'rotulo', 'erro', 'atualizada_em'])
        for mensagem in conversa.mensagens.filter(da_equipe=False, primeira=False, crm_id__isnull=True):
            resposta = crm_2m.responder(conversa.crm_id, conversa.user.pk, mensagem.texto)
            # A sincronização pode ter trazido esta mesma mensagem antes (resposta perdida, reenvio).
            crm_id = resposta['mensagem']['id']
            if not MensagemSuporte.objects.filter(crm_id=crm_id).exists():
                MensagemSuporte.objects.filter(pk=mensagem.pk).update(crm_id=crm_id)
            _aplicar_situacao(conversa, resposta.get('solicitacao') or {})
            conversa.erro = ''
            conversa.save(update_fields=['protocolo', 'fase', 'rotulo', 'erro', 'atualizada_em'])
    except (crm_2m.ErroCRM, KeyError, TypeError) as erro:
        _falhou(conversa, erro)
        return False
    return True


def enviar_pendentes():
    """Reenvia os chamados e as mensagens que ainda não chegaram ao portal."""
    pendentes = (ConversaSuporte.objects
                 .filter(user__isnull=False, tentativas__lt=TENTATIVAS_MAX)
                 .filter(Q(crm_id__isnull=True) | Q(mensagens__da_equipe=False, mensagens__primeira=False,
                                                    mensagens__crm_id__isnull=True))
                 .distinct().order_by('pk')[:50])
    for conversa in pendentes:
        enviar_conversa(conversa)


# ------------------------------------------------------------------ novidades do portal

def _guardar_mensagem(conversa, dados):
    crm_id = dados['id']
    if MensagemSuporte.objects.filter(crm_id=crm_id).exists():
        return None
    criada_em = parse_datetime(dados.get('criado_em') or '') or timezone.now()
    if dados.get('do_cliente'):
        # Mandada por aqui, mas a resposta do portal se perdeu: casa com a pendente de mesmo texto.
        pendente = conversa.mensagens.filter(da_equipe=False, primeira=False, crm_id__isnull=True,
                                             texto=dados.get('texto', '')).first()
        if pendente:
            MensagemSuporte.objects.filter(pk=pendente.pk).update(crm_id=crm_id)
            return None
    return MensagemSuporte.objects.create(
        conversa=conversa, crm_id=crm_id, da_equipe=not dados.get('do_cliente'),
        autor=(dados.get('autor') or '')[:150], texto=dados.get('texto') or '',
        arquivo_nome=(dados.get('arquivo') or '')[:255], criada_em=criada_em,
        lida=bool(dados.get('do_cliente')))


def aplicar_novidades(dados):
    """Grava as mensagens e as situações que o portal devolveu. Devolve quantas mensagens novas entraram."""
    ids = {m['solicitacao'] for m in dados.get('mensagens', [])} | {s['id'] for s in dados.get('solicitacoes', [])}
    conversas = {c.crm_id: c for c in ConversaSuporte.objects.filter(crm_id__in=ids)}
    novas = 0
    with transaction.atomic():
        for m in dados.get('mensagens', []):
            conversa = conversas.get(m['solicitacao'])
            if conversa and _guardar_mensagem(conversa, m):
                novas += 1
                conversa.atualizada_em = timezone.now()
        for s in dados.get('solicitacoes', []):
            conversa = conversas.get(s['id'])
            if conversa:
                _aplicar_situacao(conversa, s)
        for conversa in conversas.values():
            conversa.save(update_fields=['protocolo', 'fase', 'rotulo', 'atualizada_em'])
    return novas


def sincronizar():
    """Reenvia o que está pendente e busca as novidades do portal. Uma de cada vez (trava no cache)."""
    if not crm_2m.configurado():
        return 0
    if not cache.add(TRAVA, 1, timeout=120):
        return 0
    estado = SincroniaSuporte.atual()
    novas = 0
    try:
        enviar_pendentes()
        for _ in range(10):  # até 2000 mensagens de uma vez; o resto na próxima
            dados = crm_2m.novidades(estado.mensagens_depois, estado.eventos_depois)
            novas += aplicar_novidades(dados)
            estado.mensagens_depois = dados['cursores']['mensagens']
            estado.eventos_depois = dados['cursores']['eventos']
            if not dados.get('mais'):
                break
        estado.erro = ''
    except (crm_2m.ErroCRM, KeyError, TypeError) as erro:
        estado.erro = str(erro)[:255]
        logger.warning('Suporte: sincronização com o portal 2M falhou: %s', erro)
    finally:
        estado.ultima_em = timezone.now()
        estado.save()
        cache.delete(TRAVA)
    return novas


def sincronizar_se_parado():
    """Reserva para quando o Celery não está rodando: sincroniza se a última foi há mais de 2 minutos."""
    if not crm_2m.configurado():
        return
    ultima = SincroniaSuporte.objects.filter(pk=1).values_list('ultima_em', flat=True).first()
    if ultima is None or timezone.now() - ultima > SINCRONIA_RESERVA:
        sincronizar()


# ------------------------------------------------------------------ o que a tela mostra

def nao_lidas(user):
    return MensagemSuporte.objects.filter(conversa__user=user, da_equipe=True, lida=False).count()


def conversa_json(conversa, ultima=None, nao_lidas_n=0):
    return {
        'id': conversa.pk, 'protocolo': conversa.protocolo, 'tipo': conversa.get_tipo_display(),
        'situacao': conversa.situacao, 'fase': conversa.fase or ('enviando' if conversa.crm_id is None else ''),
        'fechada': conversa.fechada, 'atualizada_em': conversa.atualizada_em.isoformat(),
        'resumo': (ultima.texto or ultima.arquivo_nome)[:140] if ultima else '',
        'resumo_da_equipe': bool(ultima and ultima.da_equipe), 'nao_lidas': nao_lidas_n,
    }


def mensagem_json(mensagem):
    return {
        'id': mensagem.pk, 'da_equipe': mensagem.da_equipe,
        'autor': mensagem.autor or ('Equipe 2M' if mensagem.da_equipe else ''),
        'texto': mensagem.texto, 'arquivo': mensagem.arquivo_nome, 'criada_em': mensagem.criada_em.isoformat(),
        'pendente': mensagem.pendente,
    }
