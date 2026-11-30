import geopandas as gpd
from shapely.geometry import box

from environmental_layers.models import PhytoecologyArea
from kernel.service.bulk_shapefile_importer import SRID, TOCANTINS_GEOJSON, BulkShapefileImporter
from kernel.service.wfs import fetch_wfs

# Vegetação 1:250.000 do IBGE (Banco de Dados de Informações Ambientais,
# BDIA) direto do GeoServer do IBGE, sem shapefile. É a mesma base de onde
# saiu o shapefile antigo ("NM_UVEG", "NM_UANTR"...), mas sem a coluna
# `AnáliseCA`, que era preenchida à mão: aqui a classe da Reserva Legal é
# calculada por `reserve_class`.
WFS_URL = "https://geoservicos.ibge.gov.br/geoserver/wfs"
LAYER = "BDIA:vege_area"
PROPERTIES = "id1,cd_fito,clas_domi,leg_uveg,nm_uveg,nm_uantr,geom"
# Retângulo do Tocantins (lon/lat); o recorte exato é feito depois.
TOCANTINS_BBOX = "BBOX(geom,-50.8,-13.6,-45.6,-5.1,'EPSG:4674')"

FLORESTA = "Floresta (80%)"
CERRADO = "Cerrado (35%)"
SUL_PARALELO_13 = "Ao Sul Paralelo 13° (20%)"
MASSA_DAGUA = "Massa D'água"

# A Amazônia Legal só inclui o Tocantins ao norte do paralelo 13° S
# (Lei 12.651/2012, art. 3º, I); ao sul dele a Reserva Legal é 20%.
PARALELO_13 = -13.0


def vegetation_class(code):
    """Cerrado ou Floresta a partir de um código de vegetação do IBGE
    (`cd_fito`, a região fitoecológica, ou `clas_domi`, a classe dominante
    do polígono).

    Contatos com Savana (`SN`, `SO`) contam como Cerrado; Floresta só quando
    a própria vegetação é florestal (Ombrófila `A`/`D`, Estacional `C`/`F`/`H`,
    contato entre florestas `ON`...). Savana `S`, Formação Pioneira `P`,
    Savana-Estépica `T`, Estepe `E` e Refúgio `r` são Cerrado."""
    code = (code or "").strip()
    if code.startswith(("SN", "SO", "ST", "SP")):
        return CERRADO
    if code[:1] in ("A", "C", "D", "F", "H", "L", "M", "O"):
        return FLORESTA
    return CERRADO


def reserve_class(row):
    """Classe usada no cálculo da Reserva Legal (chave de
    PHYTOECOLOGY_PERCENTAGE). Regra tirada da `AnáliseCA` do shapefile
    antigo, cruzada com esta base."""
    if row.get("cd_fito") == "Magua" or row.get("clas_domi") == "Magua":
        return MASSA_DAGUA
    if row.get("ao_sul_13"):
        return SUL_PARALELO_13
    # Vegetação natural: vale a classe dominante do polígono. Uso antrópico
    # (pastagem, agricultura, vegetação secundária), sem `leg_uveg`: vale a
    # região fitoecológica original.
    if _text(row.get("leg_uveg")):
        return vegetation_class(row.get("clas_domi"))
    return vegetation_class(row.get("cd_fito"))


class PhytoecologyAreaImporter(BulkShapefileImporter):
    model = PhytoecologyArea
    archive_field = "phytoecology_zip_file"
    source = "Base Fitoecologia"

    def missing_archive_message(self):
        return "Nenhum arquivo de fitoecologia foi configurado."

    def load_dataframe(self):
        df = fetch_wfs(WFS_URL, LAYER, cql_filter=TOCANTINS_BBOX, properties=PROPERTIES, sort_by="id1")
        return clip_tocantins_and_split_parallel_13(df)

    def format_fields(self, row):
        phyto_type = reserve_class(row)
        return {
            "phyto_name": _text(row.get("nm_uveg")) or _text(row.get("nm_uantr")) or phyto_type,
            "phyto_type": phyto_type,
        }


def clip_tocantins_and_split_parallel_13(df):
    """Recorta pelo contorno do Tocantins e corta os polígonos no paralelo
    13° S, para que cada pedaço caia numa única classe de Reserva Legal."""
    df = df.copy()
    df["geometry"] = df.geometry.make_valid()
    tocantins = gpd.read_file(TOCANTINS_GEOJSON).to_crs(epsg=SRID).geometry.union_all()
    minx, miny, maxx, maxy = tocantins.bounds
    zones = gpd.GeoDataFrame(
        {"ao_sul_13": [False, True]},
        geometry=[
            tocantins.intersection(box(minx - 1, PARALELO_13, maxx + 1, maxy + 1)),
            tocantins.intersection(box(minx - 1, miny - 1, maxx + 1, PARALELO_13)),
        ],
        crs=f"EPSG:{SRID}",
    )
    clipped = gpd.overlay(df, zones, how="intersection", keep_geom_type=True)
    return clipped[~clipped.geometry.is_empty].reset_index(drop=True)


def _text(value):
    return value.strip() if isinstance(value, str) else ""
