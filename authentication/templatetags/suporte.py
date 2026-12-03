from django import template
from django.middleware.csrf import get_token
from django.urls import reverse

from .. import suporte as servico
from ..models import ConversaSuporte

register = template.Library()


@register.inclusion_tag('authentication/_suporte.html', takes_context=True)
def suporte(context):
    """Botão flutuante de suporte: o usuário abre chamados e conversa com a equipe da 2M (ver suporte.py).

    Uso, no fim do <body>: `{% load suporte %}{% suporte %}`. Só aparece para quem está logado. Qualquer
    elemento com `data-suporte-abrir` também abre a janela."""
    request = context.get('request')
    user = getattr(request, 'user', None)
    if not (user and user.is_authenticated):
        return {'suporte_config': None}
    return {
        'suporte_config': {
            'abrir': reverse('authentication:suporte'),
            'conversas': reverse('authentication:suporte_conversas'),
            # O 0 é trocado pelo id na tela.
            'conversa': reverse('authentication:suporte_conversa', args=[0]),
            'arquivo': reverse('authentication:suporte_arquivo', args=[0]),
            'naoLidas': reverse('authentication:suporte_nao_lidas'),
            'csrf': get_token(request),
            'max': ConversaSuporte.MENSAGEM_MAX,
            'inicial': servico.nao_lidas(user),
        },
        'suporte_tipos': ConversaSuporte.TIPO_CHOICES,
    }
