import re
import unicodedata

import geopandas as gpd
import pandas as pd
import requests

SRID = 4674
TIMEOUT = 300
MIN_PAGE_SIZE = 100


def fetch_arcgis_layer(layer_url, where="1=1", extent=None, allow_empty=False):
    """Baixa todas as feições de uma camada de Feature Service do ArcGIS
    (`.../FeatureServer/<n>`), em páginas, já em SIRGAS 2000. Usado pelas bases
    que vêm do painel de desmatamento do MPTO (ArcGIS Online).

    O servidor limita cada resposta a `maxRecordCount` feições; a paginação vai
    por `resultOffset`, ordenada pelo campo de ID para não repetir nem pular
    feições entre páginas.

    `extent` (xmin, ymin, xmax, ymax em lon/lat SIRGAS 2000) restringe ao
    retângulo, para as consultas ao vivo; `allow_empty` devolve um
    GeoDataFrame vazio em vez de erro quando nada cai no filtro."""
    session = requests.Session()
    meta = session.get(layer_url, params={"f": "json"}, timeout=TIMEOUT)
    meta.raise_for_status()
    meta = meta.json()
    if "error" in meta:
        raise ValueError(f"A API do ArcGIS recusou a camada {layer_url}: {meta['error']}")
    page_size = int(meta.get("maxRecordCount") or 1000)
    # Camada de MapServer (ex.: SIGMINE da ANM) não traz `objectIdField`;
    # o campo de ID vem só na lista de campos, com o tipo OID.
    oid_fields = [f.get("name") for f in meta.get("fields") or [] if f.get("type") == "esriFieldTypeOID"]
    order_by = meta.get("objectIdField") or (oid_fields[0] if oid_fields else "FID")

    params = {
        "where": where,
        "outFields": "*",
        "returnGeometry": "true",
        "outSR": SRID,
        "orderByFields": order_by,
        "f": "geojson",
    }
    if extent:
        params.update({
            "geometry": ",".join(str(v) for v in extent),
            "geometryType": "esriGeometryEnvelope",
            "inSR": SRID,
            "spatialRel": "esriSpatialRelIntersects",
        })
    frames, offset = [], 0
    while True:
        response = session.get(
            f"{layer_url}/query",
            params={**params, "resultOffset": offset, "resultRecordCount": page_size},
            timeout=TIMEOUT,
        )
        data = response.json() if response.ok else {"error": f"HTTP {response.status_code}"}
        if "error" in data:
            # Alguns servidores (ex.: IMASUL-MS) estouram com páginas de
            # geometrias pesadas: tenta de novo a mesma página, menor.
            if page_size > MIN_PAGE_SIZE:
                page_size = max(MIN_PAGE_SIZE, page_size // 2)
                continue
            raise ValueError(f"A API do ArcGIS devolveu erro em {layer_url}: {data['error']}")
        features = data.get("features", [])
        if not features:
            break
        frames.append(gpd.GeoDataFrame.from_features(features, crs=f"EPSG:{SRID}"))
        more = (data.get("properties") or {}).get("exceededTransferLimit")
        if not more and len(features) < page_size:
            break
        offset += len(features)
    if not frames:
        if allow_empty:
            return gpd.GeoDataFrame({"geometry": []}, geometry="geometry", crs=f"EPSG:{SRID}")
        raise ValueError(f"A API não retornou dados da camada {layer_url}.")
    df = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=f"EPSG:{SRID}")
    return normalize_columns(df)


def _fold(name):
    """`Município` → `municipio`. Os serviços do MPTO têm nomes de campo com
    acentuação quebrada (ex.: 'Munic\\ufffd\\xadpio'); sobram só letras ASCII,
    dígitos e `_`, o que dá um nome estável para o importador procurar."""
    text = unicodedata.normalize("NFKD", str(name))
    return re.sub(r"[^a-z0-9_]", "", text.encode("ascii", "ignore").decode().lower())


def normalize_columns(df):
    return df.rename(columns={c: _fold(c) for c in df.columns if c != "geometry"})


def pick(row, *names):
    """Primeiro valor preenchido entre os campos `names` (já normalizados)."""
    for name in names:
        value = row.get(name)
        if value is None:
            continue
        if isinstance(value, float) and pd.isna(value):
            continue
        if isinstance(value, str) and not value.strip():
            continue
        return value
    return None
