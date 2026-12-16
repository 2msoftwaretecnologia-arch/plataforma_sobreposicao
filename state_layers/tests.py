"""Testes sem banco (SimpleTestCase): o banco local é o de produção."""
from unittest import mock

import geopandas as gpd
import pandas as pd
from django.contrib.gis.geos import GEOSGeometry
from django.test import SimpleTestCase
from shapely.geometry import GeometryCollection, LineString, Point, Polygon

from analysis.services.analyze_coordinates.overlap import live_layers
from analysis.services.analyze_coordinates.overlap.formatter_register import FormatterRegister
from analysis.services.view_services.report_service import ALERTA, ATENCAO, INFO, base_guide, build_checklist
from analysis.templatetags.report_extras import base_icon, base_severity
from control_panel.bases_config import BASES_CONFIG
from control_panel.layer_registry import LAYER_REGISTRY
from deforestation_fires.models import DeforestationMapbiomas, Prodes
from gov.models import Sigef
from state_layers import national_sources as N
from state_layers import sources as S
from state_layers.models import (
    Cave,
    IcmbioEmbargo,
    MiningProcess,
    NationalConservationUnit,
    PublicForest,
    StateConservationUnit,
    StateDeforestationAlert,
    StateEmbargo,
    StateSuppressionAuthorization,
)
from state_layers.services import formatters as F
from state_layers.tasks.importers import IcmbioEmbargoImporter, MiningProcessImporter

SQUARE = GEOSGeometry("POLYGON((-46 -7, -45.99 -7, -45.99 -6.99, -46 -6.99, -46 -7))", srid=4674)
INTERSEC = {"intersection_area_ha": 3.0, "intersection_geom": SQUARE}
NOMES = {
    "StateEmbargo": "Base de Embargos Estaduais",
    "StateSuppressionAuthorization": "Base de Autorizações de Supressão Estaduais",
    "StateConservationUnit": "Base de Unidades de Conservação Estaduais",
    "StateDeforestationAlert": "Base de Alertas de Desmatamento Estaduais",
}
# O template da análise reconhece SICAR e APAs por estas chaves.
CHAVES_RESERVADAS = {"status", "unidade", "dominios", "classe", "fundo_legal"}
DADOS_PESSOAIS = ("nome_razao_social", "cpf", "cnpj", "nome_infrator", "nome_proprietario", "requerente",
                  "fiscalizad", "doc_fiscal", "nome_detentor", "empreendimento", "email", "telefone")


def todas_as_fontes():
    return [*S.EMBARGO_SOURCES, *S.suppression_sources(), *S.UC_SOURCES, *S.ALERT_SOURCES]


class ConversoesTests(SimpleTestCase):
    def test_numero_em_formato_brasileiro_e_americano(self):
        self.assertEqual(S.number("1.500,00"), 1500.0)
        self.assertEqual(S.number("0,2236"), 0.2236)
        self.assertEqual(S.number("589.611,28"), 589611.28)
        self.assertEqual(S.number("25.33"), 25.33)
        self.assertIsNone(S.number(""))
        self.assertIsNone(S.number(float("nan")))

    def test_datas(self):
        self.assertEqual(S.date_br("2022-10-19T04:00:00Z"), "19/10/2022")
        self.assertEqual(S.date_br("27/03/2025"), "27/03/2025")
        self.assertEqual(S.date_br("29-12-1997"), "29/12/1997")
        self.assertEqual(S.date_br("2020-03-19 00:00:00 AD"), "19/03/2020")
        self.assertEqual(S.date_br(1693267200000), "29/08/2023")
        self.assertEqual(S.date_br("1693267200000"), "29/08/2023")
        self.assertEqual(S.date_br("0214 -May 6  4:1"), "")
        self.assertEqual(S.date_br(None), "")

    def test_texto_corrige_acentuacao_duplamente_codificada(self):
        self.assertEqual(S.text("Reserva de Desenvolvimento SustentÃ¡vel"), "Reserva de Desenvolvimento Sustentável")
        self.assertEqual(S.text("Proteção\r\nIntegral  "), "Proteção Integral")
        self.assertEqual(S.text(774.0), "774")

    def test_join_sem_vazios_nem_repetidos(self):
        self.assertEqual(S.join("A", "", None, "a", "B"), "A — B")

    def test_so_a_parte_de_area_da_geometria(self):
        quadrado = Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])
        mista = GeometryCollection([quadrado, LineString([(0, 0), (2, 2)]), Point(5, 5)])
        self.assertEqual(S.polygonal(mista).geom_type, "MultiPolygon")
        self.assertIsNone(S.polygonal(GeometryCollection([Point(0, 0)])))
        self.assertIs(S.polygonal(quadrado), quadrado)

    def test_municipio_pelo_codigo_do_ibge(self):
        self.assertEqual(S.municipality_from_ibge(1721000), "Palmas")
        self.assertEqual(S.municipality_from_ibge("0"), "")


class FontesTests(SimpleTestCase):
    def test_rotulos_unicos_e_cabem_no_campo(self):
        labels = [s.label for s in todas_as_fontes()]
        self.assertEqual(len(labels), len(set(labels)))
        self.assertTrue(all(len(label) <= 100 for label in labels))

    def test_nenhuma_fonte_do_tocantins(self):
        self.assertNotIn("TO", {s.uf for s in todas_as_fontes()})

    def test_painel_verde_de_sp_um_ano_por_camada_sem_paginacao(self):
        sp = [s for s in S.suppression_sources() if s.uf == "SP"]
        self.assertEqual(sp[0].layer, "datageo:VWM_PAINEL_VERDE_SUPRESSAO_CFA_2019_POL")
        self.assertTrue(all(not s.paged for s in sp))

    def test_sema_mt_vai_com_a_chave(self):
        mt = [s for s in todas_as_fontes() if s.uf == "MT"]
        self.assertTrue(mt)
        for src in mt:
            self.assertIn("authkey", src.extra_params())

    def test_mapeadores_nao_gravam_dados_pessoais(self):
        grupos = [(S.EMBARGO_SOURCES, StateEmbargo), (S.suppression_sources(), StateSuppressionAuthorization),
                  (S.UC_SOURCES, StateConservationUnit), (S.ALERT_SOURCES, StateDeforestationAlert)]
        for fontes, modelo in grupos:
            campos = {f.name for f in modelo._meta.get_fields()}
            for src in fontes:
                linha = pd.Series({nome: "x" for nome in DADOS_PESSOAIS})
                saida = src.mapper(linha)
                self.assertTrue(set(saida) <= campos, (src.label, set(saida) - campos))
                for valor in saida.values():
                    self.assertNotEqual(valor, "x", src.label)

    def test_embargo_de_goias(self):
        linha = pd.Series({
            "codigo": "155 série A", "codigo_processo": "3482012", "data_criacao": "2011-12-21T03:00:00Z",
            "categoria": "Sem licença.", "nome_razao_social": "FULANO", "cpf_cnpj": "XXX.412.116-XX", "area": "25.33",
        })
        saida = S._go_embargo(linha)
        self.assertEqual(saida["term_number"], "155 série A")
        self.assertEqual(saida["embargo_date"], "21/12/2011")
        self.assertEqual(saida["declared_area_ha"], 25.33)
        self.assertNotIn("FULANO", str(saida))

    def test_uc_de_mato_grosso_so_estadual(self):
        mt = next(s for s in S.UC_SOURCES if s.uf == "MT")
        self.assertTrue(mt.keep(pd.Series({"jurisdicao": "Estadual"})))
        self.assertFalse(mt.keep(pd.Series({"jurisdicao": "Federal"})))

    def test_harpia_descarta_reservatorio(self):
        harpia = next(s for s in S.ALERT_SOURCES if s.uf == "BA")
        self.assertFalse(harpia.keep(pd.Series({"class_name": "Reservatório"})))
        self.assertTrue(harpia.keep(pd.Series({"class_name": "Desflorestamento"})))

    def test_fetch_aplica_filtro_local_e_descarta_sem_area(self):
        src = S.Source("BA", "INEMA-BA", "teste", "wfs", "http://x", "camada", S._ba_harpia,
                       keep=lambda r: r["class_name"] != "Reservatório")
        df = gpd.GeoDataFrame(
            {"class_name": ["Desflorestamento", "Reservatório", "Desflorestamento"]},
            geometry=[Polygon([(0, 0), (1, 0), (1, 1)]), Polygon([(0, 0), (1, 0), (1, 1)]), Point(0, 0)],
            crs="EPSG:4674",
        )
        with mock.patch.object(S, "fetch_wfs", return_value=df):
            self.assertEqual(len(src.fetch()), 1)


class RegistroTests(SimpleTestCase):
    def test_bases_registradas(self):
        modelos = {b["modelo"]: b for b in BASES_CONFIG}
        with mock.patch(
            "analysis.services.analyze_coordinates.overlap.formatter_register.get_disabled_fields_map", return_value={}
        ):
            formatters = FormatterRegister().formatters
        for modelo, nome in NOMES.items():
            self.assertIn(modelo, LAYER_REGISTRY)
            self.assertEqual(modelos[modelo]["nome_base"], nome)
            self.assertIsNone(modelos[modelo]["arquivo_upload"])
            self.assertIn(LAYER_REGISTRY[modelo]["model"], formatters)

    def test_guia_gravidade_e_icone(self):
        esperado = {
            "StateEmbargo": (ALERTA, "critical", "🚫"),
            "StateDeforestationAlert": (ALERTA, "critical", "🛰️"),
            "StateSuppressionAuthorization": (INFO, "info", "✅"),
            "StateConservationUnit": (ATENCAO, "warning", "🏞️"),
        }
        for modelo, (nivel, gravidade, icone) in esperado.items():
            guia = base_guide(NOMES[modelo])
            self.assertEqual(guia["nivel"], nivel, modelo)
            self.assertIn("estadua", guia["titulo"].lower(), modelo)
            self.assertEqual(base_severity(NOMES[modelo]), gravidade, modelo)
            self.assertEqual(base_icon(NOMES[modelo]), icone, modelo)

    def test_semaforo_inclui_embargo_e_alerta_estaduais(self):
        rl = {"tem_deficit": False, "avaliada": False}
        bases = [
            {"nome_base": NOMES["StateEmbargo"], "areas_relevantes": [{"area": 1}]},
            {"nome_base": NOMES["StateDeforestationAlert"], "areas_relevantes": [{"ano_alerta": "2026"}]},
            {"nome_base": NOMES["StateConservationUnit"], "areas_relevantes": [{"nome_uc": "Parque Estadual X"}]},
        ]
        checks = build_checklist(bases, rl, None, None)
        embargo, alerta = checks[0], checks[1]
        self.assertEqual(embargo["pergunta"], "A área tem embargo ambiental?")
        self.assertEqual(embargo["status"], ALERTA)
        self.assertEqual(alerta["status"], ALERTA)
        self.assertEqual(alerta["resposta"], "Sim — 2026")
        uc = next(c for c in checks if c["pergunta"] == "A área fica dentro de uma área protegida?")
        self.assertEqual(uc["resposta"], "Sim — Parque Estadual X")


class FormattersTests(SimpleTestCase):
    def _check(self, formatter, obj):
        saida = formatter.format(obj, INTERSEC)
        self.assertFalse(CHAVES_RESERVADAS & set(saida))
        self.assertEqual(saida["area"], 3.0)
        self.assertTrue(saida["item_info"])
        return saida

    def test_embargo(self):
        obj = StateEmbargo(uf="MT", agency="SEMA-MT", term_number="0143000522", embargo_date="19/10/2022",
                           municipality="Juína", description="DESMATAMENTO", situation="Embargado")
        saida = self._check(F.StateEmbargoFormatter(), obj)
        self.assertIn("Embargo SEMA-MT nº 0143000522", saida["item_info"])
        self.assertIn("Juína/MT", saida["item_info"])

    def test_autorizacao(self):
        obj = StateSuppressionAuthorization(uf="GO", agency="SEMAD-GO", authorization_type="ASV", process_number="2025",
                                            issue_date="15/10/2025", expiry_date="14/10/2030", authorized_area_ha=12.5)
        saida = self._check(F.StateSuppressionAuthorizationFormatter(), obj)
        self.assertIn("válida até 14/10/2030", saida["item_info"])
        self.assertIn("12,50 ha autorizados", saida["item_info"])

    def test_uc(self):
        obj = StateConservationUnit(uf="BA", agency="INEMA-BA", name="Parque Estadual X", category="Parque Estadual")
        saida = self._check(F.StateConservationUnitFormatter(), obj)
        self.assertEqual(saida["nome_uc"], "Parque Estadual X")

    def test_alerta(self):
        obj = StateDeforestationAlert(uf="PA", agency="SEMAS-PA", alert_class="Desmatamento ilegal (LDI)",
                                      detection_date="25/06/2019", year="2019", alert_area_ha=51.48)
        saida = self._check(F.StateDeforestationAlertFormatter(), obj)
        self.assertEqual(saida["ano_alerta"], "2019")


class ConsultaAoVivoTests(SimpleTestCase):
    """PRODES/MapBiomas fora do TO: só o retângulo da área, gravado como cache."""
    PALMAS = GEOSGeometry("POLYGON((-48.4 -10.3, -48.3 -10.3, -48.3 -10.2, -48.4 -10.2, -48.4 -10.3))", srid=4674)
    BALSAS = GEOSGeometry("POLYGON((-46.1 -7.6, -46.0 -7.6, -46.0 -7.5, -46.1 -7.5, -46.1 -7.6))", srid=4674)

    def test_so_consulta_fora_do_tocantins(self):
        self.assertFalse(live_layers.needs_live(self.PALMAS))
        self.assertTrue(live_layers.needs_live(self.BALSAS))

    def test_no_tocantins_nao_chama_a_api(self):
        with mock.patch.object(live_layers, "_save") as save:
            fetch = mock.Mock()
            with mock.patch.dict(live_layers.LIVE_LAYERS, {Prodes: live_layers.LiveLayer(
                    Prodes, None, "PRODES", "x", (fetch,), lambda r: r.get("uuid"))}):
                self.assertIsNone(live_layers.sync_geometry(Prodes, self.PALMAS))
            fetch.assert_not_called()
            save.assert_not_called()

    def test_filtro_exclui_o_tocantins(self):
        with mock.patch.object(live_layers, "fetch_wfs") as fetch:
            fetch.return_value = gpd.GeoDataFrame({"geometry": []}, geometry="geometry", crs="EPSG:4674")
            for f in live_layers.LIVE_LAYERS[Prodes].fetchers + live_layers.LIVE_LAYERS[DeforestationMapbiomas].fetchers:
                f((-46.1, -7.6, -46.0, -7.5))
            filtros = [c.kwargs["cql_filter"] for c in fetch.call_args_list]
        self.assertIn("BBOX(geom,-46.1,-7.6,-46.0,-7.5,'EPSG:4674') AND state<>'TOCANTINS'", filtros)
        self.assertIn("BBOX(geom,-46.1,-7.6,-46.0,-7.5,'EPSG:4674') AND state<>'TO'", filtros)
        self.assertTrue(any("states NOT LIKE '%TOCANTINS%'" in f for f in filtros))

    def test_api_fora_do_ar_vira_aviso(self):
        with mock.patch.object(live_layers, "fetch_wfs", side_effect=ConnectionError("timeout")):
            aviso = live_layers.sync_geometry(Prodes, self.BALSAS)
        self.assertIn("PRODES", aviso)
        self.assertIn("fora do ar", aviso)

    def test_grava_as_feicoes_trazidas(self):
        df = gpd.GeoDataFrame(
            {"uuid": ["a-1"], "main_class": ["desmatamento"], "year": [2020], "image_date": ["2020-07-01"],
             "satellite": ["Landsat"]},
            geometry=[Polygon([(-46.05, -7.55), (-46.04, -7.55), (-46.04, -7.54)])], crs="EPSG:4674",
        )
        empty = gpd.GeoDataFrame({"geometry": []}, geometry="geometry", crs="EPSG:4674")
        with mock.patch.object(live_layers, "fetch_wfs", side_effect=[df, empty]), \
                mock.patch.object(Prodes.objects, "bulk_create") as bulk, \
                mock.patch.object(live_layers.transaction, "atomic"):
            self.assertIsNone(live_layers.sync_geometry(Prodes, self.BALSAS))
        gravados = bulk.call_args.args[0]
        self.assertEqual([p.hash_id for p in gravados], ["a-1"])
        self.assertEqual(gravados[0].source, "Prodes (consulta ao vivo)")
        self.assertEqual(bulk.call_args.kwargs["unique_fields"], ["hash_id"])
        self.assertGreater(gravados[0].area_ha, 0)



# --- Bases federais por API ---------------------------------------------------

NOMES_FEDERAIS = {
    "IcmbioEmbargo": "Base de Embargos do ICMBio",
    "NationalConservationUnit": "Base de Unidades de Conservação do Brasil (CNUC)",
    "PublicForest": "Base de Florestas Públicas (CNFP)",
    "MiningProcess": "Base de Processos Minerários (ANM)",
    "Cave": "Base de Cavernas (CANIE)",
}


def fontes_federais():
    return [*N.ICMBIO_EMBARGO_SOURCES, *N.CNUC_SOURCES, *N.CNFP_SOURCES, *N.CAVE_SOURCES]


class FontesFederaisTests(SimpleTestCase):
    def test_uf_pelo_nome(self):
        self.assertEqual(N.uf_code("Minas Gerais"), "MG")
        self.assertEqual(N.uf_code("SÃO PAULO"), "SP")
        self.assertEqual(N.uf_code("to"), "TO")
        self.assertEqual(N.uf_code("Atlântida"), "")
        self.assertEqual(N.uf_codes("MINAS GERAIS, RIO DE JANEIRO, SÃO PAULO"), ["MG", "RJ", "SP"])

    def test_rotulos_unicos_e_cabem_no_campo(self):
        labels = [s.label for s in [*todas_as_fontes(), *fontes_federais()]]
        self.assertEqual(len(labels), len(set(labels)))
        self.assertTrue(all(len(label) <= 100 for label in labels))

    def test_cnuc_sem_duplicar_bases_proprias(self):
        keep = N.CNUC_SOURCES[0].keep
        # Só do Tocantins: já está nas bases do Naturatins.
        self.assertFalse(keep(pd.Series({"uf": "TOCANTINS", "esfera": "Federal"})))
        # Estadual de estado com API própria (GO): já está em StateConservationUnit.
        self.assertFalse(keep(pd.Series({"uf": "GOIÁS", "esfera": "Estadual"})))
        # Estadual de estado sem API (MA), federal e municipal: entram.
        self.assertTrue(keep(pd.Series({"uf": "MARANHÃO", "esfera": "Estadual"})))
        self.assertTrue(keep(pd.Series({"uf": "GOIÁS", "esfera": "Federal"})))
        self.assertTrue(keep(pd.Series({"uf": "GOIÁS", "esfera": "Municipal"})))
        # Federal que cruza o TO e outro estado: entra.
        self.assertTrue(keep(pd.Series({"uf": "TOCANTINS, MARANHÃO", "esfera": "Federal"})))

    def test_rj_entra_nas_ucs_estaduais(self):
        rj = next(s for s in S.UC_SOURCES if s.uf == "RJ")
        self.assertFalse(rj.keep(pd.Series({"jurisdicao": "FEDERAL"})))
        self.assertTrue(rj.keep(pd.Series({"jurisdicao": "ESTADUAL"})))
        saida = rj.mapper(pd.Series({"nome": "PARQUE ESTADUAL DA PEDRA BRANCA", "categoria": "PE",
                                     "tipo_1": "Proteção Integral", "criacao": "1974"}))
        self.assertEqual(saida["name"], "Parque Estadual Da Pedra Branca")
        self.assertEqual(saida["legal_act"], "Criada em 1974")
        self.assertNotIn("RJ", {s.uf for s in N.CNUC_SOURCES})
        self.assertIn("RJ", N._state_uc_ufs())

    def test_cnfp_sem_terra_indigena_nem_uc(self):
        keep = N.CNFP_SOURCES[0].keep
        self.assertTrue(keep(pd.Series({"legenda": "Florestas Não Destinadas"})))
        self.assertTrue(keep(pd.Series({"legenda": "Assentamento"})))
        self.assertFalse(keep(pd.Series({"legenda": "Terra Indígena"})))
        self.assertFalse(keep(pd.Series({"legenda": "Unidade de Conservação"})))
        self.assertEqual(N.CNFP_SOURCES[0].kind, "wfs_gml")

    def test_embargo_do_icmbio_sem_dados_pessoais(self):
        linha = pd.Series({
            "numero_emb": "000005", "serie": "A", "numero_ai": "000005-A", "cpf_cnpj": "01914517970",
            "autuado": "FULANO DE TAL", "nome_uc": "FLONA do Bom Futuro", "municipio": "Porto Velho", "uf": "RO",
            "data": "2009-09-20Z", "processo": "02070.001647/2010-31", "desc_inf_1": "SEM LICENÇA",
            "desc_san_1": "EMBARGO DA ATIVIDADE", "julgamento": None,
        })
        saida = N._icmbio_embargo(linha)
        campos = {f.name for f in IcmbioEmbargo._meta.get_fields()}
        self.assertTrue(set(saida) <= campos)
        self.assertEqual(saida["term_number"], "000005-A")
        self.assertEqual(saida["embargo_date"], "20/09/2009")
        self.assertEqual(saida["uf"], "RO")
        self.assertEqual(saida["situation"], "Embargado")
        self.assertNotIn("FULANO", str(saida))
        self.assertNotIn("01914517970", str(saida))

    def test_sigmine_sem_titular(self):
        linha = pd.Series({"processo": "862117/1994", "fase": "CONCESSÃO DE LAVRA", "nome": "FULANO DE TAL",
                           "subs": "MICAXISTO", "uso": "Demais substâncias", "uf": "GO", "area_ha": 35,
                           "ult_evento": "418 - CONC LAV"})
        saida = N.mining_fields(linha)
        self.assertEqual(saida["phase"], "Concessão de lavra")
        self.assertEqual(saida["declared_area_ha"], 35.0)
        self.assertNotIn("FULANO", str(saida))
        self.assertTrue(set(saida) <= {f.name for f in MiningProcess._meta.get_fields()})

    def test_caverna_vira_circulo_de_250_m(self):
        src = N.CAVE_SOURCES[0]
        df = gpd.GeoDataFrame(
            {"num_canie": ["003555.00927.31.49309"], "nome": ["Abrigo do Declive"], "estado": ["Minas Gerais"],
             "municipio": ["Pedro Leopoldo"], "nvl_valida": ["Nível 1"]},
            geometry=[Point(-44.020411, -19.586272)], crs="EPSG:4674",
        )
        with mock.patch.object(S, "fetch_wfs", return_value=df):
            saida = src.fetch()
        self.assertEqual(len(saida), 1)
        circulo = saida.geometry.iloc[0]
        self.assertEqual(circulo.geom_type, "Polygon")
        self.assertTrue(circulo.contains(Point(-44.020411, -19.586272)))
        area_ha = gpd.GeoSeries([circulo], crs="EPSG:4674").to_crs(epsg=5880).area.iloc[0] / 10000
        self.assertAlmostEqual(area_ha, 3.1416 * 250 ** 2 / 10000, delta=0.2)
        self.assertEqual(src.mapper(saida.iloc[0])["uf"], "MG")

    def test_uf_da_feicao_vale_mais_que_a_da_camada(self):
        importer = IcmbioEmbargoImporter()
        src = N.ICMBIO_EMBARGO_SOURCES[0]
        row = pd.Series({"numero_emb": "1", "uf": "RO", "geometry": Polygon([(0, 0), (1, 0), (1, 1)])})
        limits = importer._char_limits()
        obj = importer._build(src, row, None, limits)
        self.assertEqual(obj.uf, "RO")
        self.assertEqual(obj.agency, "ICMBio")
        sem_uf = importer._build(src, pd.Series({"numero_emb": "1", "geometry": row.geometry}), None, limits)
        self.assertEqual(sem_uf.uf, "BR")

    def test_mineracao_do_tocantins_importa_so_o_to(self):
        with mock.patch.object(N, "fetch_arcgis_layer") as fetch:
            MiningProcessImporter().load_dataframe()
        self.assertEqual(fetch.call_args.kwargs["where"], "UF='TO'")


class RegistroFederaisTests(SimpleTestCase):
    def test_bases_registradas(self):
        modelos = {b["modelo"]: b for b in BASES_CONFIG}
        with mock.patch(
            "analysis.services.analyze_coordinates.overlap.formatter_register.get_disabled_fields_map", return_value={}
        ):
            formatters = FormatterRegister().formatters
        for modelo, nome in NOMES_FEDERAIS.items():
            self.assertIn(modelo, LAYER_REGISTRY)
            self.assertEqual(modelos[modelo]["nome_base"], nome)
            self.assertIsNone(modelos[modelo]["arquivo_upload"])
            self.assertIn(LAYER_REGISTRY[modelo]["model"], formatters)

    def test_guia_gravidade_e_icone(self):
        esperado = {
            "IcmbioEmbargo": (ALERTA, "critical", "🚫", "Embargos do ICMBio"),
            "NationalConservationUnit": (ATENCAO, "warning", "🏞️", "Unidades de Conservação (cadastro nacional)"),
            "PublicForest": (ATENCAO, "warning", "🌳", "Florestas públicas"),
            "MiningProcess": (INFO, "info", "⛏️", "Processos minerários (ANM)"),
            "Cave": (ATENCAO, "warning", "🦇", "Cavernas"),
        }
        for modelo, (nivel, gravidade, icone, titulo) in esperado.items():
            guia = base_guide(NOMES_FEDERAIS[modelo])
            self.assertEqual(guia["titulo"], titulo, modelo)
            self.assertEqual(guia["nivel"], nivel, modelo)
            self.assertEqual(base_severity(NOMES_FEDERAIS[modelo]), gravidade, modelo)
            self.assertEqual(base_icon(NOMES_FEDERAIS[modelo]), icone, modelo)

    def test_semaforo_inclui_embargo_do_icmbio_e_uc_do_cnuc(self):
        rl = {"tem_deficit": False, "avaliada": False}
        bases = [
            {"nome_base": NOMES_FEDERAIS["IcmbioEmbargo"], "areas_relevantes": [{"area": 1}]},
            {"nome_base": NOMES_FEDERAIS["NationalConservationUnit"],
             "areas_relevantes": [{"nome_uc": "Parque Nacional X"}]},
        ]
        checks = build_checklist(bases, rl, None, None)
        self.assertEqual(checks[0]["status"], ALERTA)
        uc = next(c for c in checks if c["pergunta"] == "A área fica dentro de uma área protegida?")
        self.assertEqual(uc["resposta"], "Sim — Parque Nacional X")


class FormattersFederaisTests(SimpleTestCase):
    def _check(self, formatter, obj):
        saida = formatter.format(obj, INTERSEC)
        self.assertFalse(CHAVES_RESERVADAS & set(saida))
        self.assertEqual(saida["area"], 3.0)
        self.assertTrue(saida["item_info"])
        return saida

    def test_embargo_icmbio(self):
        obj = IcmbioEmbargo(uf="RO", agency="ICMBio", term_number="000005-A", embargo_date="20/09/2009",
                            municipality="Porto Velho", conservation_unit="FLONA do Bom Futuro")
        saida = self._check(F.IcmbioEmbargoFormatter(), obj)
        self.assertIn("Embargo ICMBio nº 000005-A", saida["item_info"])
        self.assertEqual(saida["numero_termo"], "000005-A")

    def test_uc_cnuc(self):
        obj = NationalConservationUnit(name="Parque Nacional X", category="Parque", sphere="Federal", ufs="MA, PI")
        saida = self._check(F.NationalConservationUnitFormatter(), obj)
        self.assertEqual(saida["nome_uc"], "Parque Nacional X")
        self.assertIn("UC federal", saida["item_info"])

    def test_floresta_publica(self):
        obj = PublicForest(uf="MA", agency="INCRA", legend="Florestas Não Destinadas", category="GLEBA ARRECADADA",
                           government="Federal", code="FPB-1")
        saida = self._check(F.PublicForestFormatter(), obj)
        self.assertIn("Floresta pública — Florestas Não Destinadas", saida["item_info"])

    def test_processo_minerario(self):
        obj = MiningProcess(process="862117/1994", phase="Concessão de lavra", substance="Micaxisto", uf="GO")
        saida = self._check(F.MiningProcessFormatter(), obj)
        self.assertEqual(saida["processo_minerario"], "862117/1994")

    def test_caverna(self):
        obj = Cave(uf="MG", agency="CECAV/ICMBio", name="Abrigo do Declive", canie_number="003555")
        saida = self._check(F.CaveFormatter(), obj)
        self.assertIn("250 m", saida["item_info"])


class ConsultaAoVivoFederaisTests(SimpleTestCase):
    """SIGEF e SIGMINE fora do TO: só o retângulo da área, sem o Tocantins."""
    EXTENT = (-46.1, -7.6, -46.0, -7.5)

    def test_sigef_exclui_o_tocantins(self):
        with mock.patch.object(live_layers, "fetch_wfs") as fetch:
            fetch.return_value = gpd.GeoDataFrame({"geometry": []}, geometry="geometry", crs="EPSG:4674")
            live_layers.LIVE_LAYERS[Sigef].fetchers[0](self.EXTENT)
        self.assertEqual(fetch.call_args.kwargs["cql_filter"],
                         "BBOX(geometry,-46.1,-7.6,-46.0,-7.5,'EPSG:4674') AND uf_id<>17")
        self.assertEqual(fetch.call_args.args[1], "geonode:sigef_geo")

    def test_sigmine_exclui_o_tocantins(self):
        vazio = gpd.GeoDataFrame({"geometry": []}, geometry="geometry", crs="EPSG:4674")
        with mock.patch.object(N, "fetch_arcgis_layer", return_value=vazio) as fetch:
            live_layers.LIVE_LAYERS[MiningProcess].fetchers[0](self.EXTENT)
        self.assertEqual(fetch.call_args.kwargs["where"], "UF<>'TO'")
        self.assertEqual(fetch.call_args.kwargs["extent"], self.EXTENT)

    def test_grava_parcela_do_sigef(self):
        df = gpd.GeoDataFrame(
            {"parcela_codigo": ["9ad7cfba"], "nome_area": ["Fazenda X"], "codigo_imovel": ["930"], "status": ["CERTIFICADA"]},
            geometry=[Polygon([(-46.05, -7.55), (-46.04, -7.55), (-46.04, -7.54)])], crs="EPSG:4674",
        )
        with mock.patch.object(live_layers, "fetch_wfs", return_value=df), \
                mock.patch.object(Sigef.objects, "bulk_create") as bulk, \
                mock.patch.object(live_layers.transaction, "atomic"):
            self.assertIsNone(live_layers.sync_geometry(Sigef, ConsultaAoVivoTests.BALSAS))
        gravados = bulk.call_args.args[0]
        self.assertEqual([p.hash_id for p in gravados], ["9ad7cfba"])
        self.assertEqual(gravados[0].name, "Fazenda X")
        self.assertEqual(gravados[0].source, "SIGEF (consulta ao vivo)")
