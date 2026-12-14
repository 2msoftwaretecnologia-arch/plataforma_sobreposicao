from types import SimpleNamespace
from unittest.mock import Mock, patch
from django.test import SimpleTestCase, RequestFactory
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from .access_service import denied_layers, filter_result, filter_batch_item, require_layer


class LayerAccessTests(SimpleTestCase):
    def policy(self, model, groups=()):
        policy = SimpleNamespace(modelo=model, grupos=Mock())
        policy.grupos.all.return_value = [SimpleNamespace(pk=g) for g in groups]
        return policy

    def user(self, groups=(), staff=False, active=True):
        user = SimpleNamespace(is_authenticated=True, is_active=active, is_staff=staff, is_superuser=False, groups=Mock())
        user.groups.values_list.return_value = groups
        return user

    @patch('control_panel.access_service.LayerAccessPolicy.objects')
    def test_groups_admin_anonymous_and_inactive(self, objects):
        objects.filter.return_value.prefetch_related.return_value = [self.policy('Ipuca', [1]), self.policy('Sigef')]
        self.assertEqual(denied_layers(self.user([1])), {'Sigef'})
        self.assertEqual(denied_layers(self.user()), {'Ipuca', 'Sigef'})
        self.assertEqual(denied_layers(AnonymousUser()), {'Ipuca', 'Sigef'})
        self.assertEqual(denied_layers(self.user([1], active=False)), {'Ipuca', 'Sigef'})
        self.assertEqual(denied_layers(self.user(staff=True)), set())

    @patch('control_panel.access_service.denied_layers', return_value={'Ipuca', 'PhytoecologyArea'})
    def test_saved_result_removes_data_and_rebuilds_totals(self, denied):
        data = {'resultado': {'resultados_por_base': [
            {'nome_base': 'Base de Dados IPUCA', 'areas_encontradas': [{'secret': 1}]},
            {'nome_base': 'Base de Dados Sigef', 'areas_encontradas': [{'area': 2}]}],
            'resumo_bases': {'Base de Dados IPUCA': 123, 'Base de Dados Sigef': 2},
            'poligonos_imoveis': [{'fonte': 'Base de Dados IPUCA'}], 'area_preservada_total': 50}}
        result = filter_result(data)['resultado']
        self.assertEqual(result['areas_encontradas'], [{'area': 2}])
        self.assertEqual(result['total_areas_com_sobreposicao'], 1)
        self.assertEqual(result['poligonos_imoveis'], [])
        self.assertEqual(result['resumo_bases'], {'Base de Dados Sigef': 2})
        self.assertEqual(result['area_preservada_total'], 0)
        self.assertEqual(len(data['resultado']['resultados_por_base']), 2)

    @patch('control_panel.access_service.denied_layers', return_value={'Sigef'})
    def test_source_revocation_and_direct_access(self, denied):
        with self.assertRaises(PermissionDenied):
            require_layer('Sigef')
        with self.assertRaises(PermissionDenied):
            filter_result({'source_model': 'Sigef', 'car_input': 'code'})

    @patch('control_panel.access_service.denied_layers', return_value={'Ipuca'})
    def test_batch_revocation_recalculates_counts(self, denied):
        item = SimpleNamespace(summary={'bases': [
            {'nome': 'Base de Dados IPUCA', 'count': 5, 'severity': 'critical'},
            {'nome': 'Base de Dados Sigef', 'count': 2, 'severity': 'warning'}]})
        filter_batch_item(item)
        self.assertEqual(item.overlap_count, 2)
        self.assertEqual(item.critical_count, 0)
        self.assertEqual(item.warning_count, 1)

    @patch('control_panel.access_service.denied_layers', return_value={'Secret'})
    def test_pipeline_never_queries_denied_layers(self, denied):
        from analysis.services.analyze_coordinates.search_all import SearchAll
        secret, public = type('Secret', (), {}), type('Public', (), {})
        search = SearchAll.__new__(SearchAll)
        search.user = None
        search.formatters = SimpleNamespace(formatters={secret: None, public: None})
        self.assertEqual(search._get_layers(), [public])

    def test_employee_has_no_panel_access(self):
        from .urls import _staff_only
        view = Mock()
        request = RequestFactory().post('/painel/usuarios/')
        request.user = self.user([1])
        self.assertEqual(_staff_only(view)(request).status_code, 302)
        view.assert_not_called()

    def test_templates_compile(self):
        from django.template.loader import get_template
        for name in ['usuarios', 'bases_dados']:
            get_template('control_panel/' + name + '.html')


    @patch('analysis.views.get_sicar_record')
    @patch('analysis.views.SearchForCar')
    def test_car_upload_passes_user_to_search(self, search, records):
        from analysis.views import UploadZipCarView
        user = self.user([1])
        search.return_value.execute.return_value = {'ok': True}
        records.return_value.exists.return_value = False
        view = UploadZipCarView()
        result, _, _ = view._get_car_data('CAR', user)
        search.return_value.execute.assert_called_once_with('CAR', user=user, progress=view.progress)
        self.assertEqual(result, {'ok': True})

    @patch('analysis.views.render_tile')
    @patch('control_panel.access_service.denied_layers', return_value={'Ipuca'})
    def test_restricted_tile_is_blocked_before_cache(self, denied, render):
        from analysis.views import BaseTileView
        request = RequestFactory().get('/tile/')
        request.user = self.user()
        with self.assertRaises(PermissionDenied):
            BaseTileView().get(request, 'Ipuca', 5, 0, 0)
        render.assert_not_called()


class StorageChartsTests(SimpleTestCase):
    def test_donut_percentages_and_full_ring(self):
        from .storage_charts import build_donut
        donut = build_donut([{'label': 'a', 'value': 3, 'color': 'x'}, {'label': 'b', 'value': 1, 'color': 'y'}])
        self.assertEqual([s['percent'] for s in donut['slices']], ['75,0%', '25,0%'])
        self.assertNotIn(',', donut['slices'][0]['path'])  # SVG exige ponto decimal
        full = build_donut([{'label': 'a', 'value': 5, 'color': 'x'}, {'label': 'b', 'value': 0, 'color': 'y'}])
        self.assertEqual(full['slices'][0]['path'].count('M'), 2)
        self.assertEqual(full['slices'][1]['path'], '')
        self.assertIsNone(build_donut([{'label': 'a', 'value': 0, 'color': 'x'}]))

    def test_time_chart_and_forecast(self):
        from datetime import date, datetime, timezone as tz
        from .storage_charts import build_time_chart, forecast_full
        self.assertIsNone(build_time_chart([(date(2026, 11, 1), 50)]))
        chart = build_time_chart([(date(2026, 11, 1), 50), (date(2026, 11, 3), 60)])
        self.assertEqual(chart['last']['value'], '60,0%')
        self.assertNotIn(',', chart['last']['cx'] + chart['line'])
        gb = 1024 ** 3
        t0 = datetime(2026, 11, 1, tzinfo=tz.utc)
        samples = [(t0.replace(day=d), (100 + d) * gb) for d in (1, 2, 3)]
        self.assertEqual(forecast_full(samples, 50 * gb, t0)['headline'], '50 dias')
        self.assertEqual(forecast_full(samples[::-1][:1], 50 * gb, t0)['state'], 'sem_dados')
        flat = [(t0.replace(day=d), 100 * gb) for d in (1, 2, 3)]
        self.assertEqual(forecast_full(flat, 50 * gb, t0)['state'], 'estavel')


class UserStatsTests(SimpleTestCase):
    def test_last_seen_and_activity(self):
        from datetime import datetime, timedelta, timezone as tz
        from .user_stats import activity_level, last_seen
        now = datetime(2026, 11, 30, 12, tzinfo=tz.utc)
        self.assertEqual(last_seen(None, now), 'Nunca entrou')
        self.assertEqual(last_seen(now - timedelta(days=1), now), 'Há 1 dia')
        self.assertEqual(last_seen(now - timedelta(days=65), now), 'Há 2 meses')
        self.assertEqual(activity_level(now - timedelta(days=3), now), 'semana')
        self.assertEqual(activity_level(now - timedelta(days=20), now), 'mes')
        self.assertEqual(activity_level(now - timedelta(days=40), now), 'inativo')

    def test_cumulative_series_and_segments(self):
        from collections import Counter
        from datetime import date
        from .user_stats import _cumulative_series, _segments
        series = _cumulative_series([date(2026, 11, 1), date(2026, 11, 3), date(2026, 11, 3)], date(2026, 11, 4))
        self.assertEqual([v for _, v in series], [1, 1, 3, 3])
        self.assertEqual(len(_cumulative_series([date(2026, 11, 4)], date(2026, 11, 4))), 2)
        segs = _segments(Counter({'a': 5, 'b': 4, 'c': 3, 'd': 2, 'e': 1, 'f': 1, 'g': 1, '': 2}), {'a': 'A'})
        self.assertEqual(segs[0]['label'], 'A')
        self.assertEqual([s['label'] for s in segs[-2:]], ['Outros', 'Não informado'])
        self.assertEqual(segs[-2]['value'], 2)


class SearchStatsTests(SimpleTestCase):
    def test_formatting(self):
        from .search_stats import fmt_ha, fmt_seconds, short_base
        self.assertEqual(short_base('Base de Dados de APAs'), 'APAs')
        self.assertEqual(short_base('Base de Dados Sigef'), 'Sigef')
        self.assertEqual(short_base('Base de Embargos do IBAMA'), 'Embargos do IBAMA')
        self.assertEqual(fmt_ha(1234.5), '1.234 ha')
        self.assertEqual(fmt_ha(87.25), '87,2 ha')
        self.assertEqual(fmt_seconds(5.3), '5,3 s')

    def test_period_and_heatmap(self):
        from datetime import datetime, timezone as tz
        from .search_stats import _heatmap, period_from
        now = datetime(2026, 11, 30, 12, tzinfo=tz.utc)
        self.assertEqual(period_from({'periodo': 'xyz'}, now)[:2], ('30', 30))
        self.assertEqual(period_from({'periodo': 'tudo'}, now), ('tudo', None, None))
        # 26/11/2026 é quinta; 15h UTC = 12h em Brasília
        from django.utils import timezone as dj_tz
        with dj_tz.override('America/Sao_Paulo'):
            heat = _heatmap([datetime(2026, 11, 26, 15, tzinfo=tz.utc)] * 3 + [datetime(2026, 11, 28, 15, tzinfo=tz.utc)])
        quinta = heat['rows'][3]
        self.assertEqual(quinta['cells'][12]['n'], 3)
        self.assertEqual(quinta['cells'][12]['level'], 5)
        self.assertEqual(heat['rows'][5]['cells'][12]['level'], 2)
        self.assertEqual(heat['resumo'][0]['value'], 'Qui')
        self.assertEqual(heat['resumo'][2]['value'], '25%')


class BaseStatsTests(SimpleTestCase):
    def test_freshness_por_idade(self):
        from datetime import datetime, timedelta, timezone as tz
        from .base_stats import freshness
        now = datetime(2026, 11, 30, 12, tzinfo=tz.utc)
        self.assertEqual(freshness(None, now)[0], 'desconhecida')
        self.assertEqual(freshness(now - timedelta(days=2), now)[0], 'recente')
        self.assertEqual(freshness(now - timedelta(days=20), now)[0], 'ok')
        self.assertEqual(freshness(now - timedelta(days=90), now)[0], 'antiga')
        self.assertEqual(freshness(now - timedelta(days=400), now)[0], 'velha')

    def test_dashboard_agrupa_outras_e_conta_situacao(self):
        from .base_stats import dashboard
        bases = [
            {'nome_curto': f'B{i}', 'tamanho_bytes': (10 - i) * 1000, 'total_registros': 10 - i,
             'status_code': 'ok' if i < 7 else ('pendente' if i == 7 else 'vazio'),
             'restrita': i == 0, 'fonte_api': 'x' if i < 3 else None,
             'frescor': 'recente' if i < 2 else 'desconhecida', 'conflito_n': i}
            for i in range(9)
        ]
        stats = dashboard(bases, 50)
        self.assertEqual((stats['com_dados'], stats['pendentes'], stats['vazias']), (7, 1, 1))
        self.assertEqual((stats['restritas'], stats['abertas']), (1, 8))
        self.assertEqual((stats['api'], stats['arquivo']), (3, 6))
        self.assertEqual(stats['recentes'], 2)
        labels = [s['label'] for s in stats['espaco_donut']['slices']]
        self.assertEqual(labels[:6], ['B0', 'B1', 'B2', 'B3', 'B4', 'B5'])
        self.assertEqual(labels[-1], 'Outras 3 bases')
        self.assertEqual([b['nome_curto'] for b in stats['conflito_rank']][:2], ['B8', 'B7'])
        self.assertNotIn('B0', [b['nome_curto'] for b in stats['conflito_rank']])


from django.test import override_settings

from . import usage

LOCMEM = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'uso-testes'}}


@override_settings(CACHES=LOCMEM)
class UsageRecordTests(SimpleTestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.user = SimpleNamespace(pk=7, is_authenticated=True)

    @patch('control_panel.models.UsageEvent.objects')
    def test_repeticao_em_10_minutos_conta_uma_vez(self, objects):
        self.assertTrue(usage.registrar(self.user, 'satelite', 'Sentinel-2'))
        self.assertFalse(usage.registrar(self.user, 'satelite', 'Sentinel-2'))
        self.assertTrue(usage.registrar(self.user, 'satelite', 'CBERS-4A'))
        self.assertEqual(objects.create.call_count, 2)

    @patch('control_panel.models.UsageEvent.objects')
    def test_ignora_anonimo_e_acao_desconhecida(self, objects):
        self.assertFalse(usage.registrar(AnonymousUser(), 'satelite', 'Google'))
        self.assertFalse(usage.registrar(self.user, 'qualquer', ''))
        objects.create.assert_not_called()

    @patch('control_panel.models.UsageEvent.objects')
    def test_falha_no_banco_nao_propaga(self, objects):
        objects.create.side_effect = RuntimeError('sem tabela')
        self.assertFalse(usage.registrar(self.user, 'relatorio'))

    @patch('control_panel.models.UsageEvent.objects')
    def test_detalhe_limpo_e_cortado(self, objects):
        usage.registrar(self.user, 'tematica', '  DETER \n ' + 'x' * 200)
        detalhe = objects.create.call_args.kwargs['detalhe']
        self.assertTrue(detalhe.startswith('DETER x'))
        self.assertEqual(len(detalhe), 80)

    def test_satelite_de(self):
        self.assertEqual(usage.satelite_de('Esri Wayback'), 'Esri')
        self.assertEqual(usage.satelite_de('Copernicus'), 'Sentinel-2')
        self.assertEqual(usage.satelite_de('Landsat 9 especial'), 'Landsat')
        self.assertEqual(usage.satelite_de('Satélite (Planet)'), 'Planet')
        self.assertEqual(usage.satelite_de(''), 'Outro')


@override_settings(CACHES=LOCMEM)
class UsageViewTests(SimpleTestCase):
    def post(self, body):
        request = RequestFactory().post('/uso/', data=body, content_type='application/json')
        request.user = SimpleNamespace(pk=3, is_authenticated=True)
        request._dont_enforce_csrf_checks = True
        return usage.registrar_uso_view(request)

    @patch('control_panel.usage.registrar')
    def test_aceita_acao_do_navegador(self, registrar):
        self.assertEqual(self.post('{"acao": "satelite", "detalhe": "Google"}').status_code, 204)
        registrar.assert_called_once()

    @patch('control_panel.usage.registrar')
    def test_recusa_acao_do_servidor_e_json_invalido(self, registrar):
        self.assertEqual(self.post('{"acao": "relatorio"}').status_code, 400)
        self.assertEqual(self.post('nao e json').status_code, 400)
        self.assertEqual(self.post('[1, 2]').status_code, 400)
        registrar.assert_not_called()


class UsageMiddlewareTests(SimpleTestCase):
    def run_mw(self, url_name, method='GET', status=200, query=''):
        request = getattr(RequestFactory(), method.lower())('/x/' + query)
        request.user = SimpleNamespace(pk=1, is_authenticated=True)
        request.resolver_match = SimpleNamespace(url_name=url_name)
        mw = usage.UsageTrackingMiddleware(lambda r: SimpleNamespace(status_code=status))
        with patch('control_panel.usage.registrar') as registrar:
            mw(request)
        return registrar

    def test_registra_rota_conhecida(self):
        self.run_mw('report_print').assert_called_once_with(unittest_any_user(), 'relatorio', '')

    def test_detalhe_do_download_da_base(self):
        registrar = self.run_mw('download_base', query='?fmt=kml')
        self.assertEqual(registrar.call_args.args[1:], ('download', 'Base em KML'))

    def test_ignora_erro_metodo_e_rota_fora_da_lista(self):
        self.run_mw('report_print', status=404).assert_not_called()
        self.run_mw('localizacoes_kmz', method='GET').assert_not_called()
        self.run_mw('imagery_google_tile').assert_not_called()


def unittest_any_user():
    from unittest.mock import ANY
    return ANY
