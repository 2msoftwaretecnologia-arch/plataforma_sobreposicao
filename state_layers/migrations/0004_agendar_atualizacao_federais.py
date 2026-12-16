import json

from django.db import migrations

# Bases federais por API (ver `state_layers/national_sources.py`) e o SIGEF do
# Tocantins, que voltou a ter fonte (geoportal do INCRA). Toda quarta, depois
# das estaduais (0002, até 04:00 de Brasília), uma por vez com 20 min de
# intervalo para não disputar o worker.
TASKS = (
    ("Atualizar embargos do ICMBio", "IcmbioEmbargo", "7", "20"),
    ("Atualizar unidades de conservação do CNUC", "NationalConservationUnit", "7", "40"),
    ("Atualizar florestas públicas (CNFP)", "PublicForest", "8", "0"),
    ("Atualizar cavernas (CANIE)", "Cave", "8", "20"),
    ("Atualizar processos minerários do Tocantins", "MiningProcess", "8", "40"),
    ("Atualizar SIGEF do Tocantins", "Sigef", "9", "0"),
)


def agendar(apps, schema_editor):
    CrontabSchedule = apps.get_model("django_celery_beat", "CrontabSchedule")
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")
    for name, modelo, hour, minute in TASKS:
        schedule, _ = CrontabSchedule.objects.get_or_create(
            minute=minute, hour=hour, day_of_month="*", month_of_year="*", day_of_week="3", timezone="UTC",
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
        name__in=[name for name, *_ in TASKS]
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("state_layers", "0003_bases_federais_por_api"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(agendar, desagendar),
    ]
