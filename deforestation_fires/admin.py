from django.contrib import admin
from .models import DeforestationMapbiomas, Embargoes , Prodes
# Register your models here.
from leaflet.admin import LeafletGeoAdmin



class DeforestationMapbiomasAdmin(LeafletGeoAdmin):   
    list_display = ('alert_code', 'detection_year', 'source', 'area_ha')
    search_fields = ('alert_code',)
    
    fieldsets = (
        (None, {
            'fields': ('alert_code', 'detection_year', 'source', 'geometry')
        }),
        (None, {
            'fields': ('usable_geometry', 'area_m2', 'area_ha')
        }),
    )
    
    readonly_fields = (
            'area_m2',
            'area_ha',
        )
    
admin.site.register(DeforestationMapbiomas, DeforestationMapbiomasAdmin)

class EmbargoesAdmin(LeafletGeoAdmin):   
    list_display = ('property_name', 'nome_embargado', 'process_number', 'embargoe_date', 'area_ha')
    search_fields = ('property_name', 'nome_embargado', 'process_number', 'cpf_cnpj_embargado')
    
    fieldsets = (
        (None, {
            'fields': (
                'property_name', 
                'nome_embargado', 
                'cpf_cnpj_embargado', 
                'process_number', 
                'type_area', 
                'number_infraction_act', 
                'control_unity', 
                'act_description', 
                'infraction_description', 
                'embargoe_date', 
                'priting_date', 
                'geometry'
            )
        }),
        (None, {
            'fields': ('usable_geometry', 'area_m2', 'area_ha')
        }),
    )
    
    readonly_fields = (
            'area_m2',
            'area_ha',
        )
    
admin.site.register(Embargoes, EmbargoesAdmin)

class ProdesAdmin(LeafletGeoAdmin):   
    list_display = ('identification', 'image_date', 'year', 'satelite')
    search_fields = ('identification', 'image_date', 'year', 'satelite')
    
    fieldsets = (
        (None, {
            'fields': ('identification', 'image_date', 'year', 'satelite', 'geometry')
        }),
        (None, {
            'fields': ('usable_geometry', 'area_m2', 'area_ha')
        }),
    )
    
    readonly_fields = (
            'area_m2',
            'area_ha',
        )
    
admin.site.register(Prodes, ProdesAdmin)

# --- Painel de Desmatamento do MPTO (bases vindas da API do ArcGIS) ---
from .models import (  # noqa: E402
    MptoAuthorizedDeforestation,
    MptoDeforestationClassification,
    MptoPropertyAlertHistory,
    MptoRealTimeAlert,
)


@admin.register(MptoAuthorizedDeforestation)
class MptoAuthorizedDeforestationAdmin(LeafletGeoAdmin):
    list_display = ('aef_number', 'property_name', 'holder_name', 'municipality', 'year', 'authorized_area_ha')
    search_fields = ('aef_number', 'property_name', 'holder_name', 'car_number', 'process_number')
    list_filter = ('year',)
    readonly_fields = ('area_m2', 'area_ha')


@admin.register(MptoRealTimeAlert)
class MptoRealTimeAlertAdmin(LeafletGeoAdmin):
    list_display = ('alert_id', 'alert_type', 'municipality', 'image_after_date', 'alert_area_ha')
    search_fields = ('alert_id', 'municipality')
    readonly_fields = ('area_m2', 'area_ha')


@admin.register(MptoDeforestationClassification)
class MptoDeforestationClassificationAdmin(LeafletGeoAdmin):
    list_display = ('property_name', 'car_number', 'municipality', 'period', 'category', 'legal_ha', 'illegal_ha')
    search_fields = ('property_name', 'car_number', 'federal_car')
    list_filter = ('period', 'category')
    readonly_fields = ('area_m2', 'area_ha')


@admin.register(MptoPropertyAlertHistory)
class MptoPropertyAlertHistoryAdmin(LeafletGeoAdmin):
    list_display = ('property_name', 'car_number', 'municipality', 'alert_count', 'total_alert_ha')
    search_fields = ('property_name', 'car_number', 'federal_car')
    readonly_fields = ('area_m2', 'area_ha')
