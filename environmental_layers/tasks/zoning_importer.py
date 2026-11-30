import logging
import unicodedata

import geopandas as gpd
import pandas as pd
import requests

from control_panel.utils import get_file_management
from environmental_layers.models import ZoningArea
from kernel.service.bulk_shapefile_importer import SRID, BulkShapefileImporter
from kernel.service.wfs import fetch_wfs

logger = logging.getLogger(__name__)

# Zoneamento Ecológico-Econômico do Tocantins direto do Geoportal da
# SEPLAN-TO (GeoServer), sem shapefile.
WFS_URL = "https://geoportal.to.gov.br/geoserver/ows"
LAYER = "zoneamento_ecologico_economico:zoneamento_to"
ZEE_SOURCE = "Base Zoneamento"

# O ZEE trata a APA Ilha do Bananal/Cantão como um polígono só (ZEUS). O
# zoneamento interno do plano de manejo (2026) vem do shapefile enviado no
# painel (campo `zoning_zip_file`) e substitui esse polígono onde ele cobre.
APA_CANTAO = "APA Ilha do Bananal/Cantão"
APA_SOURCE = "Zoneamento APA Ilha do Bananal/Cantão"
APA_ZONES = {
    "ZProd": "Zona de Produção",
    "ZUR": "Zona de Uso Restrito",
    "ZUM": "Zona de Uso Moderado",
    "ZAA": "Zona de Adequação Ambiental",
    "ZPop": "Zona Populacional",
    "ZUI": "Zona Urbano-Industrial",
    "ZUC": "Zona de Uso Comunitário",
}


def _sem_acento(texto):
    texto = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in texto if not unicodedata.combining(c)).lower()


def is_cantao_apa(nome):
    """Polígono do ZEE que representa a APA inteira ("Apa Ilha do Bananal / Cantão")."""
    nome = _sem_acento(nome)
    return "apa" in nome and "bananal" in nome


def apa_zone_name(sigla, zona):
    return f"{APA_CANTAO} – {APA_ZONES.get(sigla) or zona}"


def _polygonal(geom):
    """Só as partes de área de uma geometria (a diferença pode sobrar linhas/pontos)."""
    if geom is None or geom.is_empty:
        return None
    if geom.geom_type in ("Polygon", "MultiPolygon"):
        return geom
    if geom.geom_type == "GeometryCollection":
        parts = [g for g in geom.geoms if g.geom_type in ("Polygon", "MultiPolygon")]
        if parts:
            return gpd.GeoSeries(parts).union_all()
    return None


class ZoningAreaImporter(BulkShapefileImporter):
    model = ZoningArea
    archive_field = "zoning_zip_file"
    source = ZEE_SOURCE

    def load_dataframe(self):
        zee = self._load_zee()
        apa = self._load_apa_zoning()
        if apa is None:
            return zee
        return merge_apa_zoning(zee, apa)

    def _load_zee(self):
        try:
            df = fetch_wfs(WFS_URL, LAYER, properties="nm_zona,zona_sigla,geom", sort_by="OBJECTID")
        except (requests.RequestException, ValueError) as exc:
            # O Geoportal fica fora do ar com frequência. Sem ele, o ZEE que
            # já está no banco é reaproveitado para não travar a troca do
            # zoneamento da APA.
            df = self._zee_from_db()
            if df is None:
                raise
            logger.warning("Geoportal indisponível (%s); usando o ZEE já importado (%s zonas).", exc, len(df))
        df = df[["nm_zona", "zona_sigla", "geometry"]].copy()
        df["_source"] = ZEE_SOURCE
        return df

    def _zee_from_db(self):
        rows = [
            {"nm_zona": z.zone_name, "zona_sigla": z.zone_acronym, "geometry": z.usable_geometry.wkt}
            for z in ZoningArea.objects.filter(source=ZEE_SOURCE).exclude(usable_geometry=None)
        ]
        if not rows:
            return None
        df = pd.DataFrame(rows)
        return gpd.GeoDataFrame(df, geometry=gpd.GeoSeries.from_wkt(df["geometry"]), crs=SRID)

    def _load_apa_zoning(self):
        file_mgmt = get_file_management()
        file_field = getattr(file_mgmt, self.archive_field, None) if file_mgmt else None
        if not file_field or not file_field.name:
            return None
        return self.read_dataframe(file_field.path)

    def format_fields(self, row):
        return {
            "zone_name": row.get("nm_zona"),
            "zone_acronym": row.get("zona_sigla"),
        }

    def _build_instance(self, row, user):
        instance = super()._build_instance(row, user)
        instance.source = row.get("_source") or ZEE_SOURCE
        return instance


def merge_apa_zoning(zee, apa):
    """ZEE com o polígono único da APA do Cantão trocado pelas zonas do plano
    de manejo. Onde o shapefile não cobre o polígono antigo, a sobra continua
    como estava no ZEE (para não abrir buraco no zoneamento)."""
    faltando = {"Sigla_Zona", "Zona"} - set(apa.columns)
    if faltando:
        raise ValueError(
            f"O arquivo do zoneamento da {APA_CANTAO} não tem as colunas {sorted(faltando)} "
            "(esperado o shapefile Zonemento_APAIBC_2026)."
        )
    apa = apa.to_crs(SRID) if apa.crs is not None else apa.set_crs(SRID)
    apa = gpd.GeoDataFrame(
        {
            "nm_zona": [apa_zone_name(s, z) for s, z in zip(apa["Sigla_Zona"], apa["Zona"])],
            "zona_sigla": apa["Sigla_Zona"].values,
            "_source": APA_SOURCE,
        },
        # O shapefile é válido em UTM, mas a reprojeção para graus deixa
        # alguns polígonos com auto-interseção, e aí a união quebra.
        geometry=[_polygonal(g) for g in apa.geometry.make_valid()],
        crs=SRID,
    )
    apa = apa[apa.geometry.notna() & ~apa.geometry.is_empty]

    zee = zee.to_crs(SRID) if zee.crs is not None else zee.set_crs(SRID)
    zee = zee.set_geometry(zee.geometry.make_valid())
    cantao = zee["nm_zona"].map(is_cantao_apa)
    if cantao.any():
        footprint = apa.geometry.union_all()
        zee = zee.copy()
        zee.loc[cantao, "geometry"] = [_polygonal(g.difference(footprint)) for g in zee.loc[cantao, "geometry"]]
        zee = zee[zee.geometry.notna() & ~zee.geometry.is_empty]

    return gpd.GeoDataFrame(pd.concat([zee, apa], ignore_index=True), crs=SRID)
