from celery import shared_task


@shared_task(ignore_result=True)
def sincronizar_suporte():
    """Chamados do botão de suporte: reenvia os pendentes e busca as respostas do portal 2M (ver suporte.py)."""
    from . import suporte

    return suporte.sincronizar()
