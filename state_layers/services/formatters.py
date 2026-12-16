"""Formatters das bases estaduais e federais por API (ver `state_layers/models.py`).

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


# --- Bases federais por API --------------------------------------------------

class IcmbioEmbargoFormatter(BaseFormatter):
    def format(self, model_obj, intersec):
        o = model_obj
        item_info = _join(
            "Embargo ICMBio" + (f" nº {o.term_number}" if o.term_number else ""),
            o.embargo_date,
            _local(o),
            o.conservation_unit,
            o.description,
            o.situation,
        )
        return {
            **_geometry(intersec),
            "item_info": item_info,
            "uf": o.uf,
            "orgao": o.agency,
            "numero_termo": o.term_number,
            "auto_infracao": o.infraction_notice,
            "processo": o.process_number,
            "data_embargo": o.embargo_date,
            "municipio": o.municipality,
            "nome_uc_embargo": o.conservation_unit,
            "infracao": o.description,
            "sancao": o.sanction,
            "situacao": o.situation,
        }


class NationalConservationUnitFormatter(BaseFormatter):
    def format(self, model_obj, intersec):
        o = model_obj
        esfera = f"UC {o.sphere.lower()}" if o.sphere else ""
        item_info = _join(o.name, o.category, o.group, esfera, o.ufs, o.legal_act)
        return {
            **_geometry(intersec),
            "item_info": item_info,
            "uf": o.ufs,
            "orgao": o.managing_agency,
            "nome_uc": o.name,
            "categoria": o.category,
            "grupo": o.group,
            "esfera": o.sphere,
            "codigo_cnuc": o.cnuc_code,
            "ato_legal": o.legal_act,
        }


class PublicForestFormatter(BaseFormatter):
    def format(self, model_obj, intersec):
        o = model_obj
        item_info = _join(
            f"Floresta pública — {o.legend}" if o.legend else "Floresta pública",
            o.category,
            f"esfera {o.government.lower()}" if o.government else "",
            o.agency,
            o.code,
            _local(o),
        )
        return {
            **_geometry(intersec),
            "item_info": item_info,
            "uf": o.uf,
            "orgao": o.agency,
            "codigo_floresta": o.code,
            "nome_floresta": o.name,
            "destinacao": o.legend,
            "categoria": o.category,
            "tipo_floresta": o.forest_type,
            "esfera": o.government,
            "estagio": o.stage,
            "municipio": o.municipality,
            "bioma": o.biome,
            "area_informada_ha": o.declared_area_ha,
        }


class MiningProcessFormatter(BaseFormatter):
    def format(self, model_obj, intersec):
        o = model_obj
        item_info = _join(
            f"Processo minerário {o.process}" if o.process else "Processo minerário",
            o.phase,
            o.substance,
            o.use,
            o.uf,
            o.last_event,
        )
        return {
            **_geometry(intersec),
            "item_info": item_info,
            "uf": o.uf,
            "orgao": "ANM",
            "processo_minerario": o.process,
            "fase": o.phase,
            "substancia": o.substance,
            "uso_mineral": o.use,
            "ultimo_evento": o.last_event,
            "area_informada_ha": o.declared_area_ha,
        }


class CaveFormatter(BaseFormatter):
    def format(self, model_obj, intersec):
        o = model_obj
        item_info = _join(
            f"Caverna {o.name}" if o.name else "Caverna",
            f"CANIE {o.canie_number}" if o.canie_number else "",
            _local(o),
            "raio de 250 m (CONAMA 347/2004)",
        )
        return {
            **_geometry(intersec),
            "item_info": item_info,
            "uf": o.uf,
            "orgao": o.agency,
            "nome_caverna": o.name,
            "numero_canie": o.canie_number,
            "municipio": o.municipality,
            "validacao": o.validation,
        }
