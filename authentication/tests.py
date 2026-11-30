import importlib
import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.template import Context, Template
from django.test import RequestFactory, SimpleTestCase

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
