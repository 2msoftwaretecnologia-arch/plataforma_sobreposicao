from unittest.mock import Mock, patch

import requests
from django.contrib.gis.geos import Point, Polygon
from django.test import SimpleTestCase, override_settings

from car_system.services import sicar_wfs

FEATURE = {
    "type": "Feature",
    "geometry": {
        "type": "MultiPolygon",
        "coordinates": [[[[-48.94, -7.13], [-48.93, -7.13], [-48.93, -7.14], [-48.94, -7.14], [-48.94, -7.13]]]],
    },
    "properties": {
        "cod_imovel": "TO-1718865-95FEC5ADA67946559A1EDEE4A7A79A9A",
        "status_imovel": "AT",
        "dat_criacao": "2026-06-12T15:44:25.359Z",
        "data_atualizacao": None,
    },
}

WFS_SETTINGS = dict(
    SICAR_WFS_ENABLED=True,
    SICAR_WFS_URL="https://wfs.test/wfs",
    SICAR_WFS_UFS=["TO", "MA", "PI", "BA"],
    SICAR_FOCUS_UFS=["TO", "MA", "PI", "BA"],
    SICAR_WFS_TIMEOUT=5,
)


def _response(features):
    resp = Mock()
    resp.raise_for_status = Mock()
    resp.json = Mock(return_value={"features": features})
    return resp


@override_settings(**WFS_SETTINGS)
class SicarWfsTests(SimpleTestCase):
    def test_ufs_for_extent(self):
        self.assertIn("TO", sicar_wfs.ufs_for_extent((-48.5, -10.3, -48.3, -10.1)))  # Palmas
        self.assertNotIn("BA", sicar_wfs.ufs_for_extent((-48.5, -10.3, -48.3, -10.1)))
        self.assertIn("BA", sicar_wfs.ufs_for_extent((-45.8, -12.2, -45.7, -12.1)))  # LEM
        self.assertEqual(sicar_wfs.ufs_for_extent((-46.7, -23.6, -46.6, -23.5)), [])  # São Paulo

    @override_settings(SICAR_WFS_UFS=["BA"])
    def test_ufs_for_extent_respeita_configuracao(self):
        self.assertEqual(sicar_wfs.ufs_for_extent((-48.5, -10.3, -48.3, -10.1)), [])  # Palmas

    def test_ufs_for_extent_usa_o_contorno_real(self):
        # Carolina (MA), na divisa com o TO pelo rio Tocantins: os dois.
        self.assertEqual(sicar_wfs.ufs_for_extent((-47.50, -7.36, -47.42, -7.30)), ["TO", "MA"])
        # Oeste do TO: dentro do retângulo do MA/PA, mas longe do contorno do MA.
        self.assertEqual(sicar_wfs.ufs_for_extent((-49.2, -8.6, -49.1, -8.5)), ["TO"])

    def test_focus_bounds_cobre_o_matopiba(self):
        (south, west), (north, east) = sicar_wfs.focus_bounds()
        self.assertLess(south, -18)  # sul da BA
        self.assertLess(west, -50.5)  # oeste do TO
        self.assertGreater(north, -1.5)  # norte do MA
        self.assertGreater(east, -38)  # leste da BA

    @override_settings(SICAR_FOCUS_UFS=[])
    def test_focus_bounds_sem_regiao_e_o_brasil_todo(self):
        (south, west), (north, east) = sicar_wfs.focus_bounds()
        self.assertLess(south, -33)  # Chuí (RS)
        self.assertLess(west, -73)  # Acre
        self.assertGreater(north, 5)  # Roraima
        self.assertGreater(east, -35)  # litoral do Nordeste

    def test_uf_extent(self):
        xmin, ymin, xmax, ymax = sicar_wfs.uf_extent("TO")
        self.assertAlmostEqual(xmin, -50.74, delta=0.1)
        self.assertAlmostEqual(ymax, -5.17, delta=0.1)
        self.assertIsNone(sicar_wfs.uf_extent("XX"))

    def test_build_record(self):
        record = sicar_wfs.build_record(FEATURE)
        self.assertEqual(record.car_number, FEATURE["properties"]["cod_imovel"])
        self.assertEqual(record.status, "AT")
        self.assertEqual(str(record.last_update), "2026-06-12")  # sem atualização: data de criação
        self.assertEqual(record.usable_geometry.srid, 4674)
        self.assertGreater(record.area_ha, 100)  # ~0,01° x 0,01° ≈ 120 ha
        self.assertEqual(record.source, sicar_wfs.SOURCE)

    def test_build_record_sem_geometria(self):
        self.assertIsNone(sicar_wfs.build_record({**FEATURE, "geometry": None}))

    def test_fetch_car_number_valida_formato_antes_de_consultar(self):
        session = Mock()
        self.assertEqual(sicar_wfs.fetch_car_number("TO-1718865-X' OR '1'='1", session), [])
        self.assertEqual(sicar_wfs.fetch_car_number("SP-3550308-ABC", session), [])  # UF fora da lista
        session.get.assert_not_called()

    def test_fetch_car_number(self):
        session = Mock()
        session.get.return_value = _response([FEATURE])
        car = FEATURE["properties"]["cod_imovel"]
        self.assertEqual(sicar_wfs.fetch_car_number(car.lower(), session), [FEATURE])
        params = session.get.call_args.kwargs["params"]
        self.assertEqual(params["typeNames"], "sicar:sicar_imoveis_to")
        self.assertEqual(params["CQL_FILTER"], f"cod_imovel='{car}'")

    def test_fetch_extent_pagina(self):
        session = Mock()
        session.get.side_effect = [_response([FEATURE] * sicar_wfs.PAGE_SIZE), _response([FEATURE])]
        features, complete = sicar_wfs.fetch_extent("BA", (-45.1, -12.2, -45.0, -12.1), session)
        self.assertEqual(len(features), sicar_wfs.PAGE_SIZE + 1)
        self.assertTrue(complete)
        first = session.get.call_args_list[0].kwargs["params"]
        self.assertEqual(first["bbox"], "-45.1,-12.2,-45.0,-12.1,EPSG:4674")
        self.assertEqual(first["sortBy"], "cod_imovel")
        self.assertEqual(session.get.call_args_list[1].kwargs["params"]["startIndex"], sicar_wfs.PAGE_SIZE)

    @patch.object(sicar_wfs, "MAX_FEATURES_PER_UF", 10000)
    def test_fetch_extent_area_grande_para_no_limite(self):
        session = Mock()
        session.get.return_value = _response([FEATURE] * sicar_wfs.PAGE_SIZE)
        features, complete = sicar_wfs.fetch_extent("BA", (-46, -13, -44, -11), session)
        self.assertFalse(complete)
        self.assertEqual(session.get.call_count, 2)

    @patch.object(sicar_wfs, "save_features", return_value=1)
    @patch.object(sicar_wfs, "fetch_extent")
    def test_sync_geometry_falha_vira_aviso(self, fetch_extent, save_features):
        def fake(uf, extent):
            if uf == "TO":
                return [FEATURE], True
            raise requests.ConnectionError("fora do ar")
        fetch_extent.side_effect = fake
        geom = Polygon.from_bbox((-47.50, -7.36, -47.42, -7.30))  # divisa TO/MA
        geom.srid = 4674
        result = sicar_wfs.sync_geometry(geom)
        self.assertIn("TO", result.ufs_ok)
        self.assertIn("MA", result.ufs_failed)
        self.assertIn("MA", result.warning)
        save_features.assert_called_once_with([FEATURE])

    @patch.object(sicar_wfs, "save_features", return_value=0)
    @patch.object(sicar_wfs, "fetch_extent", return_value=([], True))
    def test_sync_geometry_ponto_vira_retangulo(self, fetch_extent, save_features):
        result = sicar_wfs.sync_geometry(Point(-48.3, -10.2, srid=4674))
        self.assertIsNone(result.warning)
        xmin, ymin, xmax, ymax = fetch_extent.call_args.args[1]
        self.assertLess(xmin, xmax)
        self.assertLess(ymin, ymax)

    @override_settings(SICAR_WFS_ENABLED=False)
    @patch.object(sicar_wfs, "fetch_extent")
    def test_desligado_nao_consulta(self, fetch_extent):
        sicar_wfs.sync_geometry(Point(-48.3, -10.2, srid=4674))
        self.assertFalse(sicar_wfs.sync_car_number(FEATURE["properties"]["cod_imovel"]))
        fetch_extent.assert_not_called()

    @patch.object(sicar_wfs, "fetch_car_number", side_effect=requests.Timeout("lento"))
    def test_sync_car_number_falha_segue_com_o_banco(self, _):
        self.assertFalse(sicar_wfs.sync_car_number(FEATURE["properties"]["cod_imovel"]))


def _png(color, size=4):
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGBA", (size, size), color).save(buf, "PNG")
    return buf.getvalue()


@override_settings(**WFS_SETTINGS)
class SicarWmsTests(SimpleTestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()

    def test_ufs_do_wms_nao_incluem_o_tocantins(self):
        from car_system.services import sicar_wms
        self.assertEqual(sicar_wms.wms_ufs(), ["MA", "PI", "BA"])

    def test_ufs_for_tile(self):
        from car_system.services import sicar_wms
        # z12 na região de LEM (BA) e em São Paulo.
        self.assertIn("BA", sicar_wms.ufs_for_tile(12, 1526, 2186))
        self.assertEqual(sicar_wms.ufs_for_tile(12, 1520, 2322), [])

    def test_recolor(self):
        from car_system.services import sicar_wms
        import numpy as np
        out = np.asarray(sicar_wms.recolor(_png((0, 0, 0, 255))))
        self.assertEqual(tuple(out[0, 0]), (*sicar_wms.LINE_RGB, 255))  # contorno
        out = np.asarray(sicar_wms.recolor(_png((170, 170, 170, 255))))
        self.assertEqual(out[0, 0, 3], sicar_wms.FILL_ALPHA)  # preenchimento: véu
        out = np.asarray(sicar_wms.recolor(_png((0, 0, 0, 0))))
        self.assertEqual(out[0, 0, 3], 0)  # vazio continua vazio

    def test_tile_fora_das_ufs_nao_consulta(self):
        from car_system.services import sicar_wms
        with patch.object(sicar_wms, "_fetch_png") as fetch:
            self.assertIsNone(sicar_wms.car_wms_tile(12, 1520, 2322))
            fetch.assert_not_called()

    def test_tile_usa_cache_e_falha_vira_erro(self):
        from car_system.services import sicar_wms
        with patch.object(sicar_wms, "_fetch_png", return_value=_png((0, 0, 0, 255))) as fetch:
            first = sicar_wms.car_wms_tile(12, 1526, 2186)
            self.assertTrue(first.startswith(b"\x89PNG"))
            self.assertEqual(sicar_wms.car_wms_tile(12, 1526, 2186), first)
            calls = fetch.call_count
            sicar_wms.car_wms_tile(12, 1526, 2186)
            self.assertEqual(fetch.call_count, calls)
        with patch.object(sicar_wms, "_fetch_png", side_effect=requests.ConnectionError()):
            with self.assertRaises(sicar_wms.CarWmsError):
                sicar_wms.car_wms_tile(11, 763, 1093)
