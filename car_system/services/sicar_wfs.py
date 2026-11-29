"""CAR (SICAR) consultado ao vivo no WFS oficial (geoserver.car.gov.br).

Antes de cruzar a camada SICAR, a análise baixa do WFS os imóveis que caem
no retângulo do perímetro e grava (insere ou atualiza) em
`tb_registro_sicar`. O resto da plataforma continua lendo o banco, que vira
cache: a sobreposição, a busca por número do CAR, o ponto, o mapa 3D e o
cruzamento em lote funcionam igual, e se o WFS cair a análise usa o que já
está gravado.

Uma camada por UF (`sicar:sicar_imoveis_to`, `_ma`...). Só as UFs de
`settings.SICAR_WFS_UFS` são consultadas, e só as cujo retângulo toca a área.
"""

import json
import logging
import re
import ssl
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from django.conf import settings
from django.contrib.gis.geos import GEOSGeometry, Polygon

from car_system.models import SicarRecord
from kernel.service.utm import area_m2 as utm_area_m2

logger = logging.getLogger(__name__)

SRID = 4674
SOURCE = "SICAR WFS"
PAGE_SIZE = 5000
# Acima disso (área do tamanho de vários municípios) a UF não é baixada
# inteira: a análise usa o que já está no banco para ela.
MAX_FEATURES_PER_UF = 20000

# Contorno dos estados (malha intermediária do IBGE, ~10 m de precisão), o
# mesmo que o mapa desenha: só consulta o SICAR das UFs que a área toca.
UFS_GEOJSON = Path(__file__).resolve().parents[2] / "analysis" / "static" / "analysis" / "data" / "brasil_ufs.geojson"
# Folga (graus, ~1 km) para a imprecisão da malha na divisa.
UF_MARGIN_DEG = 0.01

# Formato do número do CAR: UF-código IBGE do município-hash. Validado antes
# de ir para o CQL_FILTER.
CAR_NUMBER_RE = re.compile(r"^([A-Z]{2})-\d{7}-[0-9A-Z.]+$")


@dataclass
class SyncResult:
    saved: int = 0
    ufs_ok: list = field(default_factory=list)
    ufs_failed: list = field(default_factory=list)
    ufs_partial: list = field(default_factory=list)

    @property
    def warning(self):
        """Texto para o topo do resultado quando o CAR não veio atualizado."""
        parts = []
        if self.ufs_failed:
            parts.append(
                "Não foi possível consultar o CAR atualizado no SICAR para "
                f"{', '.join(self.ufs_failed)} (serviço do governo fora do ar ou lento). "
                "A análise usou os imóveis já guardados na plataforma, que podem estar desatualizados ou incompletos."
            )
        if self.ufs_partial:
            parts.append(
                f"A área é grande demais para baixar todo o CAR de {', '.join(self.ufs_partial)} na hora; "
                "parte dos imóveis veio da base guardada na plataforma."
            )
        return " ".join(parts) or None


def enabled():
    return bool(getattr(settings, "SICAR_WFS_ENABLED", False))


def configured_ufs():
    return list(getattr(settings, "SICAR_WFS_UFS", []) or [])


@lru_cache(maxsize=1)
def _uf_geometries():
    """{sigla: contorno do estado com a folga} (carregado uma vez)."""
    data = json.loads(UFS_GEOJSON.read_text(encoding="utf-8"))
    geoms = {}
    for feature in data["features"]:
        geom = GEOSGeometry(json.dumps(feature["geometry"]))
        geom.srid = SRID
        geoms[feature["properties"]["sigla"]] = geom.buffer(UF_MARGIN_DEG)
    return geoms


@lru_cache(maxsize=1)
def uf_shapes():
    """{sigla: contorno preparado} — `intersects` bem mais rápido."""
    return {uf: geom.prepared for uf, geom in _uf_geometries().items()}


def uf_extent(uf):
    """Retângulo (xmin, ymin, xmax, ymax) do estado, ou None."""
    geom = _uf_geometries().get(uf)
    return geom.extent if geom is not None else None


def focus_ufs():
    """Região de atuação destacada no mapa ([] = nenhuma, Brasil todo)."""
    return list(getattr(settings, "SICAR_FOCUS_UFS", []) or [])


def focus_bounds():
    """[[sul, oeste], [norte, leste]] da região de atuação (ou do Brasil todo,
    sem região), no formato do `fitBounds` do Leaflet."""
    extents = [e for e in map(uf_extent, focus_ufs() or _uf_geometries()) if e]
    if not extents:
        return None
    return [[min(e[1] for e in extents), min(e[0] for e in extents)],
            [max(e[3] for e in extents), max(e[2] for e in extents)]]


def ufs_for_extent(extent, ufs=None):
    """UFs (as configuradas, por padrão) cujo contorno toca o retângulo
    `extent` (xmin, ymin, xmax, ymax). UF sem contorno conhecido entra sempre."""
    box = Polygon.from_bbox(extent)
    box.srid = SRID
    shapes = uf_shapes()
    return [uf for uf in (configured_ufs() if ufs is None else ufs)
            if uf not in shapes or shapes[uf].intersects(box)]


def _layer(uf):
    return f"sicar:sicar_imoveis_{uf.lower()}"


def _base_params(uf):
    return {
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetFeature",
        "typeNames": _layer(uf),
        "outputFormat": "application/json",
        "srsName": f"EPSG:{SRID}",
    }


class _LegacyCipherAdapter(HTTPAdapter):
    """O geoserver.car.gov.br só aceita AES256-GCM-SHA384 (troca de chave
    RSA, TLS 1.2), que a lista de cifras padrão do urllib3 exclui — sem isto
    o handshake falha com SSLV3_ALERT_HANDSHAKE_FAILURE. O certificado e o
    nome do servidor continuam verificados."""

    def init_poolmanager(self, *args, **kwargs):
        ctx = ssl.create_default_context()
        ctx.set_ciphers("DEFAULT")
        kwargs["ssl_context"] = ctx
        return super().init_poolmanager(*args, **kwargs)


def new_session():
    session = requests.Session()
    session.mount("https://", _LegacyCipherAdapter())
    return session


def _get(session, params):
    response = session.get(settings.SICAR_WFS_URL, params=params, timeout=settings.SICAR_WFS_TIMEOUT)
    response.raise_for_status()
    return response.json()


def fetch_extent(uf, extent, session=None):
    """Imóveis da UF que tocam o retângulo. Devolve (features, completo)."""
    session = session or new_session()
    xmin, ymin, xmax, ymax = extent
    params = {
        **_base_params(uf),
        # Com "EPSG:" o GeoServer lê o bbox em lon/lat (com o URN seria lat/lon).
        "bbox": f"{xmin},{ymin},{xmax},{ymax},EPSG:{SRID}",
        "count": PAGE_SIZE,
        # Ordenação fixa: sem ela o GeoServer pode repetir ou pular feições entre páginas.
        "sortBy": "cod_imovel",
    }
    features, start = [], 0
    while True:
        page = _get(session, {**params, "startIndex": start}).get("features") or []
        features.extend(page)
        if len(page) < PAGE_SIZE:
            return features, True
        start += PAGE_SIZE
        if start >= MAX_FEATURES_PER_UF:
            return features, False


def fetch_car_number(car_number, session=None):
    """O imóvel com esse número do CAR, ou [] se não existir / formato inválido."""
    car = (car_number or "").strip().upper()
    match = CAR_NUMBER_RE.match(car)
    if not match:
        return []
    uf = match.group(1)
    if uf not in configured_ufs():
        return []
    session = session or new_session()
    params = {**_base_params(uf), "CQL_FILTER": f"cod_imovel='{car}'", "count": 5}
    return _get(session, params).get("features") or []


def _parse_date(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
    except ValueError:
        return None


def build_record(feature):
    """SicarRecord (não salvo) a partir de uma feição GeoJSON do WFS, com a
    geometria e a área calculadas como no importador de shapefile."""
    props = feature.get("properties") or {}
    car_number = (props.get("cod_imovel") or "").strip()
    geometry = feature.get("geometry")
    if not car_number or not geometry:
        return None
    try:
        # O GEOS marca todo GeoJSON como 4326; as coordenadas já vêm em
        # SIRGAS 2000 (pedidas em `srsName`), então só troca o SRID.
        geom = GEOSGeometry(json.dumps(geometry))
        geom.srid = SRID
        if not geom.valid:
            geom = geom.buffer(0)
        geom.srid = SRID
        area_m2 = utm_area_m2(geom)
    except Exception:
        return None
    return SicarRecord(
        car_number=car_number,
        status=props.get("status_imovel") or "",
        last_update=_parse_date(props.get("data_atualizacao")) or _parse_date(props.get("dat_criacao")),
        geometry=geom.wkt,
        usable_geometry=geom,
        area_m2=area_m2,
        area_ha=area_m2 / 10000,
        source=SOURCE,
    )


UPSERT_FIELDS = ["status", "last_update", "geometry", "usable_geometry", "area_m2", "area_ha", "source", "updated_at"]


def save_features(features):
    """Insere ou atualiza (pelo número do CAR) os imóveis no banco."""
    records = {}
    for feature in features:
        record = build_record(feature)
        if record is not None:
            records[record.car_number] = record
    if not records:
        return 0
    # Ordem fixa: duas análises gravando os mesmos imóveis ao mesmo tempo
    # (cruzamento em lote) travam as linhas na mesma ordem e não entram em deadlock.
    rows = [records[k] for k in sorted(records)]
    now = datetime.now().astimezone()
    for row in rows:
        row.updated_at = now
    SicarRecord.objects.bulk_create(
        rows,
        batch_size=1000,
        update_conflicts=True,
        unique_fields=["car_number"],
        update_fields=UPSERT_FIELDS,
    )
    return len(rows)


def sync_geometry(geom):
    """Baixa do WFS os imóveis que tocam a área e grava no banco. Nunca
    levanta exceção: o que falhar vai em `SyncResult.ufs_failed`."""
    result = SyncResult()
    if not enabled() or geom is None:
        return result
    xmin, ymin, xmax, ymax = geom.extent
    if xmin == xmax or ymin == ymax:
        # Ponto (ou linha reta): o WFS não aceita retângulo sem área.
        eps = 1e-5
        xmin, ymin, xmax, ymax = xmin - eps, ymin - eps, xmax + eps, ymax + eps
    extent = (xmin, ymin, xmax, ymax)
    ufs = ufs_for_extent(extent)
    if not ufs:
        return result

    def fetch(uf):
        try:
            return uf, *fetch_extent(uf, extent), None
        except Exception as e:  # rede, HTTP, JSON inválido
            return uf, [], False, e

    # Só HTTP nas threads; a gravação no banco fica na thread da requisição.
    with ThreadPoolExecutor(max_workers=len(ufs)) as pool:
        fetched = list(pool.map(fetch, ufs))

    features = []
    for uf, uf_features, complete, error in fetched:
        if error is not None:
            logger.warning("SICAR WFS %s falhou: %s", uf, error)
            result.ufs_failed.append(uf)
            continue
        result.ufs_ok.append(uf)
        if not complete:
            result.ufs_partial.append(uf)
        features.extend(uf_features)

    try:
        result.saved = save_features(features)
    except Exception as e:
        logger.warning("SICAR WFS: falha ao gravar %s imóveis: %s", len(features), e)
        result.ufs_failed = sorted(set(result.ufs_failed) | set(result.ufs_ok))
        result.ufs_ok = []
    return result


def sync_car_number(car_number):
    """Atualiza no banco um imóvel pelo número do CAR. Devolve True se veio do
    WFS, False se não achou ou o serviço falhou (aí vale o que está no banco)."""
    if not enabled():
        return False
    try:
        return save_features(fetch_car_number(car_number)) > 0
    except Exception as e:
        logger.warning("SICAR WFS: falha ao buscar o CAR %s: %s", car_number, e)
        return False
