from django.conf import settings
from django.db import models

from . import municipios


class UserProfile(models.Model):
    # Objetivos: o usuário marca um ou mais (campo `objetivos`, lista de chaves).
    OBJETIVO_DUE_DILIGENCE = 'due_diligence'
    OBJETIVO_REGULARIZACAO = 'regularizacao_ambiental'
    OBJETIVO_CREDITO_RURAL = 'credito_rural'
    OBJETIVO_LICENCIAMENTO = 'licenciamento'
    OBJETIVO_GEORREFERENCIAMENTO = 'georreferenciamento'
    OBJETIVO_ESTUDAR = 'estudar'
    OBJETIVO_OUTRO = 'outro'

    OBJETIVO_CHOICES = [
        (OBJETIVO_DUE_DILIGENCE, 'Compra e venda de imóvel (due diligence)'),
        (OBJETIVO_REGULARIZACAO, 'Regularização ambiental (CAR/PRA)'),
        (OBJETIVO_CREDITO_RURAL, 'Crédito rural'),
        (OBJETIVO_LICENCIAMENTO, 'Licenciamento ambiental'),
        (OBJETIVO_GEORREFERENCIAMENTO, 'Georreferenciamento / SIGEF'),
        (OBJETIVO_ESTUDAR, 'Estudo / pesquisa'),
        (OBJETIVO_OUTRO, 'Outro'),
    ]
    # Respostas do questionário antigo (uma escolha só). Não são mais
    # oferecidas, mas continuam com nome nas telas para quem as escolheu.
    OBJETIVO_ANTIGO_LABELS = {
        'analisar_propriedades': 'Analisar propriedades',
        'agilizar_demanda': 'Agilizar demanda de trabalho',
    }
    OBJETIVO_LABELS = {**OBJETIVO_ANTIGO_LABELS, **dict(OBJETIVO_CHOICES)}

    PROFISSAO_ENGENHEIRO_AGRONOMO = 'engenheiro_agronomo'
    PROFISSAO_ENGENHEIRO_AMBIENTAL = 'engenheiro_ambiental'
    PROFISSAO_ENGENHEIRO_FLORESTAL = 'engenheiro_florestal'
    PROFISSAO_TOPOGRAFO = 'topografo'
    PROFISSAO_GEOGRAFO = 'geografo'
    PROFISSAO_GEOLOGO = 'geologo'
    PROFISSAO_TECNICO_AGRICOLA = 'tecnico_agricola'
    PROFISSAO_ADVOGADO = 'advogado'
    PROFISSAO_CORRETOR = 'corretor_imoveis'
    PROFISSAO_ANALISTA_CREDITO = 'analista_credito'
    PROFISSAO_SERVIDOR_PUBLICO = 'servidor_publico'
    PROFISSAO_PRODUTOR_RURAL = 'produtor_rural'
    PROFISSAO_CONSULTOR_AMBIENTAL = 'consultor_ambiental'
    PROFISSAO_ESTUDANTE = 'estudante'
    PROFISSAO_OUTRO = 'outro'

    PROFISSAO_CHOICES = [
        (PROFISSAO_ENGENHEIRO_AGRONOMO, 'Engenheiro(a) Agrônomo(a)'),
        (PROFISSAO_ENGENHEIRO_AMBIENTAL, 'Engenheiro(a) Ambiental'),
        (PROFISSAO_ENGENHEIRO_FLORESTAL, 'Engenheiro(a) Florestal'),
        (PROFISSAO_TOPOGRAFO, 'Topógrafo(a)'),
        (PROFISSAO_GEOGRAFO, 'Geógrafo(a) / Geoprocessamento'),
        (PROFISSAO_GEOLOGO, 'Geólogo(a)'),
        (PROFISSAO_TECNICO_AGRICOLA, 'Técnico(a) Agrícola'),
        (PROFISSAO_ADVOGADO, 'Advogado(a)'),
        (PROFISSAO_CORRETOR, 'Corretor(a) de Imóveis Rurais'),
        (PROFISSAO_ANALISTA_CREDITO, 'Analista de Crédito Rural'),
        (PROFISSAO_SERVIDOR_PUBLICO, 'Servidor(a) Público(a)'),
        (PROFISSAO_PRODUTOR_RURAL, 'Produtor(a) Rural'),
        (PROFISSAO_CONSULTOR_AMBIENTAL, 'Consultor(a) Ambiental'),
        (PROFISSAO_ESTUDANTE, 'Estudante'),
        (PROFISSAO_OUTRO, 'Outro'),
    ]

    VINCULO_AUTONOMO = 'autonomo'
    VINCULO_EMPRESA = 'empresa'
    VINCULO_ORGAO_PUBLICO = 'orgao_publico'
    VINCULO_BANCO = 'banco_cooperativa'
    VINCULO_ESTUDANTE = 'estudante'

    VINCULO_CHOICES = [
        (VINCULO_AUTONOMO, 'Autônomo(a)'),
        (VINCULO_EMPRESA, 'Empresa ou escritório'),
        (VINCULO_ORGAO_PUBLICO, 'Órgão público'),
        (VINCULO_BANCO, 'Banco ou cooperativa'),
        (VINCULO_ESTUDANTE, 'Estudante'),
    ]
    # Vínculos em que faz sentido perguntar o nome da empresa/órgão.
    VINCULOS_COM_EMPRESA = (VINCULO_EMPRESA, VINCULO_ORGAO_PUBLICO, VINCULO_BANCO)

    VOLUME_CHOICES = [
        ('nenhum', 'Ainda não analiso'),
        ('1_5', 'De 1 a 5'),
        ('6_20', 'De 6 a 20'),
        ('20_mais', 'Mais de 20'),
    ]

    ORIGEM_OUTRO = 'outro'
    ORIGEM_CHOICES = [
        ('instagram', 'Instagram'),
        ('google', 'Google'),
        ('indicacao', 'Indicação de alguém'),
        ('cliente_agropassos', 'Já sou cliente da Agropassos'),
        ('evento', 'Evento ou curso'),
        (ORIGEM_OUTRO, 'Outro'),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='profile',
        verbose_name='Usuário',
    )
    nome = models.CharField(max_length=150, blank=True, verbose_name='Nome')
    whatsapp = models.CharField(max_length=20, blank=True, verbose_name='WhatsApp')
    aceita_contato = models.BooleanField(
        default=False,
        verbose_name='Aceita contato da Agropassos',
        help_text='Autorizou, no questionário inicial, receber contato da Agropassos.',
    )
    municipio = models.CharField(
        max_length=10,
        blank=True,
        verbose_name='Município',
        help_text='Código IBGE do município do Tocantins, ou "fora_to" (fora do Tocantins).',
    )
    objetivos = models.JSONField(
        default=list,
        blank=True,
        verbose_name='Objetivos na plataforma',
    )
    objetivo_outro = models.CharField(
        max_length=150,
        blank=True,
        verbose_name='Objetivo (outro)',
    )
    profissao = models.CharField(
        max_length=30,
        choices=PROFISSAO_CHOICES,
        blank=True,
        verbose_name='Profissão',
    )
    profissao_outro = models.CharField(
        max_length=150,
        blank=True,
        verbose_name='Profissão (outra)',
    )
    vinculo = models.CharField(
        max_length=30,
        choices=VINCULO_CHOICES,
        blank=True,
        verbose_name='Vínculo de trabalho',
    )
    empresa = models.CharField(max_length=150, blank=True, verbose_name='Empresa ou órgão')
    volume_mensal = models.CharField(
        max_length=10,
        choices=VOLUME_CHOICES,
        blank=True,
        verbose_name='Imóveis analisados por mês',
    )
    origem = models.CharField(
        max_length=30,
        choices=ORIGEM_CHOICES,
        blank=True,
        verbose_name='Como conheceu a plataforma',
    )
    origem_outro = models.CharField(max_length=150, blank=True, verbose_name='Como conheceu (outro)')
    onboarding_completo = models.BooleanField(default=False, verbose_name='Onboarding concluído')
    # Tour guiado da plataforma (ver authentication/tour.py e analysis/js/tour.js):
    # só os usuários novos o recebem sozinho, uma vez por tela.
    tour_guiado = models.BooleanField(
        default=True,
        verbose_name='Mostrar tour guiado',
        help_text='Abre o tour sozinho na primeira visita a cada tela. Desmarque para não mostrar mais.',
    )
    tours_vistos = models.JSONField(
        default=list,
        blank=True,
        verbose_name='Tours já vistos',
        help_text='Telas cujo tour o usuário já concluiu ou fechou. Esvazie a lista para mostrar de novo.',
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Criado em')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Atualizado em')

    class Meta:
        db_table = 'tb_usuario_perfil'
        verbose_name = 'Perfil de Usuário'
        verbose_name_plural = 'Perfis de Usuário'

    def __str__(self):
        return f'Perfil de {self.user.username}'

    def objetivos_exibicao(self):
        """Nomes dos objetivos marcados; "Outro" vira o texto que a pessoa escreveu."""
        nomes = []
        for chave in self.objetivos or []:
            if chave == self.OBJETIVO_OUTRO and self.objetivo_outro:
                nomes.append(self.objetivo_outro)
            else:
                nomes.append(self.OBJETIVO_LABELS.get(chave, chave))
        return nomes

    def objetivo_exibicao(self):
        return ', '.join(self.objetivos_exibicao())

    def profissao_exibicao(self):
        if self.profissao == self.PROFISSAO_OUTRO and self.profissao_outro:
            return self.profissao_outro
        return self.get_profissao_display() if self.profissao else ''

    def municipio_exibicao(self):
        return municipios.nome(self.municipio)

    def origem_exibicao(self):
        if self.origem == self.ORIGEM_OUTRO and self.origem_outro:
            return self.origem_outro
        return self.get_origem_display() if self.origem else ''

    def whatsapp_link(self):
        """Link wa.me (com o 55 do Brasil) para o número guardado."""
        digitos = ''.join(c for c in self.whatsapp if c.isdigit())
        return f'https://wa.me/55{digitos}' if digitos else ''
