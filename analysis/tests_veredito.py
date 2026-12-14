"""Testes da API de veredito (sem banco: o banco local é o de produção)."""
import json
from unittest import mock

from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from analysis.services import veredito_service
from analysis.services.view_services.report_service import _apa_sem_unidade
from deforestation_fires.models import Embargoes, MptoAuthorizedDeforestation, Prodes
from environmental_layers.models import ZoningArea
from car_system.models import SicarRecord
from gov.models import Ruralsettlement

KML = """<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Placemark><Polygon><outerBoundaryIs><LinearRing>
<coordinates>-48.30,-10.20 -48.29,-10.20 -48.29,-10.19 -48.30,-10.19 -48.30,-10.20</coordinates>
</LinearRing></outerBoundaryIs></Polygon></Placemark></kml>"""

RESPOSTA = {'veredito': 'ok', 'veredito_texto': 'Nenhum problema encontrado', 'ocorrencias': []}


class CamadasDoVereditoTests(SimpleTestCase):
    def test_so_bases_que_podem_dar_alerta_ou_atencao(self):
        self.assertTrue(veredito_service.decide_veredito(Embargoes))
        self.assertTrue(veredito_service.decide_veredito(Prodes))
        self.assertTrue(veredito_service.decide_veredito(Ruralsettlement))
        self.assertFalse(veredito_service.decide_veredito(SicarRecord))
        self.assertFalse(veredito_service.decide_veredito(ZoningArea))
        self.assertFalse(veredito_service.decide_veredito(MptoAuthorizedDeforestation))

    def test_pior_nivel(self):
        self.assertEqual(veredito_service._pior(['ok', 'info']), 'ok')
        self.assertEqual(veredito_service._pior(['ok', 'atencao']), 'atencao')
        self.assertEqual(veredito_service._pior(['atencao', 'alerta', 'ok']), 'alerta')


class SemUnidadeTests(SimpleTestCase):
    def test_uc_sem_unidade_nao_e_sobreposicao(self):
        self.assertTrue(_apa_sem_unidade({'unit': 'sem unidade'}))
        self.assertTrue(_apa_sem_unidade({'item_info': 'Unidades de Conservação: sem unidade - sem unidade'}))
        self.assertTrue(_apa_sem_unidade({'unidade': 'Sem Unidade'}))
        self.assertFalse(_apa_sem_unidade({'unit': 'APA Serra da Mombuca'}))


@override_settings(VEREDITO_API_TOKEN='chave-teste', VEREDITO_API_USER='')
class VereditoApiTests(SimpleTestCase):
    def _post(self, corpo, token='chave-teste'):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {token}'} if token else {}
        return self.client.post(reverse('api_veredito'), data=corpo, content_type='application/json', **headers)

    def test_sem_chave_ou_chave_errada(self):
        self.assertEqual(self._post(json.dumps({'geometria': KML}), token=None).status_code, 401)
        self.assertEqual(self._post(json.dumps({'geometria': KML}), token='outra').status_code, 401)

    @override_settings(VEREDITO_API_TOKEN='')
    def test_api_desligada_sem_chave_configurada(self):
        self.assertEqual(self._post(json.dumps({'geometria': KML}), token='').status_code, 401)

    def test_so_post(self):
        resposta = self.client.get(reverse('api_veredito'), HTTP_AUTHORIZATION='Bearer chave-teste')
        self.assertEqual(resposta.status_code, 405)

    def test_json_invalido(self):
        self.assertEqual(self._post('nao é json').status_code, 400)
        self.assertEqual(self._post('[1, 2]').status_code, 400)

    def test_geometria_invalida(self):
        resposta = self._post(json.dumps({'geometria': 'POINT (1 2)'}))
        self.assertEqual(resposta.status_code, 422)
        self.assertIn('polígono', resposta.json()['erro'])

    @mock.patch('analysis.views_api.veredito_da_area', return_value=dict(RESPOSTA))
    def test_devolve_o_veredito(self, veredito):
        resposta = self._post(json.dumps({'geometria': KML, 'referencia': 'crm-geo-12'}))
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json()['veredito'], 'ok')
        self.assertEqual(resposta.json()['referencia'], 'crm-geo-12')
        geometria, usuario = veredito.call_args.args
        self.assertEqual(geometria.srid, 4674)
        self.assertIsNone(usuario)

    @mock.patch('analysis.views_api.veredito_da_area', side_effect=RuntimeError('banco fora'))
    def test_falha_na_analise(self, _veredito):
        resposta = self._post(json.dumps({'geometria': KML}))
        self.assertEqual(resposta.status_code, 500)
        self.assertNotIn('banco fora', resposta.content.decode())
