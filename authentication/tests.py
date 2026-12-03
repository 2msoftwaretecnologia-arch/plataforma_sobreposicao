import importlib
import json
import re
from pathlib import Path
from datetime import datetime, timedelta, timezone as dt_timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.template import Context, Template
from django.test import RequestFactory, SimpleTestCase
from django.utils import timezone

from . import tour
from .views import tour_view

# Sem banco: o banco local é o de produção (túnel SSH), então os testes do
# tour simulam o UserProfile em vez de criar um banco de teste lá.


def usuario(pk=1):
    return SimpleNamespace(pk=pk, is_authenticated=True, is_active=True, is_staff=False)


def perfil(tour_guiado=True, vistos=()):
    return SimpleNamespace(tour_guiado=tour_guiado, tours_vistos=list(vistos), save=Mock())


class DeveAbrirSozinhoTests(SimpleTestCase):
    def consulta(self, objects, resultado):
        objects.filter.return_value.only.return_value.first.return_value = resultado

    @patch('authentication.tour.UserProfile.objects')
    def test_usuario_novo_ve_o_tour_de_cada_tela_uma_vez(self, objects):
        self.consulta(objects, perfil(vistos=['explorar']))
        self.assertTrue(tour.deve_abrir_sozinho(usuario(), 'resultado'))
        self.assertFalse(tour.deve_abrir_sozinho(usuario(), 'explorar'))

    @patch('authentication.tour.UserProfile.objects')
    def test_tour_desligado_ou_sem_perfil_nao_abre(self, objects):
        self.consulta(objects, perfil(tour_guiado=False))
        self.assertFalse(tour.deve_abrir_sozinho(usuario(), 'explorar'))
        self.consulta(objects, None)
        self.assertFalse(tour.deve_abrir_sozinho(usuario(), 'explorar'))

    @patch('authentication.tour.UserProfile.objects')
    def test_anonimo_e_chave_desconhecida_nem_consultam(self, objects):
        self.assertFalse(tour.deve_abrir_sozinho(AnonymousUser(), 'explorar'))
        self.assertFalse(tour.deve_abrir_sozinho(None, 'explorar'))
        self.assertFalse(tour.deve_abrir_sozinho(usuario(), 'painel'))
        objects.filter.assert_not_called()


class RegistrarTests(SimpleTestCase):
    @patch('authentication.tour.UserProfile.objects')
    def test_visto_acrescenta_sem_repetir(self, objects):
        p = perfil(vistos=['explorar'])
        objects.get_or_create.return_value = (p, False)
        tour.registrar(usuario(), 'resultado')
        tour.registrar(usuario(), 'resultado')
        self.assertEqual(p.tours_vistos, ['explorar', 'resultado'])
        self.assertTrue(p.tour_guiado)
        p.save.assert_called_with(update_fields=['tours_vistos', 'updated_at'])

    @patch('authentication.tour.UserProfile.objects')
    def test_desligar_para_os_tours_automaticos(self, objects):
        p = perfil()
        objects.get_or_create.return_value = (p, False)
        tour.registrar(usuario(), 'explorar', 'desligar')
        self.assertFalse(p.tour_guiado)
        self.assertEqual(p.tours_vistos, ['explorar'])
        p.save.assert_called_with(update_fields=['tours_vistos', 'updated_at', 'tour_guiado'])

    @patch('authentication.tour.UserProfile.objects')
    def test_perfil_criado_aqui_nasce_sem_tour(self, objects):
        objects.get_or_create.return_value = (perfil(tour_guiado=False), True)
        user = usuario()
        tour.registrar(user, 'historico')
        objects.get_or_create.assert_called_once_with(user=user, defaults={'tour_guiado': False})

    @patch('authentication.tour.UserProfile.objects')
    def test_chave_ou_acao_invalida(self, objects):
        with self.assertRaises(ValueError):
            tour.registrar(usuario(), 'painel')
        with self.assertRaises(ValueError):
            tour.registrar(usuario(), 'explorar', 'apagar')
        objects.get_or_create.assert_not_called()


class TourViewTests(SimpleTestCase):
    def setUp(self):
        self.rf = RequestFactory()

    def post(self, data, user=None):
        request = self.rf.post('/auth/tour/', data)
        request.user = user or usuario()
        request._dont_enforce_csrf_checks = True
        return tour_view(request)

    @patch('authentication.views.tour.registrar')
    def test_registra_e_responde_204(self, registrar):
        resposta = self.post({'tour': 'explorar', 'acao': 'desligar'})
        self.assertEqual(resposta.status_code, 204)
        self.assertEqual(registrar.call_args.args[1:], ('explorar', 'desligar'))

    @patch('authentication.views.tour.registrar', side_effect=ValueError)
    def test_tour_invalido_da_400(self, registrar):
        self.assertEqual(self.post({'tour': 'xyz'}).status_code, 400)

    def test_so_post_e_so_logado(self):
        request = self.rf.get('/auth/tour/')
        request.user = usuario()
        self.assertEqual(tour_view(request).status_code, 405)
        request = self.rf.post('/auth/tour/', {'tour': 'explorar'})
        request.user = AnonymousUser()
        self.assertEqual(tour_view(request).status_code, 302)


class MigracaoTests(SimpleTestCase):
    def test_desliga_o_tour_so_de_quem_ja_passou_do_questionario(self):
        migracao = importlib.import_module('authentication.migrations.0002_userprofile_tour_guiado')
        modelo = MagicMock()
        apps = Mock(get_model=Mock(return_value=modelo))
        migracao.desligar_para_quem_ja_usa(apps, None)
        apps.get_model.assert_called_once_with('authentication', 'UserProfile')
        modelo.objects.filter.assert_called_once_with(onboarding_completo=True)
        modelo.objects.filter.return_value.update.assert_called_once_with(tour_guiado=False)


class TagDoTourTests(SimpleTestCase):
    def renderizar(self, chave='explorar'):
        request = RequestFactory().get('/')
        request.user = usuario()
        return Template("{% load tour_guiado %}{% tour_guiado '" + chave + "' %}").render(Context({'request': request}))

    def config(self, html):
        bloco = re.search(r'<script id="tg-config" type="application/json">(.*?)</script>', html).group(1)
        return json.loads(bloco)

    @patch('authentication.templatetags.tour_guiado.tour.deve_abrir_sozinho', return_value=True)
    def test_entrega_a_configuracao_e_os_arquivos(self, deve):
        html = self.renderizar('resultado')
        cfg = self.config(html)
        self.assertEqual(cfg['chave'], 'resultado')
        self.assertTrue(cfg['auto'])
        self.assertEqual(cfg['url'], '/auth/tour/')
        self.assertTrue(cfg['csrf'])
        self.assertIn('analysis/js/tour.js', html)
        self.assertIn('analysis/css/tour.css', html)

    @patch('authentication.templatetags.tour_guiado.tour.deve_abrir_sozinho', return_value=False)
    def test_quem_ja_viu_recebe_o_tour_so_para_rever(self, deve):
        self.assertFalse(self.config(self.renderizar())['auto'])


class TelasDoTourTests(SimpleTestCase):
    """As chaves usadas nas telas, as conhecidas pelo servidor e as que têm
    passos no tour.js precisam ser as mesmas."""

    raiz = Path(settings.BASE_DIR)

    def test_chaves_batem_entre_templates_servidor_e_js(self):
        templates = {}
        for arquivo in (self.raiz / 'analysis' / 'templates' / 'analysis').glob('*.html'):
            for chave in re.findall(r"{% tour_guiado '(\w+)' %}", arquivo.read_text(encoding='utf-8')):
                templates[chave] = arquivo.name
        js = (self.raiz / 'analysis' / 'static' / 'analysis' / 'js' / 'tour.js').read_text(encoding='utf-8')
        bloco = js[js.index('var TOURS = {'):js.index('var definicao')]
        no_js = set(re.findall(r'^ {8}(\w+): \{$', bloco, flags=re.M))

        self.assertEqual(set(templates), set(tour.TOURS))
        self.assertEqual(no_js, set(tour.TOURS))

    def test_cada_tela_com_tour_tem_o_como_usar(self):
        for nome in ('explorar', 'results', 'historico', 'localizacoes', 'bases_3d', 'interface_simples'):
            html = (self.raiz / 'analysis' / 'templates' / 'analysis' / f'{nome}.html').read_text(encoding='utf-8')
            self.assertIn('data-tour-replay', html, nome)

    def test_painel_administrativo_nao_tem_tour(self):
        for arquivo in (self.raiz / 'control_panel' / 'templates').rglob('*.html'):
            self.assertNotIn('tour_guiado', arquivo.read_text(encoding='utf-8'), arquivo.name)


# ---------------------------------------------------------------------------
# Questionário inicial
# ---------------------------------------------------------------------------

from django import forms as dj_forms  # noqa: E402

from . import municipios  # noqa: E402
from .forms import OnboardingForm, normalizar_whatsapp  # noqa: E402
from .models import UserProfile  # noqa: E402


class WhatsappTests(SimpleTestCase):
    def test_formata_celular_e_fixo_com_ou_sem_ddi(self):
        self.assertEqual(normalizar_whatsapp('63 99999-1234'), '(63) 99999-1234')
        self.assertEqual(normalizar_whatsapp('+55 (63) 99999-1234'), '(63) 99999-1234')
        self.assertEqual(normalizar_whatsapp('6332151234'), '(63) 3215-1234')
        self.assertEqual(normalizar_whatsapp('  '), '')

    def test_recusa_numero_sem_ddd_ou_incompleto(self):
        for valor in ('99999-1234', '063999991234', '123'):
            with self.assertRaises(dj_forms.ValidationError, msg=valor):
                normalizar_whatsapp(valor)

    def test_link_do_whatsapp(self):
        self.assertEqual(UserProfile(whatsapp='(63) 99999-1234').whatsapp_link(), 'https://wa.me/5563999991234')
        self.assertEqual(UserProfile().whatsapp_link(), '')


class MunicipiosTests(SimpleTestCase):
    def test_lista_os_municipios_do_brasil_por_estado(self):
        self.assertEqual(len(municipios.estados()), 27)
        self.assertGreater(len(municipios.todos()), 5500)
        self.assertEqual(len(municipios.municipios_da_uf('TO')), 139)
        self.assertEqual(municipios.uf_de('3550308'), 'SP')
        self.assertEqual(municipios.nome('1721000'), 'Palmas – TO')
        self.assertEqual(municipios.nome(''), '')

    def test_codigo_ibge_comeca_pelo_codigo_do_estado(self):
        codigos_uf = {'TO': '17', 'SP': '35', 'GO': '52'}
        for uf, prefixo in codigos_uf.items():
            self.assertTrue(all(c.startswith(prefixo) for c, _ in municipios.municipios_da_uf(uf)), uf)


class OnboardingFormTests(SimpleTestCase):
    PALMAS = '1721000'

    def dados(self, **extra):
        dados = {
            'nome': '  Maria   da Silva ',
            'whatsapp': '63999991234',
            'uf': 'TO',
            'municipio': self.PALMAS,
            'profissao': UserProfile.PROFISSAO_ENGENHEIRO_AGRONOMO,
            'vinculo': UserProfile.VINCULO_AUTONOMO,
            'objetivos': [UserProfile.OBJETIVO_DUE_DILIGENCE, UserProfile.OBJETIVO_CREDITO_RURAL],
        }
        dados.update(extra)
        return dados

    def form(self, **extra):
        return OnboardingForm(self.dados(**extra), instance=UserProfile())

    def test_respostas_validas_sao_gravadas_limpas(self):
        form = self.form(aceita_contato='on', volume_mensal='6_20', origem='instagram')
        self.assertTrue(form.is_valid(), form.errors)
        perfil = form.save(commit=False)
        self.assertEqual(perfil.nome, 'Maria da Silva')
        self.assertEqual(perfil.whatsapp, '(63) 99999-1234')
        self.assertEqual(perfil.objetivos, ['due_diligence', 'credito_rural'])
        self.assertTrue(perfil.aceita_contato)
        self.assertEqual(perfil.municipio_exibicao(), 'Palmas – TO')
        self.assertEqual(perfil.objetivo_exibicao(), 'Compra e venda de imóvel (due diligence), Crédito rural')

    def test_opcionais_podem_ficar_em_branco(self):
        form = self.form(whatsapp='', volume_mensal='', origem='')
        self.assertTrue(form.is_valid(), form.errors)
        self.assertFalse(form.save(commit=False).aceita_contato)

    def test_obrigatorios(self):
        form = OnboardingForm({}, instance=UserProfile())
        self.assertFalse(form.is_valid())
        self.assertEqual(set(form.errors), {'nome', 'uf', 'municipio', 'profissao', 'vinculo', 'objetivos'})

    def test_outro_exige_o_texto(self):
        form = self.form(objetivos=['outro'], profissao='outro', origem='outro')
        self.assertFalse(form.is_valid())
        self.assertEqual(set(form.errors), {'objetivo_outro', 'profissao_outro', 'origem_outro'})

    def test_textos_de_outro_e_empresa_somem_quando_nao_se_aplicam(self):
        form = self.form(objetivo_outro='x', profissao_outro='y', origem_outro='z', empresa='Fazenda')
        self.assertTrue(form.is_valid(), form.errors)
        perfil = form.save(commit=False)
        self.assertEqual((perfil.objetivo_outro, perfil.profissao_outro, perfil.origem_outro, perfil.empresa), ('', '', '', ''))

        form = self.form(vinculo=UserProfile.VINCULO_BANCO, empresa=' Banco da Amazônia ')
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save(commit=False).empresa, 'Banco da Amazônia')

    def test_municipio_e_vinculo_so_aceitam_as_opcoes(self):
        form = self.form(municipio='9999999', vinculo='')
        self.assertFalse(form.is_valid())
        self.assertIn('municipio', form.errors)
        self.assertIn('vinculo', form.errors)

    def test_municipio_de_outro_estado(self):
        form = self.form(uf='SP', municipio='3550308')  # São Paulo
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save(commit=False).municipio_exibicao(), 'São Paulo – SP')

        form = self.form(uf='SP')  # Palmas não é de SP
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors['municipio'], ['Esse município não é do estado escolhido.'])

    def test_select_mostra_so_os_municipios_do_estado(self):
        def opcoes(form):
            return [v for v, _ in form.fields['municipio'].widget.choices if v]
        self.assertEqual(len(opcoes(OnboardingForm(instance=UserProfile()))), 139)  # TO por padrão
        self.assertTrue(all(v.startswith('52') for v in opcoes(OnboardingForm({'uf': 'GO'}, instance=UserProfile()))))
        self.assertTrue(all(v.startswith('35') for v in opcoes(OnboardingForm(instance=UserProfile(municipio='3550308')))))

    def test_objetivo_do_questionario_antigo_aparece_mas_nao_volta_marcado(self):
        perfil = UserProfile(objetivos=['analisar_propriedades'])
        self.assertEqual(perfil.objetivo_exibicao(), 'Analisar propriedades')
        self.assertEqual(OnboardingForm(instance=perfil).initial['objetivos'], [])

    def test_tela_renderiza_todas_as_perguntas(self):
        from django.template.loader import render_to_string
        request = RequestFactory().get('/auth/onboarding/', HTTP_HOST='127.0.0.1')
        request.user = usuario()
        html = render_to_string('authentication/onboarding.html', {
            'form': OnboardingForm(instance=UserProfile()), 'next': '',
            'vinculos_com_empresa': json.dumps(UserProfile.VINCULOS_COM_EMPRESA),
        }, request=request)
        for nome in ('nome', 'whatsapp', 'uf', 'municipio', 'profissao', 'vinculo', 'empresa',
                     'volume_mensal', 'objetivos', 'origem', 'aceita_contato'):
            self.assertIn(f'name="{nome}"', html, nome)
        self.assertIn('Palmas', html)


class MigracaoQuestionarioTests(SimpleTestCase):
    def test_copia_o_objetivo_antigo_para_a_lista(self):
        migracao = importlib.import_module('authentication.migrations.0003_questionario_ampliado')
        modelo = MagicMock()
        modelo.objects.exclude.return_value.only.return_value = [SimpleNamespace(pk=7, objetivo='estudar')]
        apps = Mock(get_model=Mock(return_value=modelo))
        migracao.copiar_objetivo(apps, None)
        modelo.objects.exclude.assert_called_once_with(objetivo='')
        modelo.objects.filter.assert_called_once_with(pk=7)
        modelo.objects.filter.return_value.update.assert_called_once_with(objetivos=['estudar'])


class NomeDaEmpresaTests(SimpleTestCase):
    """No cadastro aparece só o nome 2M Software (nunca o de outra empresa)."""

    def test_questionario_nao_cita_a_agropassos(self):
        request = RequestFactory().get('/auth/onboarding/', HTTP_HOST='127.0.0.1')
        request.user = usuario()
        from django.template.loader import render_to_string
        html = render_to_string('authentication/onboarding.html', {
            'form': OnboardingForm(instance=UserProfile()), 'next': '',
            'vinculos_com_empresa': json.dumps(UserProfile.VINCULOS_COM_EMPRESA),
        }, request=request)
        self.assertNotIn('agropassos', html.lower())
        self.assertIn('2M Software', html)
        textos = [str(t) for _, t in UserProfile.ORIGEM_CHOICES] + [
            str(UserProfile._meta.get_field('aceita_contato').verbose_name),
            str(UserProfile._meta.get_field('aceita_contato').help_text)]
        self.assertFalse([t for t in textos if 'agropassos' in t.lower()])
        for nome in ('register.html', 'login.html'):
            caminho = Path(settings.BASE_DIR) / 'authentication' / 'templates' / 'authentication' / nome
            if caminho.exists():
                self.assertNotIn('agropassos', caminho.read_text(encoding='utf-8').lower(), nome)

    def test_migracao_converte_quem_marcou_cliente(self):
        migracao = importlib.import_module('authentication.migrations.0006_nome_da_empresa')
        modelo = MagicMock()
        migracao.renomear_cliente(Mock(get_model=Mock(return_value=modelo)), None)
        modelo.objects.filter.assert_called_once_with(origem='cliente_agropassos')
        modelo.objects.filter.return_value.update.assert_called_once_with(origem='cliente_2m')


class AberturaDepoisDoLoginTests(SimpleTestCase):
    """"powered by 2M" (swarm-intro.js): só no primeiro login do dia."""

    def _renderiza(self, request):
        return Template('{% load swarm_intro %}{% swarm_intro_pending as s %}{{ s }}').render(
            Context({'request': request}))

    def test_tag_consome_a_marca_da_sessao_uma_vez(self):
        request = RequestFactory().get('/')
        request.session = {'swarm_intro': True}
        self.assertEqual(self._renderiza(request), 'True')
        self.assertEqual(self._renderiza(request), 'False')

    def test_tag_sem_sessao(self):
        self.assertEqual(self._renderiza(RequestFactory().get('/')), 'False')

    def _login(self, ultimo_login):
        from django.contrib.auth.views import LoginView
        from .views import CustomLoginView
        request = RequestFactory().post('/entrar/')
        request.session = {}
        view = CustomLoginView()
        view.setup(request)
        form = Mock()
        form.get_user.return_value = SimpleNamespace(last_login=ultimo_login)
        with patch.object(LoginView, 'form_valid', return_value='resposta'):
            self.assertEqual(view.form_valid(form), 'resposta')
        return request.session

    def test_primeiro_login_do_dia_marca_a_abertura(self):
        self.assertIs(self._login(None)['swarm_intro'], True)
        ontem = timezone.now() - timedelta(days=1)
        self.assertIs(self._login(ontem)['swarm_intro'], True)

    def test_segundo_login_no_mesmo_dia_nao_marca(self):
        self.assertNotIn('swarm_intro', self._login(timezone.now()))

    def test_dia_conta_no_horario_de_brasilia(self):
        from .views import primeiro_login_do_dia
        # 23h de Brasília (02h UTC do dia seguinte) e 08h de Brasília: mesmo dia lá.
        noite = datetime(2026, 12, 4, 2, 0, tzinfo=dt_timezone.utc)
        manha = datetime(2026, 12, 3, 11, 0, tzinfo=dt_timezone.utc)
        self.assertFalse(primeiro_login_do_dia(manha, agora=noite))
        # 20h e 22h de Brasília (23h e 01h UTC): mesmo dia em Brasília, dias diferentes em UTC.
        self.assertFalse(primeiro_login_do_dia(datetime(2026, 12, 3, 23, 0, tzinfo=dt_timezone.utc),
                                               agora=datetime(2026, 12, 4, 1, 0, tzinfo=dt_timezone.utc)))
        # Virou o dia em Brasília (00h05 de lá = 03h05 UTC).
        self.assertTrue(primeiro_login_do_dia(datetime(2026, 12, 4, 2, 50, tzinfo=dt_timezone.utc),
                                              agora=datetime(2026, 12, 4, 3, 5, tzinfo=dt_timezone.utc)))

