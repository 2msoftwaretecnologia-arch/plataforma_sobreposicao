from django.contrib.gis.geos import GEOSGeometry

from kernel.service.utm import area_m2, utm_srid_for


class GeometryTarget:

    def __init__(self, geometry: GEOSGeometry):
        self.geometry = geometry
        # Fuso UTM do imóvel: a área dele e as das sobreposições são medidas
        # no mesmo fuso, para os percentuais baterem.
        self.utm_srid = utm_srid_for(geometry)
        self.area_m2, self.area_ha = self._compute_area(geometry)
        # Registro de onde a geometria veio (CAR, parcela do SIGEF...): ele
        # não deve aparecer como sobreposição de si mesmo na própria camada.
        self.self_record = None

    def _compute_area(self, geom):
        value = area_m2(geom, self.utm_srid)
        return value, value / 10000
