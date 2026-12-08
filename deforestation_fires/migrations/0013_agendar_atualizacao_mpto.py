import json

from django.db import migrations

# Bases do Painel de Desmatamento do MPTO (ArcGIS Online). O MPTO atualiza os
# alertas em tempo real toda semana; as demais mudam menos, mas são leves e
# entram no mesmo ciclo. Toda terça, a partir das 03:00 de Brasília, uma por
# vez (15 min de intervalo) para não disputar o worker.
TASKS = (
    ("Atualizar autorizações de desmatamento (MPTO)", "MptoAuthorizedDeforestation", "0"),
    ("Atualizar alertas de desmatamento em tempo real (MPTO)", "MptoRealTimeAlert", "15"),
    ("Atualizar classificação legal/ilegal do desmatamento (MPTO)", "MptoDeforestationClassification", "30"),
    ("Atualizar histórico de alertas por imóvel (MPTO)", "MptoPropertyAlertHistory", "45"),
)


def agendar(apps, schema_editor):
    CrontabSchedule = apps.get_model("django_celery_beat", "CrontabSchedule")
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")
    for name, modelo, minute in TASKS:
        schedule, _ = CrontabSchedule.objects.get_or_create(
            minute=minute, hour="6", day_of_month="*", month_of_year="*", day_of_week="2", timezone="UTC",
        )
        PeriodicTask.objects.update_or_create(
            name=name,
            defaults={
                "task": "control_panel.tasks.process_layer_task",
                "args": json.dumps([modelo]),
                "crontab": schedule,
                "enabled": True,
            },
        )


def desagendar(apps, schema_editor):
    apps.get_model("django_celery_beat", "PeriodicTask").objects.filter(
        name__in=[name for name, _, _ in TASKS]
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("deforestation_fires", "0012_mpto_painel_desmatamento"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(agendar, desagendar),
    ]
