"""Botão flutuante de suporte ligado ao portal do cliente da 2M (CRM).

Sem banco: o banco local é o de produção (túnel SSH). Por isso tudo aqui é SimpleTestCase, com o ORM e o CRM
simulados. Rodar só pelo rótulo: manage.py test authentication.test_suporte
"""
import contextlib
import importlib
import io
import json
import re
import urllib.error
from datetime import datetime, timezone as dt_timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.template import Context, Template
from django.test import RequestFactory, SimpleTestCase, override_settings

from . import crm_2m, suporte
from .models import ConversaSuporte
from .views import suporte_arquivo_view, suporte_view

CRM = {'CRM2M_URL': 'https://crm.2m.test', 'CRM2M_TOKEN': 'sc_chave', 'CRM2M_TIMEOUT': 3}


def usuario(pk=1, nome='Carlos Pereira', whatsapp='(63) 98111-2233'):
    return SimpleNamespace(pk=pk, is_authenticated=True, is_active=True, is_staff=False, email='carlos@exemplo.com',
                           profile=SimpleNamespace(nome=nome, whatsapp=whatsapp),
                           get_full_name=lambda: '', get_username=lambda: 'carlos')


sem_transacao = patch('authentication.suporte.transaction.atomic', lambda: contextlib.nullcontext())


# ------------------------------------------------------------------ cliente HTTP do CRM

class RespostaFalsa(io.BytesIO):
    def __init__(self, corpo, status=200, headers=None):
        super().__init__(corpo if isinstance(corpo, bytes) else json.dumps(corpo).encode())
        self.status = status
        self.headers = headers or {}


@override_settings(**CRM)
class CrmClienteTests(SimpleTestCase):
    @patch('authentication.crm_2m.urllib.request.urlopen')
    def test_abre_solicitacao_com_a_chave_e_json(self, urlopen):
        urlopen.return_value = RespostaFalsa({'solicitacao': {'id': 7, 'protocolo': '#0007'}}, 201)
        self.assertEqual(crm_2m.abrir_solicitacao({'tipo': 'falha'}), {'id': 7, 'protocolo': '#0007'})
        pedido = urlopen.call_args.args[0]
        self.assertEqual(pedido.full_url, 'https://crm.2m.test/portal/api/v1/solicitacoes/')
        self.assertEqual(pedido.get_method(), 'POST')
        self.assertEqual(pedido.get_header('Authorization'), 'Bearer sc_chave')
        self.assertEqual(json.loads(pedido.data), {'tipo': 'falha'})
        self.assertEqual(urlopen.call_args.kwargs['timeout'], 3)

    @patch('authentication.crm_2m.urllib.request.urlopen')
    def test_novidades_manda_os_cursores(self, urlopen):
        urlopen.return_value = RespostaFalsa({'mensagens': []})
        crm_2m.novidades(10, 4)
        self.assertEqual(urlopen.call_args.args[0].full_url,
                         'https://crm.2m.test/portal/api/v1/novidades/?mensagens_depois=10&eventos_depois=4')

    @patch('authentication.crm_2m.urllib.request.urlopen')
    def test_erros_viram_erro_crm_com_o_motivo(self, urlopen):
        urlopen.side_effect = urllib.error.HTTPError('u', 400, 'x', {}, io.BytesIO(b'{"erro": "Tipo inv\\u00e1lido"}'))
        with self.assertRaises(crm_2m.ErroCRM) as ctx:
            crm_2m.abrir_solicitacao({})
        self.assertEqual((str(ctx.exception), ctx.exception.status), ('Tipo inválido', 400))
        urlopen.side_effect = urllib.error.URLError('recusada')
        with self.assertRaisesMessage(crm_2m.ErroCRM, 'Sem conexão'):
            crm_2m.novidades(0, 0)

    @override_settings(CRM2M_URL='', CRM2M_TOKEN='')
    @patch('authentication.crm_2m.urllib.request.urlopen')
    def test_sem_configuracao_nao_chama_nada(self, urlopen):
        self.assertFalse(crm_2m.configurado())
        with self.assertRaisesMessage(crm_2m.ErroCRM, 'não configurado'):
            crm_2m.novidades(0, 0)
        urlopen.assert_not_called()


# ------------------------------------------------------------------ regras do chamado

class ValidarTests(SimpleTestCase):
    def test_limpa_e_aceita_mensagem_valida(self):
        self.assertEqual(suporte.validar('reclamacao', '  O mapa não carrega  ', '/explorar/?x=1'),
                         ('reclamacao', 'O mapa não carrega', '/explorar/?x=1'))

    def test_recusa_tipo_desconhecido_mensagem_vazia_ou_longa(self):
        with self.assertRaisesMessage(ValueError, 'tipo'):
            suporte.validar('elogio', 'Muito bom')
        with self.assertRaisesMessage(ValueError, 'Escreva'):
            suporte.validar('sugestao', '   oi ')
        with self.assertRaisesMessage(ValueError, 'caracteres'):
            suporte.validar('sugestao', 'a' * (ConversaSuporte.MENSAGEM_MAX + 1))

    def test_pagina_so_guarda_caminho_da_propria_plataforma(self):
        self.assertEqual(suporte.validar_pagina('https://outro.site/'), '')
        self.assertEqual(suporte.validar_pagina('//outro.site/'), '')
        self.assertEqual(len(suporte.validar_pagina('/' + 'a' * 400)), 255)

    def test_tipos_viram_falha_ou_atualizacao_e_o_tipo_vai_no_resumo(self):
        self.assertEqual(ConversaSuporte.TIPO_NO_PORTAL, {'sugestao': 'atualizacao', 'reclamacao': 'falha',
                                                          'problema': 'falha', 'duvida': 'falha'})
        self.assertEqual(suporte.titulo_do_chamado('duvida', 'Como exporto o KML?\nObrigado'),
                         '[Dúvida] Como exporto o KML?')
        longo = suporte.titulo_do_chamado('sugestao', 'x' * 300)
        self.assertTrue(longo.startswith('[Sugestão] ') and longo.endswith('...') and len(longo) <= 150)

    def test_nome_do_usuario_cai_para_o_login_sem_perfil(self):
        self.assertEqual(suporte.nome_do_usuario(usuario()), 'Carlos Pereira')
        sem_perfil = SimpleNamespace(get_full_name=lambda: '', get_username=lambda: 'carlos')
        self.assertEqual(suporte.nome_do_usuario(sem_perfil), 'carlos')


def conversa_falsa(crm_id=None, tipo='problema', primeira='O mapa não carrega no resultado', pendentes=()):
    conversa = Mock(spec=['pk', 'user', 'tipo', 'pagina', 'navegador', 'crm_id', 'protocolo', 'fase', 'rotulo',
                          'tentativas', 'erro', 'mensagens', 'save', 'get_tipo_display'])
    conversa.pk, conversa.user, conversa.tipo, conversa.crm_id = 5, usuario(), tipo, crm_id
    conversa.pagina, conversa.navegador = '/resultado/9/', 'Firefox'
    conversa.protocolo = conversa.fase = conversa.rotulo = conversa.erro = ''
    conversa.tentativas = 0
    conversa.get_tipo_display.return_value = dict(ConversaSuporte.TIPO_CHOICES)[tipo]

    def filtrar(**kw):
        resultado = MagicMock()
        if kw.get('primeira'):
            resultado.first.return_value = SimpleNamespace(texto=primeira)
        else:
            resultado.__iter__.return_value = iter(list(pendentes))
            resultado.first.return_value = pendentes[0] if pendentes else None
        return resultado
    conversa.mensagens.filter.side_effect = filtrar
    return conversa


@override_settings(**CRM)
class EnviarTests(SimpleTestCase):
    @patch('authentication.suporte.crm_2m.abrir_solicitacao')
    def test_abre_a_solicitacao_no_portal_e_guarda_o_protocolo(self, abrir):
        abrir.return_value = {'id': 31, 'protocolo': '#0031', 'fase': 'recebida', 'rotulo': 'Recebida'}
        conversa = conversa_falsa()
        self.assertTrue(suporte.enviar_conversa(conversa))
        dados = abrir.call_args.args[0]
        self.assertEqual(dados['tipo'], 'falha')
        self.assertEqual(dados['titulo'], '[Problema técnico] O mapa não carrega no resultado')
        self.assertEqual(dados['descricao'], 'O mapa não carrega no resultado')
        self.assertEqual(dados['usuario'], {'id': '1', 'nome': 'Carlos Pereira', 'email': 'carlos@exemplo.com',
                                            'whatsapp': '(63) 98111-2233'})
        self.assertEqual(dados['contexto'], {'pagina': '/resultado/9/', 'navegador': 'Firefox',
                                             'tipo_original': 'Problema técnico'})
        self.assertEqual((conversa.crm_id, conversa.protocolo, conversa.rotulo), (31, '#0031', 'Recebida'))

    @patch('authentication.suporte.MensagemSuporte.objects')
    @patch('authentication.suporte.crm_2m.responder')
    def test_manda_as_respostas_pendentes_do_usuario(self, responder, objects):
        responder.return_value = {'mensagem': {'id': 90}, 'solicitacao': {'fase': 'andamento',
                                                                          'rotulo': 'Em andamento'}}
        objects.filter.return_value.exists.return_value = False
        pendente = SimpleNamespace(pk=3, texto='Segue o print')
        conversa = conversa_falsa(crm_id=31, pendentes=[pendente])
        self.assertTrue(suporte.enviar_conversa(conversa))
        responder.assert_called_once_with(31, 1, 'Segue o print')
        objects.filter.return_value.update.assert_called_once_with(crm_id=90)
        self.assertEqual(conversa.fase, 'andamento')

    @patch('authentication.suporte.crm_2m.abrir_solicitacao', side_effect=crm_2m.ErroCRM('fora do ar'))
    def test_portal_fora_do_ar_fica_na_fila_com_o_erro(self, abrir):
        conversa = conversa_falsa()
        self.assertFalse(suporte.enviar_conversa(conversa))
        self.assertEqual((conversa.crm_id, conversa.tentativas, conversa.erro), (None, 1, 'fora do ar'))

    @override_settings(CRM2M_URL='', CRM2M_TOKEN='')
    @patch('authentication.suporte.crm_2m.abrir_solicitacao')
    def test_sem_portal_configurado_guarda_e_nao_envia(self, abrir):
        self.assertFalse(suporte.enviar_conversa(conversa_falsa()))
        abrir.assert_not_called()


@sem_transacao
class NovidadesTests(SimpleTestCase):
    def conversa(self):
        c = conversa_falsa(crm_id=31)
        c.atualizada_em = None
        return c

    @patch('authentication.suporte.MensagemSuporte.objects')
    @patch('authentication.suporte.ConversaSuporte.objects')
    def test_resposta_da_equipe_entra_nao_lida_e_situacao_muda(self, conversas, mensagens):
        c = self.conversa()
        conversas.filter.return_value = [c]
        mensagens.filter.return_value.exists.return_value = False
        novas = suporte.aplicar_novidades({
            'mensagens': [{'id': 50, 'solicitacao': 31, 'do_cliente': False, 'autor': 'Ana',
                           'texto': 'Pode mandar um print?', 'arquivo': 'passo.pdf',
                           'criado_em': '2026-12-03T14:00:00+00:00'}],
            'solicitacoes': [{'id': 31, 'protocolo': '#0031', 'fase': 'aguardando', 'rotulo': 'Aguardando você'}],
        })
        self.assertEqual(novas, 1)
        kw = mensagens.create.call_args.kwargs
        self.assertEqual((kw['crm_id'], kw['da_equipe'], kw['autor'], kw['arquivo_nome'], kw['lida']),
                         (50, True, 'Ana', 'passo.pdf', False))
        self.assertEqual(kw['criada_em'], datetime(2026, 12, 3, 14, 0, tzinfo=dt_timezone.utc))
        self.assertEqual((c.fase, c.rotulo), ('aguardando', 'Aguardando você'))
        c.save.assert_called_once()

    @patch('authentication.suporte.MensagemSuporte.objects')
    @patch('authentication.suporte.ConversaSuporte.objects')
    def test_mensagem_ja_conhecida_ou_de_outro_sistema_nao_duplica(self, conversas, mensagens):
        conversas.filter.return_value = [self.conversa()]
        mensagens.filter.return_value.exists.return_value = True
        dados = {'mensagens': [{'id': 50, 'solicitacao': 31, 'do_cliente': False, 'texto': 'oi'},
                               {'id': 51, 'solicitacao': 999, 'do_cliente': False, 'texto': 'de outro'}]}
        self.assertEqual(suporte.aplicar_novidades(dados), 0)
        mensagens.create.assert_not_called()

    @patch('authentication.suporte.MensagemSuporte.objects')
    @patch('authentication.suporte.ConversaSuporte.objects')
    def test_mensagem_do_usuario_cuja_resposta_se_perdeu_casa_com_a_pendente(self, conversas, mensagens):
        pendente = SimpleNamespace(pk=8)
        c = conversa_falsa(crm_id=31, pendentes=[pendente])
        c.atualizada_em = None
        conversas.filter.return_value = [c]
        mensagens.filter.return_value.exists.return_value = False
        suporte.aplicar_novidades({'mensagens': [{'id': 52, 'solicitacao': 31, 'do_cliente': True,
                                                  'texto': 'Segue o print'}]})
        mensagens.create.assert_not_called()
        mensagens.filter.assert_any_call(pk=8)


@override_settings(**CRM)
class SincronizarTests(SimpleTestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.delete(suporte.TRAVA)

    @patch('authentication.suporte.enviar_pendentes')
    @patch('authentication.suporte.aplicar_novidades', return_value=2)
    @patch('authentication.suporte.crm_2m.novidades')
    @patch('authentication.suporte.SincroniaSuporte.atual')
    def test_reenvia_busca_novidades_e_avanca_os_cursores(self, atual, novidades, aplicar, pendentes):
        estado = Mock(mensagens_depois=10, eventos_depois=4, erro='antigo')
        atual.return_value = estado
        novidades.side_effect = [
            {'mensagens': [], 'cursores': {'mensagens': 210, 'eventos': 9}, 'mais': True},
            {'mensagens': [], 'cursores': {'mensagens': 230, 'eventos': 12}, 'mais': False},
        ]
        self.assertEqual(suporte.sincronizar(), 4)
        pendentes.assert_called_once()
        self.assertEqual([c.args for c in novidades.call_args_list], [(10, 4), (210, 9)])
        self.assertEqual((estado.mensagens_depois, estado.eventos_depois, estado.erro), (230, 12, ''))
        estado.save.assert_called_once()

    @patch('authentication.suporte.enviar_pendentes')
    @patch('authentication.suporte.crm_2m.novidades', side_effect=crm_2m.ErroCRM('Chave inválida.', 401))
    @patch('authentication.suporte.SincroniaSuporte.atual')
    def test_erro_fica_registrado_e_cursores_nao_andam(self, atual, novidades, pendentes):
        estado = Mock(mensagens_depois=10, eventos_depois=4, erro='')
        atual.return_value = estado
        self.assertEqual(suporte.sincronizar(), 0)
        self.assertEqual((estado.mensagens_depois, estado.erro), (10, 'Chave inválida.'))

    @patch('authentication.suporte.SincroniaSuporte.atual')
    def test_uma_sincronizacao_por_vez(self, atual):
        from django.core.cache import cache
        cache.add(suporte.TRAVA, 1)
        self.assertEqual(suporte.sincronizar(), 0)
        atual.assert_not_called()

    @override_settings(CRM2M_URL='', CRM2M_TOKEN='')
    @patch('authentication.suporte.SincroniaSuporte.atual')
    def test_sem_portal_configurado_nao_faz_nada(self, atual):
        self.assertEqual(suporte.sincronizar(), 0)
        atual.assert_not_called()


class AgendamentoTests(SimpleTestCase):
    def test_migracao_agenda_a_sincronia_de_30_em_30_segundos(self):
        migracao = importlib.import_module('authentication.migrations.0009_agendar_sincronia_suporte')
        modelos = {'IntervalSchedule': MagicMock(), 'PeriodicTask': MagicMock()}
        modelos['IntervalSchedule'].objects.get_or_create.return_value = ('30s', True)
        apps = Mock(get_model=lambda app, nome: modelos[nome])
        migracao.agendar(apps, None)
        modelos['IntervalSchedule'].objects.get_or_create.assert_called_once_with(every=30, period='seconds')
        kw = modelos['PeriodicTask'].objects.update_or_create.call_args.kwargs
        self.assertEqual(kw['defaults']['task'], 'authentication.tasks.sincronizar_suporte')
        self.assertEqual(kw['defaults']['interval'], '30s')


# ------------------------------------------------------------------ telas

class SuporteViewTests(SimpleTestCase):
    def post(self, data, user=None):
        request = RequestFactory().post('/auth/suporte/', data, HTTP_USER_AGENT='Teste/1.0')
        request.user = user or usuario()
        request._dont_enforce_csrf_checks = True
        return suporte_view(request)

    @patch('authentication.views.suporte.excedeu_limite', return_value=False)
    @patch('authentication.views.suporte.conversa_json', return_value={'id': 5})
    @patch('authentication.views.suporte.abrir')
    def test_abre_o_chamado_e_devolve_a_conversa(self, abrir, conversa_json, limite):
        resposta = self.post({'tipo': 'sugestao', 'mensagem': 'Exportar em KMZ', 'pagina': '/explorar/'})
        self.assertEqual(resposta.status_code, 201)
        self.assertEqual(json.loads(resposta.content), {'conversa': {'id': 5}})
        self.assertEqual(abrir.call_args.args[1:], ('sugestao', 'Exportar em KMZ', '/explorar/', 'Teste/1.0'))

    @patch('authentication.views.suporte.excedeu_limite', return_value=False)
    @patch('authentication.views.suporte.abrir', side_effect=ValueError('Escreva a sua mensagem.'))
    def test_mensagem_invalida_da_400_com_o_motivo(self, abrir, limite):
        resposta = self.post({'tipo': 'sugestao', 'mensagem': ''})
        self.assertEqual((resposta.status_code, json.loads(resposta.content)['erro']),
                         (400, 'Escreva a sua mensagem.'))

    @patch('authentication.views.suporte.excedeu_limite', return_value=True)
    @patch('authentication.views.suporte.abrir')
    def test_limite_por_hora_da_429_sem_gravar(self, abrir, limite):
        self.assertEqual(self.post({'tipo': 'sugestao', 'mensagem': 'De novo'}).status_code, 429)
        abrir.assert_not_called()

    def test_so_post_e_so_logado(self):
        request = RequestFactory().get('/auth/suporte/')
        request.user = usuario()
        self.assertEqual(suporte_view(request).status_code, 405)
        request = RequestFactory().post('/auth/suporte/', {'tipo': 'sugestao', 'mensagem': 'Oi oi oi'})
        request.user = AnonymousUser()
        self.assertEqual(suporte_view(request).status_code, 302)

    @patch('authentication.views.crm_2m.baixar_arquivo', side_effect=crm_2m.ErroCRM('fora do ar'))
    @patch('authentication.views.get_object_or_404', return_value=SimpleNamespace(crm_id=50))
    def test_arquivo_da_equipe_com_portal_fora_do_ar_da_502(self, get, baixar):
        request = RequestFactory().get('/auth/suporte/arquivos/3/')
        request.user = usuario()
        self.assertEqual(suporte_arquivo_view(request, 3).status_code, 502)

    @patch('authentication.views.crm_2m.baixar_arquivo',
           return_value=(b'%PDF', 'application/pdf', 'attachment; filename="passo.pdf"'))
    @patch('authentication.views.get_object_or_404', return_value=SimpleNamespace(crm_id=50))
    def test_arquivo_da_equipe_vem_do_portal(self, get, baixar):
        request = RequestFactory().get('/auth/suporte/arquivos/3/')
        request.user = usuario()
        resposta = suporte_arquivo_view(request, 3)
        self.assertEqual((resposta.status_code, resposta.content, resposta['Content-Disposition']),
                         (200, b'%PDF', 'attachment; filename="passo.pdf"'))
        baixar.assert_called_once_with(50)


class TagDoSuporteTests(SimpleTestCase):
    def renderizar(self, user):
        request = RequestFactory().get('/')
        request.user = user
        return Template('{% load suporte %}{% suporte %}').render(Context({'request': request}))

    @patch('authentication.templatetags.suporte.servico.nao_lidas', return_value=2)
    def test_logado_recebe_botao_enderecos_e_respostas_nao_lidas(self, nao_lidas):
        html = self.renderizar(usuario())
        cfg = json.loads(re.search(r'<script id="sp-config" type="application/json">(.*?)</script>', html).group(1))
        self.assertEqual((cfg['abrir'], cfg['conversas'], cfg['conversa'], cfg['naoLidas'], cfg['inicial']),
                         ('/auth/suporte/', '/auth/suporte/conversas/', '/auth/suporte/conversas/0/',
                          '/auth/suporte/nao-lidas/', 2))
        self.assertTrue(cfg['csrf'])
        # Sem separador de milhar do pt-BR: maxlength="4.000" vira 4 caracteres.
        self.assertIn(f'maxlength="{ConversaSuporte.MENSAGEM_MAX}"', html)
        for valor, _ in ConversaSuporte.TIPO_CHOICES:
            self.assertIn(f'value="{valor}"', html)
        self.assertIn('analysis/js/suporte.js', html)

    def test_anonimo_nao_ve_o_botao(self):
        self.assertNotIn('sp-fab', self.renderizar(AnonymousUser()))

    @patch('authentication.templatetags.suporte.servico.nao_lidas', return_value=0)
    def test_textos_falam_da_2m_e_nunca_da_agropassos(self, nao_lidas):
        html = self.renderizar(usuario())
        self.assertIn('2M Software', html)
        self.assertNotIn('agropassos', html.lower())
        js = (Path(settings.BASE_DIR) / 'analysis' / 'static' / 'analysis' / 'js' / 'suporte.js').read_text(
            encoding='utf-8')
        self.assertNotIn('agropassos', js.lower())

    def test_cada_tela_com_tour_tem_o_botao_de_suporte(self):
        raiz = Path(settings.BASE_DIR) / 'analysis' / 'templates' / 'analysis'
        for nome in ('explorar', 'results', 'historico', 'localizacoes', 'bases_3d', 'interface_simples'):
            self.assertIn('{% suporte %}', (raiz / f'{nome}.html').read_text(encoding='utf-8'), nome)
