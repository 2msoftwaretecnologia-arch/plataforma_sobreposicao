"""Entrar / criar conta com o Google (google.py e as views do retorno).

Sem banco: o banco local é o de produção (túnel SSH). Rodar só por nome:
    python manage.py test authentication.test_google
"""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory, SimpleTestCase, override_settings

from . import google
from .views import google_login_view, google_retorno_view

CONFIG = dict(
    GOOGLE_OAUTH_CLIENT_ID='cliente-teste',
    GOOGLE_OAUTH_CLIENT_SECRET='segredo-teste',
    GOOGLE_OAUTH_REDIRECT_URI='',
)


def requisicao(path='/auth/google/', sessao=None, **params):
    request = RequestFactory().get(path, params)
    request.session = sessao if sessao is not None else {}
    request.user = AnonymousUser()
    return request


@override_settings(**CONFIG)
class FluxoTests(SimpleTestCase):
    def test_url_de_autorizacao_guarda_state_e_next(self):
        request = requisicao()
        url = google.url_autorizacao(request, '/historico/')
        query = parse_qs(urlparse(url).query)

        self.assertTrue(url.startswith(google.AUTH_URL))
        self.assertEqual(query['client_id'], ['cliente-teste'])
        self.assertEqual(query['scope'], ['openid email profile'])
        self.assertEqual(query['redirect_uri'], ['http://testserver/auth/google/retorno/'])
        self.assertEqual(query['state'], [request.session[google.SESSAO_STATE]])
        self.assertEqual(request.session[google.SESSAO_NEXT], '/historico/')

    def test_state_diferente_e_recusado_e_sai_da_sessao(self):
        sessao = {google.SESSAO_STATE: 'certo', google.SESSAO_NEXT: '/x/'}
        with self.assertRaises(google.ErroGoogle):
            google.conferir_state(requisicao(sessao=sessao), 'errado')
        self.assertNotIn(google.SESSAO_STATE, sessao)

    def test_state_certo_devolve_o_next(self):
        sessao = {google.SESSAO_STATE: 'certo', google.SESSAO_NEXT: '/x/'}
        self.assertEqual(google.conferir_state(requisicao(sessao=sessao), 'certo'), '/x/')

    def test_sem_configuracao_o_botao_some(self):
        with override_settings(GOOGLE_OAUTH_CLIENT_ID=''):
            self.assertFalse(google.configurado())
            resposta = google_login_view(requisicao())
        self.assertEqual(resposta.url, '/auth/entrar/')

    def test_botao_manda_para_o_google_com_next_seguro(self):
        resposta = google_login_view(requisicao(next='https://malicioso.com/'))
        self.assertTrue(resposta.url.startswith(google.AUTH_URL))


class PerfilTests(SimpleTestCase):
    def test_exige_email_verificado(self):
        with self.assertRaises(google.ErroGoogle):
            google.email_verificado({'email': 'a@b.com', 'email_verified': False})
        self.assertEqual(google.email_verificado({'email': ' A@B.com ', 'email_verified': True}), 'a@b.com')

    def test_username_e_o_email_com_numero_se_ocupado(self):
        ocupados = {'ana@gmail.com', 'ana@gmail.com2'}
        self.assertEqual(google.username_livre('ana@gmail.com', ocupados.__contains__), 'ana@gmail.com3')
        self.assertEqual(google.username_livre('bia@gmail.com', ocupados.__contains__), 'bia@gmail.com')

    @patch('authentication.google.get_user_model')
    def test_entra_na_conta_que_ja_tem_o_email(self, get_user_model):
        existente = SimpleNamespace(is_active=True)
        get_user_model.return_value.objects.filter.return_value.__getitem__.return_value = [existente]
        user, criado = google.usuario_do_perfil({'email': 'a@b.com', 'email_verified': True})
        self.assertIs(user, existente)
        self.assertFalse(criado)

    @patch('authentication.google.get_user_model')
    def test_duas_contas_com_o_mesmo_email_nao_entra(self, get_user_model):
        get_user_model.return_value.objects.filter.return_value.__getitem__.return_value = [1, 2]
        with self.assertRaises(google.ErroGoogle):
            google.usuario_do_perfil({'email': 'a@b.com', 'email_verified': True})

    @patch('authentication.google.transaction.atomic', MagicMock())
    @patch('authentication.google.get_user_model')
    def test_cria_conta_sem_senha(self, get_user_model):
        User = get_user_model.return_value
        User.objects.filter.return_value.__getitem__.return_value = []
        User.objects.filter.return_value.exists.return_value = False
        user, criado = google.usuario_do_perfil({
            'email': 'Ana@Gmail.com', 'email_verified': True,
            'given_name': 'Ana', 'family_name': 'Souza',
        })
        self.assertTrue(criado)
        User.assert_called_with(username='ana@gmail.com', email='ana@gmail.com',
                                first_name='Ana', last_name='Souza')
        user.set_unusable_password.assert_called_once()
        user.save.assert_called_once()


@override_settings(**CONFIG)
@patch('authentication.views.login')
@patch('authentication.views.UserProfile.objects')
@patch('authentication.google.perfil_do_codigo',
       return_value={'email': 'ana@gmail.com', 'email_verified': True, 'name': 'Ana Souza'})
class RetornoTests(SimpleTestCase):
    def retorno(self, **params):
        sessao = {google.SESSAO_STATE: 'st', google.SESSAO_NEXT: '/historico/'}
        return google_retorno_view(requisicao('/auth/google/retorno/', sessao, state='st', **params))

    def test_conta_nova_vai_para_o_questionario_com_nome_preenchido(self, _perfil, profiles, login):
        profile = SimpleNamespace(nome='', onboarding_completo=False, save=MagicMock())
        profiles.get_or_create.return_value = (profile, True)
        user = SimpleNamespace(last_login=None)
        with patch('authentication.google.usuario_do_perfil', return_value=(user, True)):
            resposta = self.retorno(code='abc')
        self.assertEqual(resposta.url, '/auth/onboarding/?next=%2Fhistorico%2F')
        self.assertEqual(profile.nome, 'Ana Souza')
        login.assert_called_once()

    def test_conta_existente_volta_para_o_next(self, _perfil, profiles, login):
        profile = SimpleNamespace(nome='Ana', onboarding_completo=True, save=MagicMock())
        profiles.get_or_create.return_value = (profile, False)
        with patch('authentication.google.usuario_do_perfil', return_value=(SimpleNamespace(last_login=None), False)):
            resposta = self.retorno(code='abc')
        self.assertEqual(resposta.url, '/historico/')
        profile.save.assert_not_called()

    @patch('authentication.views.messages')
    def test_erro_volta_ao_login_com_mensagem(self, messages, _perfil, profiles, login):
        with patch('authentication.google.usuario_do_perfil', side_effect=google.ErroGoogle('falhou')):
            resposta = self.retorno(code='abc')
        self.assertEqual(resposta.url, '/auth/entrar/')
        messages.error.assert_called_once()
        login.assert_not_called()

    def test_cancelar_no_google_volta_ao_login(self, _perfil, profiles, login):
        resposta = self.retorno(error='access_denied')
        self.assertEqual(resposta.url, '/auth/entrar/?next=%2Fhistorico%2F')
        login.assert_not_called()
