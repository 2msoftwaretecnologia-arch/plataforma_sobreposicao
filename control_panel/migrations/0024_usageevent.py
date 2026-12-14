import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    """Só cria uma tabela nova: o código que está no ar não a usa, então pode
    ser aplicada antes ou depois do deploy."""

    dependencies = [
        ('control_panel', '0023_layerupdate'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='UsageEvent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('acao', models.CharField(max_length=40)),
                ('detalhe', models.CharField(blank=True, default='', max_length=80)),
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('user', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                           related_name='usage_events', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Uso da plataforma',
                'verbose_name_plural': 'Uso da plataforma',
                'db_table': 'tb_uso_plataforma',
                'ordering': ['-created_at'],
                'indexes': [models.Index(fields=['acao', 'created_at'], name='idx_uso_acao_data')],
            },
        ),
    ]
