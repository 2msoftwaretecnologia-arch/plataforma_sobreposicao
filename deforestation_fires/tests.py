from django.contrib.gis.geos import GEOSGeometry
from django.test import SimpleTestCase

from analysis.services.view_services.report_service import ALERTA, ATENCAO, INFO, base_guide, build_checklist
from analysis.templatetags.report_extras import base_severity
from control_panel.bases_config import BASES_CONFIG
from control_panel.layer_registry import LAYER_REGISTRY
from deforestation_fires.models import (
    MptoAuthorizedDeforestation,
    MptoDeforestationClassification,
    MptoPropertyAlertHistory,
    MptoRealTimeAlert,
)
from deforestation_fires.services.formatter import mpto_formatters as F
from deforestation_fires.tasks import mpto_importers as I
from kernel.service.arcgis import _fold, pick

SQUARE = GEOSGeometry("POLYGON((-48 -10, -47.99 -10, -47.99 -9.99, -48 -9.99, -48 -10))", srid=4674)
INTERSEC = {"intersection_area_ha": 2.5, "intersection_geom": SQUARE}
NOMES = {
    "MptoAuthorizedDeforestation": "Base de Autorizações de Desmatamento do Naturatins (MPTO)",
    "MptoRealTimeAlert": "Base de Alertas de Desmatamento em Tempo Real (MPTO)",
    "MptoDeforestationClassification": "Base de Desmatamento Legal e Ilegal por Imóvel (MPTO)",
    "MptoPropertyAlertHistory": "Base de Histórico de Alertas por Imóvel (MPTO)",
}


class ArcgisHelpersTests(SimpleTestCase):
    def test_fold_limpa_acento_e_caractere_quebrado(self):
        self.assertEqual(_fold("Município"), "municipio")
        self.assertEqual(_fold("Munic�\xadpio"), "municpio")
        self.assertEqual(_fold("�\udc81rea_Auto"), "rea_auto")
        self.assertEqual(_fold("MÊS"), "mes")

    def test_pick_ignora_vazio_e_nan(self):
        row = {"a": " ", "b": float("nan"), "c": None, "d": "ok"}
        self.assertEqual(pick(row, "a", "b", "c", "d"), "ok")
        self.assertIsNone(pick(row, "a", "b"))


class MptoImportersTests(SimpleTestCase):
    def test_autorizacao(self):
        row = {"num_aef": 500, "mes": "8", "ano": "2024", "municipio": "Colméia", "processo": "2024/1",
               "titular_ae": "FULANO", "nome_do_im": "LOTE 27", "area_auto": 21.0239, "numerocar": "2774214",
               "validade": "Agosto/2026", "cpf_cnpj": "123"}
        fields = I.MptoAuthorizedDeforestationImporter().format_fields(row)
        self.assertEqual(fields["aef_number"], "500")
        self.assertEqual(fields["authorized_area_ha"], 21.0239)
        self.assertNotIn("123", fields.values())  # CPF fica de fora

    def test_alerta_converte_datas(self):
        row = {"idt_alerta": 9640684, "tipo": "Desmatamento - Corte Raso", "cidades": "Wanderlândia - TO",
               "area_ha": 3.6, "dat_antes": "2025-07-09", "dat_depois": "2025-07-10", "dat_public": "16/07/2025 13:00:00"}
        fields = I.MptoRealTimeAlertImporter().format_fields(row)
        self.assertEqual(fields["alert_id"], "9640684")
        self.assertEqual(fields["image_after_date"], "10/07/2025")

    def test_classificacao_data_em_milissegundos(self):
        row = {"numero_car": "1117472", "categoria": "Ilegal", "layer": "2025", "desm_legal": 0,
               "desm_ilega": 1.17, "alerta_car": 1.17, "data_atual": 1763510400000, "telefone_c": "(63) 9999"}
        fields = I.MptoDeforestationClassificationImporter().format_fields(row)
        self.assertEqual(fields["reference_date"], "19/11/2025")
        self.assertEqual(fields["illegal_ha"], 1.17)
        self.assertNotIn("(63) 9999", fields.values())

    def test_historico_resume_anos_com_alerta(self):
        row = {"numero_car": "348383", "num_alerta": 2, "alerta_car": 45.0,
               "alerta2019": 0.0, "alerta2021": 42.85, "alerta2024": 2.15}
        fields = I.MptoPropertyAlertHistoryImporter().format_fields(row)
        self.assertEqual(fields["alerts_by_year"], "2021: 42,85 ha; 2024: 2,15 ha")
        self.assertEqual(fields["alert_count"], 2)


class MptoFormattersTests(SimpleTestCase):
    def _formata(self, formatter, obj):
        out = formatter.format(obj, INTERSEC)
        # `status` faria o template da análise tratar o item como imóvel do SICAR.
        self.assertNotIn("status", out)
        self.assertEqual(out["area"], 2.5)
        self.assertIn("polygon_geojson", out)
        return out

    def test_autorizacao(self):
        obj = MptoAuthorizedDeforestation(aef_number="500", year="2024", month="8", property_name="LOTE 27",
                                          holder_name="FULANO", authorized_area_ha=1234.5, validity="Agosto/2026")
        out = self._formata(F.MptoAuthorizedDeforestationFormatter(), obj)
        self.assertEqual(out["item_info"], "AEF nº 500 (8/2024) — LOTE 27 — titular: FULANO — "
                                           "1.234,50 ha autorizados — validade: Agosto/2026")

    def test_alerta_tem_ano_para_o_semaforo(self):
        obj = MptoRealTimeAlert(alert_id="1", image_before_date="09/07/2025", image_after_date="10/07/2025")
        self.assertEqual(self._formata(F.MptoRealTimeAlertFormatter(), obj)["ano_alerta"], "2025")

    def test_classificacao(self):
        obj = MptoDeforestationClassification(property_name="FAZ", car_number="1", period="2024",
                                              category="Ilegal", legal_ha=0, illegal_ha=3.19)
        out = self._formata(F.MptoDeforestationClassificationFormatter(), obj)
        self.assertIn("2024: Ilegal", out["item_info"])
        self.assertIn("ilegal 3,19 ha", out["item_info"])

    def test_historico(self):
        obj = MptoPropertyAlertHistory(property_name="", alert_count=1, total_alert_ha=3.63, alerts_by_year="2023: 3,63 ha")
        out = self._formata(F.MptoPropertyAlertHistoryFormatter(), obj)
        self.assertTrue(out["item_info"].startswith("Imóvel sem nome — 1 alerta, 3,63 ha"))


class MptoRegistroTests(SimpleTestCase):
    def test_bases_registradas_no_painel(self):
        modelos = {b["modelo"]: b for b in BASES_CONFIG}
        for modelo, nome in NOMES.items():
            self.assertIn(modelo, LAYER_REGISTRY)
            self.assertEqual(modelos[modelo]["nome_base"], nome)
            self.assertTrue(modelos[modelo]["fonte_api"])

    def test_guia_e_gravidade_do_relatorio(self):
        esperado = {
            "MptoAuthorizedDeforestation": (INFO, "info"),
            "MptoRealTimeAlert": (ALERTA, "critical"),
            "MptoDeforestationClassification": (ATENCAO, "warning"),
            "MptoPropertyAlertHistory": (ATENCAO, "warning"),
        }
        for modelo, (nivel, gravidade) in esperado.items():
            self.assertEqual(base_guide(NOMES[modelo])["nivel"], nivel)
            self.assertEqual(base_severity(NOMES[modelo]), gravidade)

    def test_alerta_em_tempo_real_acende_semaforo(self):
        bases = [{"nome_base": NOMES["MptoRealTimeAlert"], "areas_relevantes": [{"ano_alerta": "2025"}]}]
        rl = {"tem_deficit": False, "avaliada": False}
        check = build_checklist(bases, rl, None, None)[1]
        self.assertEqual(check["pergunta"], "Há alerta de desmatamento recente?")
        self.assertEqual(check["status"], ALERTA)
        self.assertEqual(check["resposta"], "Sim — 2025")


PRODES = "Base de Dados Prodes"


class ProdesMarcoTests(SimpleTestCase):
    """Só o desmatamento depois de 22/07/2008 (PRODES 2009 em diante) importa."""

    def test_ano_que_separa_o_marco(self):
        from deforestation_fires.services.prodes import prodes_pos_marco

        self.assertFalse(prodes_pos_marco({"ano": "2008"}))
        self.assertFalse(prodes_pos_marco({"ano": "2002"}))
        self.assertTrue(prodes_pos_marco({"ano": "2009"}))
        self.assertTrue(prodes_pos_marco({"ano": "2010.0"}))
        # Sem ano: na dúvida, mostra como relevante.
        self.assertTrue(prodes_pos_marco({}))

    def test_formatter_marca_o_item(self):
        from deforestation_fires.models import Prodes
        from deforestation_fires.services.formatter.prodes_formatter import ProdesFormatter

        obj = Prodes(identification="DESMATAMENTO", year="2008", image_date="2008-08-01", satelite="LANDSAT-5")
        out = ProdesFormatter().format(obj, INTERSEC)
        self.assertFalse(out["pos_marco_2008"])
        self.assertIn("antes de 22/07/2008", out["item_info"])

    def test_gravidade_e_ordem_na_tela(self):
        from analysis.templatetags.report_extras import base_severity_of, itens_da_base

        antigo = {"nome_base": PRODES, "areas_encontradas": [{"ano": "2004", "area": 3}]}
        self.assertEqual(base_severity_of(antigo), "info")
        misto = {"nome_base": PRODES, "areas_encontradas": [{"ano": "2004", "area": 9}, {"ano": "2015", "area": 1}]}
        self.assertEqual(base_severity_of(misto), "critical")
        self.assertEqual([i["ano"] for i in itens_da_base(misto)], ["2015", "2004"])

    def test_semaforo_so_acende_depois_do_marco(self):
        rl = {"tem_deficit": False, "avaliada": False}
        so_antigo = [{"nome_base": PRODES, "areas_relevantes": [{"ano": "2006", "area": 4}]}]
        check = build_checklist(so_antigo, rl, None, None)[2]
        self.assertEqual(check["pergunta"], "O governo registrou desmatamento depois de 22/07/2008?")
        self.assertEqual(check["status"], "ok")
        self.assertIn("2006", check["explicacao"])

        recente = [{"nome_base": PRODES, "areas_relevantes": [{"ano": "2006", "area": 4}, {"ano": "2021", "area": 2}]}]
        check = build_checklist(recente, rl, None, None)[2]
        self.assertEqual(check["status"], ATENCAO)
        self.assertEqual(check["resposta"], "Sim — 2021")
