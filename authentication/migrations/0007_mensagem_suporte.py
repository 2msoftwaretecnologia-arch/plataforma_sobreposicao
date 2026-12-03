"""Mensagens do botão flutuante de suporte (sugestões, reclamações, dúvidas)."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('authentication', '0006_nome_da_empresa'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='MensagemSuporte',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tipo', models.CharField(choices=[('sugestao', 'Sugestão'), ('reclamacao', 'Reclamação'), ('problema', 'Problema técnico'), ('duvida', 'Dúvida')], max_length=20, verbose_name='Tipo')),
                ('mensagem', models.TextField(verbose_name='Mensagem')),
                ('pagina', models.CharField(blank=True, help_text='Endereço da tela de onde a mensagem foi enviada.', max_length=255, verbose_name='Página')),
                ('navegador', models.CharField(blank=True, max_length=255, verbose_name='Navegador')),
                ('status', models.CharField(choices=[('nova', 'Nova'), ('lida', 'Lida'), ('resolvida', 'Resolvida')], db_index=True, default='nova', max_length=20, verbose_name='Situação')),
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True, verbose_name='Enviada em')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='Atualizada em')),
                ('user', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='mensagens_suporte', to=settings.AUTH_USER_MODEL, verbose_name='Usuário')),
            ],
            options={
                'verbose_name': 'Mensagem de suporte',
                'verbose_name_plural': 'Mensagens de suporte',
                'db_table': 'tb_suporte_mensagem',
                'ordering': ['-created_at'],
            },
        ),
    ]
