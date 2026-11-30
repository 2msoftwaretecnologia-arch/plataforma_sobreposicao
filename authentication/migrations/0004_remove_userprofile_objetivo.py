from django.db import migrations


class Migration(migrations.Migration):
    """Apaga o objetivo de escolha única: a 0003 já o copiou para `objetivos`."""

    dependencies = [
        ('authentication', '0003_questionario_ampliado'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='userprofile',
            name='objetivo',
        ),
    ]
