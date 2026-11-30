import os
from django.db import models
import logging

from django.db import transaction
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.conf import settings
from analysis.models import SearchHistory
from control_panel.models import FileManagement

logger = logging.getLogger(__name__)


@receiver(pre_save, sender=FileManagement)
def delete_old_files_on_update(sender, instance, **kwargs):
    # Se for criação, não faz nada
    if instance._state.adding:
        return

    try:
        old_instance = FileManagement.objects.get(pk=instance.pk)
    except FileManagement.DoesNotExist:
        return

    # Percorre TODOS os campos do modelo
    for field in instance._meta.fields:
        if isinstance(field, models.FileField):
            field_name = field.name

            old_file = getattr(old_instance, field_name)
            new_file = getattr(instance, field_name)

            # Se o arquivo mudou (ou foi removido)
            if old_file and old_file != new_file:
                old_path = old_file.path

                if os.path.isfile(old_path):
                    os.remove(old_path)
                    print(f"[CLEANUP] Arquivo removido: {old_path}")


@receiver(post_save, sender=SearchHistory)
def compute_search_facts_on_create(sender, instance, created, **kwargs):
    """Deixa pronto no cache o que a tela de Buscas do painel precisa desta
    busca (ver `search_stats`). Nunca pode atrapalhar a gravação da busca."""
    if not created or not instance.sucesso:
        return

    def _compute():
        try:
            from control_panel.search_stats import compute_facts
            compute_facts([instance.pk])
        except Exception:  # cache/banco fora do ar: a tela calcula depois
            logger.exception('Falha ao preparar dados do painel para a busca %s', instance.pk)

    transaction.on_commit(_compute)
