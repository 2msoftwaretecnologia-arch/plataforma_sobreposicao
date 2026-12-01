from django import template

register = template.Library()


@register.simple_tag(takes_context=True)
def swarm_intro_pending(context):
    """Abertura "powered by 2M" + cursores montando a tela (swarm-intro.js).

    True uma vez só, na primeira tela inicial depois do login: o
    `CustomLoginView` marca `swarm_intro` na sessão e esta tag consome."""
    request = context.get('request')
    session = getattr(request, 'session', None)
    if session is None:
        return False
    return bool(session.pop('swarm_intro', False))
