from django.contrib.gis.geos import Polygon
from django.test import SimpleTestCase
from pyproj import Geod

from kernel.service.utm import area_m2, utm_srid_for, utm_zone

GEOD = Geod(ellps="GRS80")  # elipsoide do SIRGAS 2000


def _box(lon, lat, size=0.01):
    geom = Polygon.from_bbox((lon, lat, lon + size, lat + size))
    geom.srid = 4674
    return geom


def _geodesic_area(geom):
    lons, lats = zip(*geom.coords[0])
    return abs(GEOD.polygon_area_perimeter(lons, lats)[0])


class UtmAreaTests(SimpleTestCase):
    PLACES = {
        "Palmas (TO)": (-48.33, -10.18, 22),
        "LEM (BA)": (-45.79, -12.09, 23),
        "Teresina (PI)": (-42.80, -5.09, 23),
        "Recife (PE)": (-34.90, -8.05, 25),
        "Rio Branco (AC)": (-67.81, -9.97, 19),
        "Porto Alegre (RS)": (-51.23, -30.03, 22),
        "Boa Vista (RR, hemisfério norte)": (-60.67, 2.82, 20),
    }

    def test_fuso_pela_longitude(self):
        for name, (lon, lat, zone) in self.PLACES.items():
            with self.subTest(name):
                self.assertEqual(utm_zone(lon), zone)
                self.assertEqual(utm_srid_for(_box(lon, lat)), 31960 + zone)

    def test_fuso_limitado_ao_brasil(self):
        self.assertEqual(utm_zone(-80), 18)
        self.assertEqual(utm_zone(-20), 25)

    def test_area_bate_com_a_geodesica_em_todo_o_pais(self):
        for name, (lon, lat, _) in self.PLACES.items():
            with self.subTest(name):
                geom = _box(lon, lat)
                self.assertAlmostEqual(area_m2(geom) / _geodesic_area(geom), 1, delta=0.002)

    def test_fuso_fixo_do_tocantins_errava_longe_dele(self):
        # O que a plataforma fazia antes (sempre 22S) no litoral de Pernambuco.
        geom = _box(-34.90, -8.05)
        self.assertGreater(area_m2(geom, 31982) / _geodesic_area(geom), 1.05)
