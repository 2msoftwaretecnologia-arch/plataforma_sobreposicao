"""Formatters das bases estaduais (ver `state_layers/models.py`).

Evitar no resultado as chaves "status", "unidade", "dominios", "classe" e
"fundo_legal": o template da análise usa essas chaves para reconhecer itens
do SICAR e das APAs."""
from kernel.service.abstract.base_formatter import BaseFormatter


def _ha(value):
    if value is None:
        return ""
    return f"{value:,.2f} ha".replace(",", "X").replace(".", ",").replace("X", ".")


def _join(*parts):
    return " — ".join(p for p in parts if p)


def _geometry(intersec):
    return {
        "area": intersec["intersection_area_ha"],
        "polygon_wkt": intersec["intersection_geom"].wkt,
        "polygon_geojson": intersec["intersection_geom"].geojson,
    }


def _local(o):
    return f"{o.municipality}/{o.uf}" if getattr(o, "municipality", "") else o.uf


class StateEmbargoFormatter(BaseFormatter):
    def format(self, model_obj, intersec):
        o = model_obj
        item_info = _join(
            f"Embargo {o.agency}" + (f" nº {o.term_number}" if o.term_number else ""),
            o.embargo_date,
            _local(o),
            o.description,
            o.situation,
        )
        return {
            **_geometry(intersec),
            "item_info": item_info,
            "uf": o.uf,
            "orgao": o.agency,
            "numero_termo": o.term_number,
            "processo": o.process_number,
            "data_embargo": o.embargo_date,
            "municipio": o.municipality,
            "infracao": o.description,
            "situacao": o.situation,
            "area_informada_ha": o.declared_area_ha,
        }


class StateSuppressionAuthorizationFormatter(BaseFormatter):
    def format(self, model_obj, intersec):
        o = model_obj
        numero = o.number or (f"processo {o.process_number}" if o.process_number else "")
        validade = f"válida até {o.expiry_date}" if o.expiry_date else ""
        item_info = _join(
            f"{o.authorization_type or 'Autorização'} ({o.agency})",
            numero,
            f"emitida em {o.issue_date}" if o.issue_date else "",
            validade,
            _local(o),
            f"{_ha(o.authorized_area_ha)} autorizados" if o.authorized_area_ha else "",
            o.purpose,
            o.situation,
        )
        return {
            **_geometry(intersec),
            "item_info": item_info,
            "uf": o.uf,
            "orgao": o.agency,
            "tipo_autorizacao": o.authorization_type,
            "numero_autorizacao": o.number,
            "processo": o.process_number,
            "data_emissao": o.issue_date,
            "data_validade": o.expiry_date,
            "municipio": o.municipality,
            "numero_car": o.car_number,
            "area_autorizada_ha": o.authorized_area_ha,
            "situacao": o.situation,
            "finalidade": o.purpose,
        }


class StateConservationUnitFormatter(BaseFormatter):
    def format(self, model_obj, intersec):
        o = model_obj
        item_info = _join(o.name, o.category, o.group, f"{o.agency}/{o.uf}", o.legal_act)
        return {
            **_geometry(intersec),
            "item_info": item_info,
            "uf": o.uf,
            "orgao": o.agency,
            "nome_uc": o.name,
            "categoria": o.category,
            "grupo": o.group,
            "ato_legal": o.legal_act,
        }


class StateDeforestationAlertFormatter(BaseFormatter):
    def format(self, model_obj, intersec):
        o = model_obj
        item_info = _join(
            f"{o.alert_class or 'Alerta'} ({o.agency})",
            f"alerta {o.alert_id}" if o.alert_id else "",
            o.detection_date or o.year,
            _local(o),
            f"{_ha(o.alert_area_ha)} no alerta" if o.alert_area_ha else "",
        )
        return {
            **_geometry(intersec),
            "item_info": item_info,
            "uf": o.uf,
            "orgao": o.agency,
            "id_alerta": o.alert_id,
            "tipo_alerta": o.alert_class,
            "data_alerta": o.detection_date,
            "ano_alerta": o.year,
            "municipio": o.municipality,
            "area_alerta_ha": o.alert_area_ha,
        }
