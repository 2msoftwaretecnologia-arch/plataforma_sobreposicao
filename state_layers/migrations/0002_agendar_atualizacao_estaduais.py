import json

from django.db import migrations

# Bases estaduais (APIs dos órgãos ambientais dos estados). Toda quarta, a
# partir das 03:00 de Brasília, uma por vez (20 min de intervalo) para não
# disputar o worker. A terça já é das bases do MPTO.
TASKS = (
    ("Atualizar embargos estaduais", "StateEmbargo", "6", "0"),
    ("Atualizar autorizações de supressão estaduais", "StateSuppressionAuthorization", "6", "20"),
    ("Atualizar unidades de conservação estaduais", "StateConservationUnit", "6", "40"),
    ("Atualizar alertas de desmatamento estaduais", "StateDeforestationAlert", "7", "0"),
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
        ("state_layers", "0001_initial"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(agendar, desagendar),
    ]
