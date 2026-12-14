from django.contrib.gis.geos import GEOSGeometry
from django.contrib.gis.db.models.functions import Intersection
from django.db.models import F, Q
from car_system.models import SicarRecord
from environmental_layers.models import EnvironmentalProtectionArea
from kernel.service.utm import area_m2, utm_srid_for
from naturatins.models import ConservationUnits

MIN_INTER_AREA_HA = 0.001  # Descartar intersecções muito pequenas
SICAR_FULL_OVERLAP_THRESHOLD = 98  # Descartar quando cobre ≥98% do polígono do SICAR

# Registros que existem na camada mas não são sobreposição: nas bases de APAs
# e de Unidades de Conservação, os polígonos "sem unidade" são o resto do
# estado fora de qualquer unidade (antes, toda área do Tocantins aparecia
# "dentro de área protegida — sem unidade").
NOT_AN_OVERLAP = {
    EnvironmentalProtectionArea: Q(unit_name__iexact="sem unidade") | Q(class_group__iexact="sem unidade"),
    ConservationUnits: Q(unit__iexact="sem unidade"),
}


class OverlapService:
    """
    Service responsible for checking overlaps between a geographic target
    (CAR or external polygon) and environmental layers stored in the database.
    Uses precomputed fields (area_m2, area_ha) for maximum efficiency.
    """

    def __init__(self, target):
        """
        target: Instance of GeometryTarget (universal geometry handler)
        """
        self.target = target
        self.target_geom = target.geometry
        self.target_area_m2 = target.area_m2
        self.target_area_ha = target.area_ha

        if self.target_geom is None:
            raise ValueError("The provided geometry is invalid.")
        # Sobreposições medidas no fuso UTM do imóvel analisado (ver kernel/service/utm.py).
        self.utm_srid = getattr(target, "utm_srid", None) or utm_srid_for(self.target_geom)

    # -----------------------------------------------------------
    # Query helpers
    # -----------------------------------------------------------
    def get_intersecting(self, layer_model):
        """
        Retorna um queryset de objetos da camada com interseção em relação ao alvo.
        Usa o campo `usable_geometry` para operações espaciais eficientes.
        """
        return self._layer_queryset(layer_model).filter(usable_geometry__intersects=self.target_geom)

    def _layer_queryset(self, layer_model):
        qs = layer_model.objects.all()
        excluded = NOT_AN_OVERLAP.get(layer_model)
        return qs.exclude(excluded) if excluded is not None else qs

    def _get_layer_area_m2(self, obj, fallback_geom=None):
        """
        Obtém a área da geometria da camada em m², priorizando campos pré-computados.
        Ordem de preferência: `area_m2` > `area_ha` > geometria transformada para UTM.
        """
        if getattr(obj, "area_m2", None):
            return obj.area_m2
        if getattr(obj, "area_ha", None):
            return obj.area_ha * 10000
        geom = getattr(obj, "usable_geometry", None) or fallback_geom
        if geom is None:
            return None
        try:
            return area_m2(geom, self.utm_srid)
        except Exception:
            return None

    def _compute_percent_overlap_layer(self, inter_area_m2, layer_area_m2):
        """
        Calcula o percentual de cobertura da intersecção sobre a área da camada.
        """
        if layer_area_m2 and layer_area_m2 > 0:
            return (inter_area_m2 / layer_area_m2) * 100
        return 0

    def _compute_percent_overlap_target(self, inter_area_m2):
        """
        Calcula o percentual de cobertura da intersecção sobre a área do alvo.
        """
        if self.target_area_m2 > 0:
            return (inter_area_m2 / self.target_area_m2) * 100
        return 0

    def _is_target_itself(self, obj):
        """O próprio registro analisado (ex.: a parcela do SIGEF cruzada com a
        camada do SIGEF) não é sobreposição."""
        record = getattr(self.target, "self_record", None)
        return record is not None and type(obj) is type(record) and obj.pk == record.pk

    def _should_discard(self, layer_model, inter_area_ha, percent_overlap_layer):
        """
        Aplica regras de descarte:
        - Intersecções muito pequenas
        - Para SICAR, descarta quando a intersecção cobre ≥98% do polígono do SICAR
        """
        if inter_area_ha < MIN_INTER_AREA_HA:
            return True
        if layer_model is SicarRecord and percent_overlap_layer >= SICAR_FULL_OVERLAP_THRESHOLD:
            return True
        return False

    # -----------------------------------------------------------
    # Compute intersections
    # -----------------------------------------------------------
    def compute_intersections(self, layer_model):
        """
        Calcula intersecções entre o alvo e uma camada.
        1) Usa `usable_geometry` com Intersection (PostGIS)
        2) Fallback para `geometry` em texto só nos registros sem `usable_geometry`
        """
        return (
            self._compute_with_usable_geometry(layer_model)
            + self._compute_with_fallback_geometry(layer_model)
        )

    def _build_result_row(self, obj, inter, layer_model, fallback_geom=None):
        """
        Constrói o dicionário de saída para uma intersecção válida.
        Inclui métricas de área e percentuais de cobertura.
        """
        if self._is_target_itself(obj):
            return None
        inter_area_m2 = area_m2(inter, self.utm_srid)
        inter_area_ha = inter_area_m2 / 10000

        layer_area_m2 = self._get_layer_area_m2(obj, fallback_geom=fallback_geom)
        percent_overlap_layer = self._compute_percent_overlap_layer(inter_area_m2, layer_area_m2)

        if self._should_discard(layer_model, inter_area_ha, percent_overlap_layer):
            return None

        percent_overlap_target = self._compute_percent_overlap_target(inter_area_m2)

        return {
            "id": obj.id,
            "instance": obj,
            "intersection_area_m2": inter_area_m2,
            "intersection_area_ha": inter_area_ha,
            "percent_overlap": percent_overlap_target,
            "percent_overlap_layer": percent_overlap_layer,
            "layer_area_ha": getattr(obj, "area_ha", None),
            "target_area_ha": self.target_area_ha,
            "intersection_geom": inter,
        }

    def _compute_with_usable_geometry(self, layer_model):
        """
        Caminho principal: usa `usable_geometry` e a função `Intersection` para
        calcular intersecções diretamente via banco (PostGIS).
        """
        qs = (
            self._layer_queryset(layer_model)
            .filter(usable_geometry__intersects=self.target_geom)
            .annotate(intersection=Intersection(F("usable_geometry"), self.target_geom))
        )

        results = []
        for obj in qs:
            inter = obj.intersection
            if inter.empty:
                continue
            row = self._build_result_row(obj, inter, layer_model)
            if row:
                results.append(row)
        return results

    def _compute_with_fallback_geometry(self, layer_model):
        """
        Caminho de fallback: para os registros sem `usable_geometry`, utiliza
        `geometry` em texto, normaliza SRID e calcula intersecção no app.

        Antes rodava sobre a camada inteira sempre que o caminho principal não
        achava nada (o caso comum): com os 91 mil embargos do IBAMA isso
        convertia todos os polígonos no Python a cada análise (minutos).
        Registros sem geometria no arquivo de origem são gravados como "None".
        """
        results = []
        qs = (
            self._layer_queryset(layer_model)
            .filter(usable_geometry__isnull=True)
            .exclude(geometry__isnull=True)
            .exclude(geometry__in=('', 'None'))
        )
        for obj in qs:
            try:
                geom = GEOSGeometry(getattr(obj, "geometry"), srid=4674)
            except Exception:
                continue
            if not geom.valid:
                try:
                    geom = geom.buffer(0)
                except Exception:
                    continue
            inter = geom.intersection(self.target_geom)
            if inter.empty:
                continue
            try:
                _ = inter.transform(self.utm_srid, clone=True)
            except Exception:
                continue
            row = self._build_result_row(obj, inter, layer_model, fallback_geom=geom)
            if row:
                results.append(row)
        return results

    # -----------------------------------------------------------
    # Compute intersections across multiple layers
    # -----------------------------------------------------------
    def compute_all_layers(self, layers):
        """
        Executa a análise de intersecção para todas as camadas fornecidas.
        Retorna um dicionário com os resultados por camada.
        """
        results = {}

        for layer in layers:
            name = layer.__name__
            intersec = self.compute_intersections(layer)

            if intersec:
                results[name] = intersec

        return results
