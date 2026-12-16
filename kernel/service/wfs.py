import io

import geopandas as gpd
import pandas as pd
import pyogrio
import requests

SRID = 4674
PAGE_SIZE = 5000
TIMEOUT = 300


def fetch_wfs(url, type_name, cql_filter=None, properties=None, sort_by=None,
              extra_params=None, page_size=PAGE_SIZE, bbox=None, allow_empty=False, paged=True):
    """Baixa uma camada de um GeoServer via WFS 2.0 (GeoJSON), em páginas, já
    em SIRGAS 2000. Usado pelas bases que vêm de API em vez de shapefile
    (PRODES do INPE, Zoneamento do Geoportal SEPLAN-TO, bases estaduais).

    `sort_by` deixa a paginação estável (o GeoServer exige ordenação para
    paginar sem repetir/pular feições). `extra_params` vai em toda
    requisição (ex.: a `authkey` pública da SEMA-MT). `bbox` (xmin, ymin,
    xmax, ymax, em lon/lat) restringe ao retângulo; não combina com
    `cql_filter` (o GeoServer recusa os dois juntos). `paged=False` para
    camadas que recusam `startIndex` (views sem chave, ex.: DataGEO-SP):
    uma requisição só, com até `page_size` feições."""
    params = {
        **(extra_params or {}),
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetFeature",
        "typeNames": type_name,
        "outputFormat": "application/json",
        "srsName": f"EPSG:{SRID}",
        "count": page_size,
    }
    if bbox:
        # Com "EPSG:" o GeoServer lê o bbox em lon/lat (com o URN seria lat/lon).
        params["bbox"] = ",".join(str(v) for v in bbox) + f",EPSG:{SRID}"
    if cql_filter:
        params["CQL_FILTER"] = cql_filter
    if properties:
        params["propertyName"] = properties
    if sort_by:
        params["sortBy"] = sort_by

    session = requests.Session()
    frames, start = [], 0
    while True:
        page_params = {**params, "startIndex": start} if paged else params
        response = session.get(url, params=page_params, timeout=TIMEOUT)
        response.raise_for_status()
        features = response.json().get("features", [])
        if not features:
            break
        # GeoJSON é sempre longitude/latitude, na projeção pedida em srsName.
        frames.append(gpd.GeoDataFrame.from_features(features, crs=f"EPSG:{SRID}"))
        if not paged:
            if len(features) >= page_size:
                raise ValueError(f"A camada {type_name} passou de {page_size} feições e não aceita paginação.")
            break
        if len(features) < page_size:
            break
        start += page_size
    if not frames:
        if allow_empty:
            return gpd.GeoDataFrame({"geometry": []}, geometry="geometry", crs=f"EPSG:{SRID}")
        raise ValueError(f"A API não retornou dados da camada {type_name}.")
    return gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=f"EPSG:{SRID}")


def fetch_wfs_gml(url, type_name, sort_by=None, extra_params=None, page_size=PAGE_SIZE):
    """Como `fetch_wfs`, para servidores MapServer que só entregam GML (ex.:
    i3Geo do Acervo Fundiário do INCRA). A projeção vem no próprio GML; o
    importador reprojeta para SIRGAS 2000.

    Sem `sort_by` (camada sem campo único para ordenar, ex.: CNFP do SFB),
    use uma página maior que a camada: vem tudo numa requisição."""
    # O GML aponta para o esquema no servidor de origem; baixá-lo a cada
    # página é lento (o i3Geo leva dezenas de segundos) e desnecessário.
    pyogrio.set_gdal_config_options({"GML_DOWNLOAD_SCHEMA": "NO"})
    params = {
        **(extra_params or {}),
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetFeature",
        "typenames": type_name,
        "count": page_size,
    }
    if sort_by:
        params["sortby"] = sort_by

    session = requests.Session()
    frames, start = [], 0
    while True:
        response = session.get(url, params={**params, "startindex": start}, timeout=TIMEOUT)
        response.raise_for_status()
        page = gpd.read_file(io.BytesIO(response.content))
        if page.empty:
            break
        frames.append(page)
        if len(page) < page_size:
            break
        if not sort_by:
            raise ValueError(f"A camada {type_name} passou de {page_size} feições; sem ordenação não dá para paginar.")
        start += page_size
    if not frames:
        raise ValueError(f"A API não retornou dados da camada {type_name}.")
    return gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=frames[0].crs)
