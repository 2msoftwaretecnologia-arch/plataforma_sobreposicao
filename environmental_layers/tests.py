import geopandas as gpd
from django.test import SimpleTestCase
from shapely.geometry import box

from analysis.services.analyze_coordinates.overlap.final_result_builder import FinalResultBuilder
from environmental_layers.constants import PHYTOECOLOGY_PERCENTAGE
from environmental_layers.tasks.phytoecology_importer import (
    CERRADO,
    FLORESTA,
    MASSA_DAGUA,
    SUL_PARALELO_13,
    reserve_class,
)
from environmental_layers.tasks.zoning_importer import (
    APA_SOURCE,
    ZEE_SOURCE,
    is_cantao_apa,
    merge_apa_zoning,
)


def row(cd_fito, clas_domi, leg_uveg="", ao_sul_13=False):
    return {"cd_fito": cd_fito, "clas_domi": clas_domi, "leg_uveg": leg_uveg, "ao_sul_13": ao_sul_13}


class ReserveClassTests(SimpleTestCase):
    def test_classes_sao_chaves_do_percentual(self):
        for classe in (CERRADO, FLORESTA, MASSA_DAGUA, SUL_PARALELO_13):
            self.assertIn(classe, PHYTOECOLOGY_PERCENTAGE)

    def test_massa_dagua_vale_tambem_ao_sul_do_13(self):
        self.assertEqual(reserve_class(row("Magua", "Magua", ao_sul_13=True)), MASSA_DAGUA)

    def test_ao_sul_do_paralelo_13(self):
        self.assertEqual(reserve_class(row("D", "Ds", "Ds", ao_sul_13=True)), SUL_PARALELO_13)

    def test_vegetacao_natural_usa_a_classe_dominante(self):
        self.assertEqual(reserve_class(row("S", "Saf", "Saf")), CERRADO)
        self.assertEqual(reserve_class(row("A", "Asp", "Asp")), FLORESTA)
        self.assertEqual(reserve_class(row("H", "Paas", "Paas")), CERRADO)
        # Contato Savana/Floresta: a classe dominante decide.
        self.assertEqual(reserve_class(row("SN", "Hae", "Hae")), FLORESTA)
        self.assertEqual(reserve_class(row("SO", "Sas", "Sas")), CERRADO)
        self.assertEqual(reserve_class(row("SN", "SNt", "SNt")), CERRADO)

    def test_uso_antropico_usa_a_regiao_fitoecologica(self):
        # `Ap` (pastagem) começa com "A", mas não é Floresta Ombrófila Aberta.
        self.assertEqual(reserve_class(row("S", "Ap")), CERRADO)
        self.assertEqual(reserve_class(row("D", "Ap")), FLORESTA)
        self.assertEqual(reserve_class(row("SN", "Vsp")), CERRADO)
        self.assertEqual(reserve_class(row("SO", "Ap")), CERRADO)



class ZoneamentoApaCantaoTests(SimpleTestCase):
    def _zee(self):
        return gpd.GeoDataFrame(
            {
                "nm_zona": ["Apa Ilha do Bananal / Cantão", "Dois Irmãos do Tocantins"],
                "zona_sigla": ["ZEUS", "ZDI-4"],
                "_source": ZEE_SOURCE,
            },
            geometry=[box(0, 0, 10, 10), box(10, 0, 20, 10)],
            crs=4674,
        )

    def _apa(self):
        # Cobre a APA quase toda (falta a faixa 0-1) e invade 1 de largura no vizinho.
        return gpd.GeoDataFrame(
            {"Sigla_Zona": ["ZProd", "ZUR"], "Zona": ["Zona de Producao", "Zona de Uso Restrito"]},
            geometry=[box(1, 0, 6, 10), box(6, 0, 11, 10)],
            crs=4674,
        )

    def test_identifica_o_poligono_da_apa_no_zee(self):
        self.assertTrue(is_cantao_apa("Apa Ilha do Bananal / Cantão"))
        self.assertTrue(is_cantao_apa("APA ILHA DO BANANAL/CANTAO"))
        self.assertFalse(is_cantao_apa("Parque Estadual do Cantão"))
        self.assertFalse(is_cantao_apa("Apa do Jalapão"))

    def test_zonas_da_apa_substituem_o_poligono_unico(self):
        df = merge_apa_zoning(self._zee(), self._apa())
        apa = df[df["_source"] == APA_SOURCE]
        self.assertEqual(
            sorted(apa["nm_zona"]),
            ["APA Ilha do Bananal/Cantão – Zona de Produção", "APA Ilha do Bananal/Cantão – Zona de Uso Restrito"],
        )
        self.assertEqual(sorted(apa["zona_sigla"]), ["ZProd", "ZUR"])

        # Do ZEUS antigo só sobra a faixa que o shapefile não cobre.
        sobra = df[df["nm_zona"] == "Apa Ilha do Bananal / Cantão"]
        self.assertEqual(len(sobra), 1)
        self.assertAlmostEqual(sobra.geometry.iloc[0].area, 10.0)

        # A zona vizinha do ZEE não é recortada.
        vizinha = df[df["nm_zona"] == "Dois Irmãos do Tocantins"]
        self.assertAlmostEqual(vizinha.geometry.iloc[0].area, 100.0)

    def test_apa_totalmente_coberta_some_do_zee(self):
        apa = self._apa()
        apa.loc[0, "geometry"] = box(-1, 0, 6, 10)
        df = merge_apa_zoning(self._zee(), apa)
        zee = df[df["_source"] == ZEE_SOURCE]
        self.assertEqual(list(zee["nm_zona"]), ["Dois Irmãos do Tocantins"])

    def test_arquivo_sem_as_colunas_esperadas(self):
        apa = self._apa().rename(columns={"Sigla_Zona": "sigla"})
        with self.assertRaisesMessage(ValueError, "Sigla_Zona"):
            merge_apa_zoning(self._zee(), apa)


class AgrupamentoZoneamentoTests(SimpleTestCase):
    def test_pedacos_da_mesma_zona_viram_uma_linha(self):
        records = [
            {"zona": "APA – Zona de Uso Restrito", "sigla": "ZUR", "area": 2.0, "polygon_wkt": "POLYGON((0 0,1 0,1 1,0 1,0 0))"},
            {"zona": "APA – Zona de Uso Restrito", "sigla": "ZUR", "area": 3.0, "polygon_wkt": "POLYGON((2 0,3 0,3 1,2 1,2 0))"},
            {"zona": "APA – Zona de Produção", "sigla": "ZProd", "area": 5.0, "polygon_wkt": "POLYGON((4 0,5 0,5 1,4 1,4 0))"},
        ]
        result = FinalResultBuilder._group_records(FinalResultBuilder.__new__(FinalResultBuilder), "ZoningArea", records)
        por_sigla = {r["sigla"]: r for r in result}
        self.assertEqual(len(result), 2)
        self.assertEqual(por_sigla["ZUR"]["area"], 5.0)
        self.assertIn("MULTIPOLYGON", por_sigla["ZUR"]["polygon_wkt"])
        self.assertNotIn("_geom_obj", por_sigla["ZUR"])


class ApaSemUnidadeTests(SimpleTestCase):
    def _sql(self, model):
        from analysis.services.analyze_coordinates.overlap.overlap_service import OverlapService

        service = OverlapService.__new__(OverlapService)
        return str(service._layer_queryset(model).query)

    def test_apa_sem_unidade_nao_entra_na_sobreposicao(self):
        from environmental_layers.models import EnvironmentalProtectionArea

        sql = self._sql(EnvironmentalProtectionArea)
        self.assertIn("NOT", sql)
        self.assertIn("sem unidade", sql)

    def test_uc_sem_unidade_nao_entra_na_sobreposicao(self):
        from naturatins.models import ConservationUnits

        sql = self._sql(ConservationUnits)
        self.assertIn("NOT", sql)
        self.assertIn("sem unidade", sql)

    def test_outras_camadas_nao_sao_filtradas(self):
        from environmental_layers.models import ZoningArea

        self.assertNotIn("sem unidade", self._sql(ZoningArea))
