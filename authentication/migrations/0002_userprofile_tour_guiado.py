from django.db import migrations, models


def desligar_para_quem_ja_usa(apps, schema_editor):
    """O tour é para usuários novos: quem já usa a plataforma não o recebe.
    Quem se cadastrou mas não passou do questionário inicial (o middleware
    não deixa entrar antes dele) ainda não viu nada e fica com o tour."""
    UserProfile = apps.get_model('authentication', 'UserProfile')
    UserProfile.objects.filter(onboarding_completo=True).update(tour_guiado=False)


class Migration(migrations.Migration):

    dependencies = [
        ('authentication', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='userprofile',
            name='tour_guiado',
            field=models.BooleanField(
                default=True,
                help_text='Abre o tour sozinho na primeira visita a cada tela. Desmarque para não mostrar mais.',
                verbose_name='Mostrar tour guiado',
            ),
        ),
        migrations.AddField(
            model_name='userprofile',
            name='tours_vistos',
            field=models.JSONField(
                blank=True,
                default=list,
                help_text='Telas cujo tour o usuário já concluiu ou fechou. Esvazie a lista para mostrar de novo.',
                verbose_name='Tours já vistos',
            ),
        ),
        migrations.RunPython(desligar_para_quem_ja_usa, migrations.RunPython.noop),
    ]
