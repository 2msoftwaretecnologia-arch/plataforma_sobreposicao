from django.contrib.gis.geos import GEOSGeometry
from kernel.service.utm import area_m2 as utm_area_m2


class GeometryProcessingService:
    """
    Service responsible for:

    1) Converting WKT → GEOSGeometry (SRID 4674)
    2) Fixing incorrect SRID values
    3) Calculating area in m² and ha in the polygon's own UTM zone
    """

    def __init__(self, model):
        """
        :param model: Django Model containing:
            - geometry (TextField com WKT)
            - usable_geometry (GeometryField SRID=4674)
            - area_m2 (FloatField)
            - area_ha (FloatField)
        """
        self.model = model

    # ============================================================
    # 1) CONVERT WKT → GEOSGeometry
    # ============================================================
    def convert_wkt_to_geometry(self, batch_size=500):
        """
        Reads WKT from geometry field and converts it into a
        GEOSGeometry MultiPolygon with SRID=4674.
        """
        queryset = self.model.objects.filter(
            geometry__isnull=False,
            usable_geometry__isnull=True
        )

        count = 0
        pending = []
        for obj in queryset.iterator(chunk_size=batch_size):
            try:
                geom = GEOSGeometry(obj.geometry, srid=4674)

                if not geom.valid:
                    geom = geom.buffer(0)

                obj.usable_geometry = geom
                pending.append(obj)
                count += 1
            except Exception:
                continue

            if len(pending) >= batch_size:
                self.model.objects.bulk_update(pending, ["usable_geometry"], batch_size=batch_size)
                pending = []

        if pending:
            self.model.objects.bulk_update(pending, ["usable_geometry"], batch_size=batch_size)

        return count

    # ============================================================
    # 2) FIX WRONG SRID
    # ============================================================
    def fix_srid(self, batch_size=500):
        """
        Ensures usable_geometry always has SRID 4674.
        """
        queryset = self.model.objects.exclude(
            usable_geometry__isnull=True
        ).exclude(
            usable_geometry__srid=4674
        )

        count = 0
        pending = []
        for obj in queryset.iterator(chunk_size=batch_size):
            try:
                obj.usable_geometry.srid = 4674
                pending.append(obj)
                count += 1
            except Exception:
                continue

            if len(pending) >= batch_size:
                self.model.objects.bulk_update(pending, ["usable_geometry"], batch_size=batch_size)
                pending = []

        if pending:
            self.model.objects.bulk_update(pending, ["usable_geometry"], batch_size=batch_size)

        return count

    # ============================================================
    # 3) CALCULATE AREAS IN THE POLYGON'S OWN UTM ZONE (kernel/service/utm.py)
    # ============================================================
    def calculate_fixed_areas(self, batch_size=500):
        """
        Calculates fixed areas in m² and hectares using
        the SIRGAS 2000 UTM zone of each polygon (kernel/service/utm.py).
        """
        queryset = self.model.objects.exclude(usable_geometry__isnull=True)

        count = 0
        pending = []
        for obj in queryset.iterator(chunk_size=batch_size):
            try:
                area = utm_area_m2(obj.usable_geometry)

                obj.area_m2 = area
                obj.area_ha = area / 10000
                pending.append(obj)
                count += 1
            except Exception:
                continue

            if len(pending) >= batch_size:
                self.model.objects.bulk_update(pending, ["area_m2", "area_ha"], batch_size=batch_size)
                pending = []

        if pending:
            self.model.objects.bulk_update(pending, ["area_m2", "area_ha"], batch_size=batch_size)

        return count

    # ============================================================
    # 4) ORCHESTRATOR
    # ============================================================
    def process_all(self):
        """
        Runs the entire processing pipeline.
        """
        results = {
            "wkt_converted": self.convert_wkt_to_geometry(),
            "srid_fixed": self.fix_srid(),
            "areas_calculated": self.calculate_fixed_areas(),
        }

        return results

    # ============================================================
    # 5) PROCESSAR OBJETO ÚNICO
    # ============================================================
    def process_instance(self, obj):
        """
        Processa um único objeto:
        - Converte WKT (field `geometry`) para GEOSGeometry com SRID 4674
        - Corrige SRID se necessário
        - Calcula área fixa (m² e ha) no fuso UTM do próprio polígono
        """
        try:
            if not getattr(obj, "geometry", None):
                return False

            geom = GEOSGeometry(obj.geometry, srid=4674)
            if not geom.valid:
                geom = geom.buffer(0)

            geom.srid = 4674

            area_m2 = utm_area_m2(geom)
            area_ha = area_m2 / 10000

            obj.usable_geometry = geom
            obj.area_m2 = area_m2
            obj.area_ha = area_ha
            obj.save(update_fields=["usable_geometry", "area_m2", "area_ha"])
            return True
        except Exception:
            return False
