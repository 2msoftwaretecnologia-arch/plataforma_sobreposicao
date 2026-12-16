from django.contrib import admin
from leaflet.admin import LeafletGeoAdmin

from .models import (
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


@admin.register(StateEmbargo)
class StateEmbargoAdmin(LeafletGeoAdmin):
    list_display = ('uf', 'agency', 'term_number', 'embargo_date', 'municipality', 'situation')
    search_fields = ('term_number', 'process_number', 'municipality')
    list_filter = ('uf', 'source')
    readonly_fields = ('area_m2', 'area_ha')


@admin.register(StateSuppressionAuthorization)
class StateSuppressionAuthorizationAdmin(LeafletGeoAdmin):
    list_display = ('uf', 'agency', 'authorization_type', 'number', 'issue_date', 'expiry_date', 'authorized_area_ha')
    search_fields = ('number', 'process_number', 'car_number', 'municipality')
    list_filter = ('uf', 'source')
    readonly_fields = ('area_m2', 'area_ha')


@admin.register(StateConservationUnit)
class StateConservationUnitAdmin(LeafletGeoAdmin):
    list_display = ('uf', 'name', 'category', 'group', 'agency')
    search_fields = ('name',)
    list_filter = ('uf',)
    readonly_fields = ('area_m2', 'area_ha')


@admin.register(StateDeforestationAlert)
class StateDeforestationAlertAdmin(LeafletGeoAdmin):
    list_display = ('uf', 'agency', 'alert_id', 'alert_class', 'detection_date', 'alert_area_ha')
    search_fields = ('alert_id', 'municipality')
    list_filter = ('uf', 'alert_class')
    readonly_fields = ('area_m2', 'area_ha')


@admin.register(IcmbioEmbargo)
class IcmbioEmbargoAdmin(LeafletGeoAdmin):
    list_display = ('uf', 'term_number', 'embargo_date', 'municipality', 'conservation_unit', 'situation')
    search_fields = ('term_number', 'infraction_notice', 'process_number', 'municipality', 'conservation_unit')
    list_filter = ('uf',)
    readonly_fields = ('area_m2', 'area_ha')


@admin.register(NationalConservationUnit)
class NationalConservationUnitAdmin(LeafletGeoAdmin):
    list_display = ('name', 'category', 'sphere', 'ufs', 'managing_agency')
    search_fields = ('name', 'cnuc_code')
    list_filter = ('sphere', 'group')
    readonly_fields = ('area_m2', 'area_ha')


@admin.register(PublicForest)
class PublicForestAdmin(LeafletGeoAdmin):
    list_display = ('uf', 'code', 'legend', 'category', 'government', 'municipality')
    search_fields = ('code', 'name', 'municipality')
    list_filter = ('uf', 'legend', 'government')
    readonly_fields = ('area_m2', 'area_ha')


@admin.register(MiningProcess)
class MiningProcessAdmin(LeafletGeoAdmin):
    list_display = ('process', 'phase', 'substance', 'uf', 'source')
    search_fields = ('process', 'substance')
    list_filter = ('uf', 'phase')
    readonly_fields = ('area_m2', 'area_ha')


@admin.register(Cave)
class CaveAdmin(LeafletGeoAdmin):
    list_display = ('canie_number', 'name', 'municipality', 'uf', 'validation')
    search_fields = ('canie_number', 'name', 'municipality')
    list_filter = ('uf', 'validation')
    readonly_fields = ('area_m2', 'area_ha')
