"""Importadores das camadas do Painel de Monitoramento do Desmatamento no
Tocantins, do Ministério Público do Tocantins (MPTO/Caoma/Labgeo):
https://storymaps.arcgis.com/stories/ca3768747cdc4274bade5ed9179bed0d

As camadas são públicas no ArcGIS Online do MPTO e são lidas direto da API
(sem shapefile). Reprocessar recarrega a base do zero, como nas demais.

Ficam de fora os dados pessoais que as camadas trazem dos cadastrantes do CAR
(telefone, e-mail, CPF): para a análise basta o imóvel, a classificação e as
áreas."""
from datetime import datetime, timezone

import geopandas as gpd
import pandas as pd

from deforestation_fires.models import (
    MptoAuthorizedDeforestation,
    MptoDeforestationClassification,
    MptoPropertyAlertHistory,
    MptoRealTimeAlert,
)
from kernel.service.arcgis import fetch_arcgis_layer, pick
from kernel.service.bulk_shapefile_importer import BulkShapefileImporter

MPTO_SERVICES = "https://services5.arcgis.com/bFkySEj8QRiLvNJ0/arcgis/rest/services"
SOURCE = "Painel de Desmatamento do MPTO"
ALERT_YEARS = range(2019, 2031)


def _layer(service):
    return f"{MPTO_SERVICES}/{service}/FeatureServer/0"


def _text(value, max_length=None):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    return text[:max_length] if max_length else text


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(number) else number


def _epoch_date(value):
    """Datas do ArcGIS vêm em milissegundos desde 1970 (UTC)."""
    number = _number(value)
    if number is None:
        return ""
    return datetime.fromtimestamp(number / 1000, tz=timezone.utc).strftime("%d/%m/%Y")


def _iso_date(value):
    text = _text(value)
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return text


class _MptoImporter(BulkShapefileImporter):
    archive_field = None
    source = SOURCE
    services = ()

    def missing_archive_message(self):
        return "Esta base vem da API do MPTO e não usa arquivo."

    def load_dataframe(self):
        frames = [self.prepare(fetch_arcgis_layer(_layer(s)), s) for s in self.services]
        df = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=frames[0].crs)
        return df[df.geometry.notna() & ~df.geometry.is_empty]

    def prepare(self, df, service):
        return df


class MptoAuthorizedDeforestationImporter(_MptoImporter):
    model = MptoAuthorizedDeforestation
    services = ("ARD",)

    def format_fields(self, row):
        return {
            "aef_number": _text(pick(row, "num_aef"), 50),
            "process_number": _text(pick(row, "processo"), 100),
            "holder_name": _text(pick(row, "titular_ae"), 300),
            "property_name": _text(pick(row, "nome_do_im"), 300),
            "car_number": _text(pick(row, "numerocar"), 100),
            "municipality": _text(pick(row, "municipio"), 150),
            "year": _text(pick(row, "ano"), 10),
            "month": _text(pick(row, "mes"), 10),
            "authorized_area_ha": _number(pick(row, "area_auto", "area")),
            "validity": _text(pick(row, "validade"), 100),
        }


class MptoRealTimeAlertImporter(_MptoImporter):
    model = MptoRealTimeAlert
    services = ("Alertas_TempoReal",)

    def natural_key(self, row):
        return _text(pick(row, "idt_alerta")) or None

    def format_fields(self, row):
        return {
            "alert_id": _text(pick(row, "idt_alerta"), 50),
            "alert_type": _text(pick(row, "tipo"), 150),
            "municipality": _text(pick(row, "cidades"), 150),
            "alert_area_ha": _number(pick(row, "area_ha")),
            "image_before_date": _iso_date(pick(row, "dat_antes")),
            "image_after_date": _iso_date(pick(row, "dat_depois")),
            "published_at": _text(pick(row, "dat_public"), 30),
        }


class MptoDeforestationClassificationImporter(_MptoImporter):
    model = MptoDeforestationClassification
    # 2023 e 2024 numa camada (campo `layer` diz o ano); 2025 em outra, que o
    # MPTO atualiza junto com os alertas em tempo real.
    services = ("Imoveis_alerta_23_24", "imoveis_alerta_TempoReal")

    def prepare(self, df, service):
        if "layer" not in df.columns:
            years = df["data_atual"].map(lambda v: _epoch_date(v)[-4:]) if "data_atual" in df else ""
            df = df.assign(layer=years)
        return df

    def format_fields(self, row):
        return {
            "car_number": _text(pick(row, "numero_car"), 100),
            "federal_car": _text(pick(row, "carfederal"), 100),
            "property_name": _text(pick(row, "nom_imovel"), 300),
            "municipality": _text(pick(row, "municipio"), 150),
            "period": _text(pick(row, "layer"), 20),
            "category": _text(pick(row, "categoria"), 100),
            "legal_ha": _number(pick(row, "desm_legal")),
            "illegal_ha": _number(pick(row, "desm_ilega")),
            "alert_ha": _number(pick(row, "alerta_car", "soma")),
            "reference_date": _epoch_date(pick(row, "data_atual")),
        }


class MptoPropertyAlertHistoryImporter(_MptoImporter):
    model = MptoPropertyAlertHistory
    services = ("Imoveis_Alerta",)

    def format_fields(self, row):
        by_year = []
        for year in ALERT_YEARS:
            area = _number(row.get(f"alerta{year}"))
            if area:
                by_year.append(f"{year}: {area:.2f} ha".replace(".", ","))
        count = _number(pick(row, "num_alerta"))
        return {
            "car_number": _text(pick(row, "numero_car"), 100),
            "federal_car": _text(pick(row, "carfederal"), 100),
            "property_name": _text(pick(row, "nom_imovel"), 300),
            "municipality": _text(pick(row, "municipio"), 150),
            "alert_count": int(count) if count is not None else None,
            "total_alert_ha": _number(pick(row, "alerta_car")),
            "alerts_by_year": "; ".join(by_year)[:300],
        }
