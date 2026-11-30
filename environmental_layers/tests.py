from django.test import SimpleTestCase

from environmental_layers.constants import PHYTOECOLOGY_PERCENTAGE
from environmental_layers.tasks.phytoecology_importer import (
    CERRADO,
    FLORESTA,
    MASSA_DAGUA,
    SUL_PARALELO_13,
    reserve_class,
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
