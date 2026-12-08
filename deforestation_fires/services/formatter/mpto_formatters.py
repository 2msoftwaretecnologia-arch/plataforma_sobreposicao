"""Formatters das bases do Painel de Desmatamento do MPTO (ver
`deforestation_fires/tasks/mpto_importers.py`).

Evitar a chave "status" no resultado: o template da análise usa
`area.status` para reconhecer itens do SICAR."""
from kernel.service.abstract.base_formatter import BaseFormatter


def _ha(value):
    if value is None:
        return "-"
    return f"{value:,.2f} ha".replace(",", "X").replace(".", ",").replace("X", ".")


def _join(*parts):
    return " — ".join(p for p in parts if p)


def _geometry(intersec):
    return {
        "area": intersec["intersection_area_ha"],
        "polygon_wkt": intersec["intersection_geom"].wkt,
        "polygon_geojson": intersec["intersection_geom"].geojson,
    }


class MptoAuthorizedDeforestationFormatter(BaseFormatter):
    def format(self, model_obj, intersec):
        o = model_obj
        periodo = f"{o.month}/{o.year}" if o.month and o.year else o.year
        item_info = _join(
            f"AEF nº {o.aef_number}" + (f" ({periodo})" if periodo else ""),
            o.property_name,
            f"titular: {o.holder_name}" if o.holder_name else "",
            f"{_ha(o.authorized_area_ha)} autorizados" if o.authorized_area_ha else "",
            f"validade: {o.validity}" if o.validity else "",
        )
        return {
            **_geometry(intersec),
            "item_info": item_info,
            "numero_aef": o.aef_number,
            "processo": o.process_number,
            "titular": o.holder_name,
            "imovel": o.property_name,
            "numero_car": o.car_number,
            "municipio": o.municipality,
            "ano": o.year,
            "area_autorizada_ha": o.authorized_area_ha,
            "validade": o.validity,
        }


class MptoRealTimeAlertFormatter(BaseFormatter):
    def format(self, model_obj, intersec):
        o = model_obj
        imagens = ""
        if o.image_before_date and o.image_after_date:
            imagens = f"imagens de {o.image_before_date} e {o.image_after_date}"
        item_info = _join(
            f"Alerta {o.alert_id}",
            o.alert_type,
            imagens,
            f"alerta com {_ha(o.alert_area_ha)}" if o.alert_area_ha else "",
            o.municipality,
        )
        return {
            **_geometry(intersec),
            "item_info": item_info,
            "alerta": o.alert_id,
            "tipo": o.alert_type,
            "data_antes": o.image_before_date,
            "data_depois": o.image_after_date,
            # Ano da imagem que mostrou o desmatamento (usado no semáforo do relatório).
            "ano_alerta": (o.image_after_date or "")[-4:],
            "municipio": o.municipality,
            "area_alerta_ha": o.alert_area_ha,
        }


class MptoDeforestationClassificationFormatter(BaseFormatter):
    def format(self, model_obj, intersec):
        o = model_obj
        item_info = _join(
            o.property_name or "Imóvel sem nome",
            f"CAR {o.car_number}" if o.car_number else "",
            f"{o.period}: {o.category}" if o.period else o.category,
            f"desmatamento legal {_ha(o.legal_ha)}, ilegal {_ha(o.illegal_ha)}",
        )
        return {
            **_geometry(intersec),
            "item_info": item_info,
            "imovel": o.property_name,
            "numero_car": o.car_number,
            "car_federal": o.federal_car,
            "municipio": o.municipality,
            "periodo": o.period,
            "categoria": o.category,
            "desmatamento_legal_ha": o.legal_ha,
            "desmatamento_ilegal_ha": o.illegal_ha,
            "data_referencia": o.reference_date,
        }


class MptoPropertyAlertHistoryFormatter(BaseFormatter):
    def format(self, model_obj, intersec):
        o = model_obj
        qtd = ""
        if o.alert_count:
            qtd = f"{o.alert_count} alerta{'s' if o.alert_count != 1 else ''}, {_ha(o.total_alert_ha)}"
        item_info = _join(
            o.property_name or "Imóvel sem nome",
            f"CAR {o.car_number}" if o.car_number else "",
            qtd,
            f"por ano: {o.alerts_by_year}" if o.alerts_by_year else "",
        )
        return {
            **_geometry(intersec),
            "item_info": item_info,
            "imovel": o.property_name,
            "numero_car": o.car_number,
            "car_federal": o.federal_car,
            "municipio": o.municipality,
            "quantidade_alertas": o.alert_count,
            "area_alertas_ha": o.total_alert_ha,
            "alertas_por_ano": o.alerts_by_year,
        }
