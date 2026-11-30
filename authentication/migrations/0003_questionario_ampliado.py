"""Questionário inicial ampliado: contato, município, vínculo, volume,
origem e objetivos com mais de uma escolha.

O objetivo antigo (uma escolha só, campo `objetivo`) é copiado para a lista
`objetivos`; o campo velho só é apagado na 0004, em outra transação (no
Postgres, atualizar linhas e alterar a tabela na mesma transação pode falhar).
"""
from django.db import migrations, models


def copiar_objetivo(apps, schema_editor):
    UserProfile = apps.get_model('authentication', 'UserProfile')
    for perfil in UserProfile.objects.exclude(objetivo='').only('pk', 'objetivo'):
        UserProfile.objects.filter(pk=perfil.pk).update(objetivos=[perfil.objetivo])


def voltar_objetivo(apps, schema_editor):
    UserProfile = apps.get_model('authentication', 'UserProfile')
    for perfil in UserProfile.objects.only('pk', 'objetivos'):
        if perfil.objetivos:
            UserProfile.objects.filter(pk=perfil.pk).update(objetivo=perfil.objetivos[0][:30])


class Migration(migrations.Migration):

    dependencies = [
        ('authentication', '0002_userprofile_tour_guiado'),
    ]

    operations = [
        migrations.AddField(
            model_name='userprofile',
            name='aceita_contato',
            field=models.BooleanField(default=False, help_text='Autorizou, no questionário inicial, receber contato da Agropassos.', verbose_name='Aceita contato da Agropassos'),
        ),
        migrations.AddField(
            model_name='userprofile',
            name='empresa',
            field=models.CharField(blank=True, max_length=150, verbose_name='Empresa ou órgão'),
        ),
        migrations.AddField(
            model_name='userprofile',
            name='municipio',
            field=models.CharField(blank=True, help_text='Código IBGE do município do Tocantins, ou "fora_to" (fora do Tocantins).', max_length=10, verbose_name='Município'),
        ),
        migrations.AddField(
            model_name='userprofile',
            name='nome',
            field=models.CharField(blank=True, max_length=150, verbose_name='Nome'),
        ),
        migrations.AddField(
            model_name='userprofile',
            name='objetivos',
            field=models.JSONField(blank=True, default=list, verbose_name='Objetivos na plataforma'),
        ),
        migrations.AddField(
            model_name='userprofile',
            name='origem',
            field=models.CharField(blank=True, choices=[('instagram', 'Instagram'), ('google', 'Google'), ('indicacao', 'Indicação de alguém'), ('cliente_agropassos', 'Já sou cliente da Agropassos'), ('evento', 'Evento ou curso'), ('outro', 'Outro')], max_length=30, verbose_name='Como conheceu a plataforma'),
        ),
        migrations.AddField(
            model_name='userprofile',
            name='origem_outro',
            field=models.CharField(blank=True, max_length=150, verbose_name='Como conheceu (outro)'),
        ),
        migrations.AddField(
            model_name='userprofile',
            name='vinculo',
            field=models.CharField(blank=True, choices=[('autonomo', 'Autônomo(a)'), ('empresa', 'Empresa ou escritório'), ('orgao_publico', 'Órgão público'), ('banco_cooperativa', 'Banco ou cooperativa'), ('estudante', 'Estudante')], max_length=30, verbose_name='Vínculo de trabalho'),
        ),
        migrations.AddField(
            model_name='userprofile',
            name='volume_mensal',
            field=models.CharField(blank=True, choices=[('nenhum', 'Ainda não analiso'), ('1_5', 'De 1 a 5'), ('6_20', 'De 6 a 20'), ('20_mais', 'Mais de 20')], max_length=10, verbose_name='Imóveis analisados por mês'),
        ),
        migrations.AddField(
            model_name='userprofile',
            name='whatsapp',
            field=models.CharField(blank=True, max_length=20, verbose_name='WhatsApp'),
        ),
        migrations.AlterField(
            model_name='userprofile',
            name='profissao',
            field=models.CharField(blank=True, choices=[('engenheiro_agronomo', 'Engenheiro(a) Agrônomo(a)'), ('engenheiro_ambiental', 'Engenheiro(a) Ambiental'), ('engenheiro_florestal', 'Engenheiro(a) Florestal'), ('topografo', 'Topógrafo(a)'), ('geografo', 'Geógrafo(a) / Geoprocessamento'), ('geologo', 'Geólogo(a)'), ('tecnico_agricola', 'Técnico(a) Agrícola'), ('advogado', 'Advogado(a)'), ('corretor_imoveis', 'Corretor(a) de Imóveis Rurais'), ('analista_credito', 'Analista de Crédito Rural'), ('servidor_publico', 'Servidor(a) Público(a)'), ('produtor_rural', 'Produtor(a) Rural'), ('consultor_ambiental', 'Consultor(a) Ambiental'), ('estudante', 'Estudante'), ('outro', 'Outro')], max_length=30, verbose_name='Profissão'),
        ),
        migrations.RunPython(copiar_objetivo, voltar_objetivo),
    ]
