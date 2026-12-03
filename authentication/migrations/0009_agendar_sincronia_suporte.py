"""Agenda a sincronização dos chamados de suporte com o portal da 2M a cada 30 segundos (Celery beat)."""
from django.db import migrations

TASK_NAME = 'Sincronizar chamados de suporte com o portal 2M'


def agendar(apps, schema_editor):
    IntervalSchedule = apps.get_model('django_celery_beat', 'IntervalSchedule')
    PeriodicTask = apps.get_model('django_celery_beat', 'PeriodicTask')
    intervalo, _ = IntervalSchedule.objects.get_or_create(every=30, period='seconds')
    PeriodicTask.objects.update_or_create(
        name=TASK_NAME,
        defaults={
            'task': 'authentication.tasks.sincronizar_suporte',
            'interval': intervalo,
            'crontab': None,
            'enabled': True,
            # Se o worker ficar parado, não acumula uma fila de sincronizações velhas.
            'expires': None,
            'expire_seconds': 25,
        },
    )


def desagendar(apps, schema_editor):
    apps.get_model('django_celery_beat', 'PeriodicTask').objects.filter(name=TASK_NAME).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('authentication', '0008_suporte_2m'),
        ('django_celery_beat', '0019_alter_periodictasks_options'),
    ]

    operations = [
        migrations.RunPython(agendar, desagendar),
    ]
