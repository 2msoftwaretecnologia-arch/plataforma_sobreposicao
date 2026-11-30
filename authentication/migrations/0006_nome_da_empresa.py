"""Nome da empresa no questionário: 2M Software no contato e na opção
"Já sou cliente".

A chave da opção mudou de `cliente_agropassos` para `cliente_2m`; quem já a
tinha marcado é convertido. Só a conversão mexe nos dados: as outras
operações mudam rótulos e não geram SQL.
"""
from django.db import migrations, models


def renomear_cliente(apps, schema_editor):
    UserProfile = apps.get_model('authentication', 'UserProfile')
    UserProfile.objects.filter(origem='cliente_agropassos').update(origem='cliente_2m')


def voltar_cliente(apps, schema_editor):
    UserProfile = apps.get_model('authentication', 'UserProfile')
    UserProfile.objects.filter(origem='cliente_2m').update(origem='cliente_agropassos')


class Migration(migrations.Migration):

    dependencies = [
        ('authentication', '0005_municipio_brasil'),
    ]

    operations = [
        migrations.AlterField(
            model_name='userprofile',
            name='aceita_contato',
            field=models.BooleanField(default=False, help_text='Autorizou, no questionário inicial, receber contato da 2M Software.', verbose_name='Aceita contato da 2M Software'),
        ),
        migrations.AlterField(
            model_name='userprofile',
            name='origem',
            field=models.CharField(blank=True, choices=[('instagram', 'Instagram'), ('google', 'Google'), ('indicacao', 'Indicação de alguém'), ('cliente_2m', 'Já sou cliente da 2M Software'), ('evento', 'Evento ou curso'), ('outro', 'Outro')], max_length=30, verbose_name='Como conheceu a plataforma'),
        ),
        migrations.RunPython(renomear_cliente, voltar_cliente),
    ]
