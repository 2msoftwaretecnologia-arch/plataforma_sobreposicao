from django.contrib import admin
from leaflet.admin import LeafletGeoAdmin

from .models import (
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
