"""Aba "Entorno" dos resultados (entorno_service + EntornoView), sem banco."""
import json
from unittest.mock import Mock, patch

from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase

from analysis import views
from analysis.services.view_services import entorno_service as es

ALVO = 'POLYGON ((-48.3 -10.2, -48.29 -10.2, -48.29 -10.19, -48.3 -10.19, -48.3 -10.2))'


class EntornoServiceTests(SimpleTestCase):
    def test_raio_aceita_so_os_da_lista(self):
        self.assertEqual(es.parse_raio('2'), 2)
        self.assertEqual(es.parse_raio('0,5'), 0.5)
        for ruim in ('3', '50', 'abc', None, '-1'):
            with self.assertRaises(es.EntornoError):
                es.parse_raio(ruim)

    def test_bases_com_car_primeiro_e_sem_as_negadas(self):
        bases = es.bases_entorno()
        self.assertEqual(bases[0]['modelo'], 'SicarRecord')
        self.assertEqual(bases[0]['nome'], 'Imóveis do CAR (SICAR)')
        self.assertIn('Prodes', [b['modelo'] for b in bases])
        sem_prodes = es.bases_entorno(denied={'Prodes'})
        self.assertNotIn('Prodes', [b['modelo'] for b in sem_prodes])

    def test_nome_curto(self):
        self.assertEqual(es._nome_curto('Base de Dados de Hidrografia Declarada'), 'Hidrografia Declarada')
        self.assertEqual(es._nome_curto('Base de Dados Prodes'), 'PRODES')
        self.assertEqual(es._nome_curto('Base de Embargos do IBAMA'), 'Embargos do IBAMA')

    def test_raio_em_metros_no_utm(self):
        from django.contrib.gis.geos import GEOSGeometry
        from kernel.service.utm import area_m2
        alvo = GEOSGeometry(ALVO, srid=4674)
        area = es.area_do_raio(alvo, 1)
        self.assertEqual(area.srid, 4674)
        self.assertTrue(area.contains(alvo))
        # Quadrado de ~1,1 km alargado 1 km: ~ (1,1+2)² km² menos os cantos arredondados.
        ha = area_m2(area) / 10000
        self.assertGreater(ha, 800)
        self.assertLess(ha, 1000)

    def test_pedido_invalido(self):
        with self.assertRaises(es.EntornoError):
            es.entorno(ALVO, 'NaoExiste', 2)
        with self.assertRaises(es.EntornoError):
            es.entorno('', 'SicarRecord', 2)


@patch('analysis.views.filter_result', side_effect=lambda data, user=None: data)
@patch('analysis.views.denied_layers', return_value={'Embargoes'})
class EntornoViewTests(SimpleTestCase):
    def _get(self, params, session=None):
        request = RequestFactory().get('/analise/entorno/', params)
        request.user = Mock(is_authenticated=True, is_active=True, is_staff=False)
        request.session = session if session is not None else {
            'last_analysis': {'car_input': 'TO-1-ABC', 'resultado': {'alvo_wkt': ALVO}},
        }
        return views.EntornoView.as_view()(request)

    def test_usa_a_ultima_analise_e_tira_o_proprio_car(self, _denied, _filter):
        payload = {'features': [], 'total': 0}
        with patch.object(es, 'entorno', return_value=payload) as entorno:
            response = self._get({'base': 'Prodes', 'raio': '5'})
        self.assertEqual(response.status_code, 200)
        entorno.assert_called_once_with(ALVO, 'Prodes', 5.0, 'TO-1-ABC')
        self.assertNotIn('bases', json.loads(response.content))

    def test_padrao_e_car_em_2_km_com_opcoes(self, _denied, _filter):
        with patch.object(es, 'entorno', return_value={'features': []}) as entorno:
            response = self._get({'opcoes': '1'})
        entorno.assert_called_once_with(ALVO, 'SicarRecord', 2.0, 'TO-1-ABC')
        data = json.loads(response.content)
        self.assertEqual(data['raios'], list(es.RAIOS_KM))
        self.assertNotIn('Embargoes', [b['modelo'] for b in data['bases']])

    def test_parcela_sigef_nao_exclui_car(self, _denied, _filter):
        session = {'last_analysis': {'car_input': 'abc-123', 'source_model': 'Sigef',
                                     'resultado': {'alvo_wkt': ALVO}}}
        with patch.object(es, 'entorno', return_value={'features': []}) as entorno:
            self._get({'raio': '1'}, session)
        entorno.assert_called_once_with(ALVO, 'SicarRecord', 1.0, '')

    def test_base_negada_e_raio_invalido(self, _denied, _filter):
        with patch.object(es, 'entorno') as entorno:
            self.assertEqual(self._get({'base': 'Embargoes'}).status_code, 403)
            response = self._get({'raio': '7'})
        self.assertEqual(response.status_code, 400)
        self.assertIn('erro', json.loads(response.content))
        entorno.assert_not_called()

    def test_sem_area_responde_400(self, _denied, _filter):
        response = self._get({}, {'last_analysis': {'resultado': {}}})
        self.assertEqual(response.status_code, 400)

    def test_historico_invalido(self, _denied, _filter):
        from django.http import Http404
        with self.assertRaises(Http404):
            self._get({'historico': 'x1'})


class EntornoTemplateTests(SimpleTestCase):
    def test_componente(self):
        html = render_to_string('analysis/components/_entorno.html', {'historico_id': 1234})
        self.assertIn('data-url="/analise/entorno/"', html)
        self.assertIn('data-historico="1234"', html)
        self.assertIn('id="entorno_base"', html)
        self.assertIn('<option value="2" selected>2 km</option>', html)
        self.assertIn('Não conta como sobreposição', html)
        self.assertNotIn('data-historico', render_to_string('analysis/components/_entorno.html', {}))
