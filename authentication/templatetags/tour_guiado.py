from django import template
from django.middleware.csrf import get_token
from django.urls import reverse

from .. import tour

register = template.Library()


@register.inclusion_tag('authentication/_tour_guiado.html', takes_context=True)
def tour_guiado(context, chave):
    """Carrega o tour guiado da tela `chave` (ver `authentication/tour.py`).

    Uso, no fim do <body>: `{% load tour_guiado %}{% tour_guiado 'explorar' %}`.
    Qualquer elemento com `data-tour-replay` passa a abrir o tour de novo."""
    request = context.get('request')
    user = getattr(request, 'user', None)
    return {
        'tour_config': {
            'chave': chave,
            'auto': tour.deve_abrir_sozinho(user, chave),
            'url': reverse('authentication:tour'),
            'csrf': get_token(request) if request is not None else '',
        },
    }
