"""Imóveis do CAR de fora da base local (MA, PI, BA...) no mapa, como imagem
do WMS oficial do SICAR (geoserver.car.gov.br), por proxy.

O Tocantins continua vindo da base local em tiles vetoriais (colorido pelo
status). Para as demais UFs de `settings.SICAR_WFS_UFS`, o servidor pede o
tile ao WMS do SICAR e recolore: o WMS só entrega o estilo padrão (cinza com
contorno preto) e ignora SLD, então o cinza vira um véu quase transparente e
o contorno ganha a cor da camada. O status não vem na imagem.
"""

import io
import math
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from django.conf import settings
from django.core.cache import cache
from PIL import Image

from car_system.services import sicar_wfs

TILE_SIZE = 256
CACHE_SECONDS = 24 * 3600
# Cor do contorno (a mesma "outros" da legenda do CAR) e opacidades.
LINE_RGB = (74, 163, 223)
FILL_ALPHA = 18
# UFs que já estão no banco e aparecem pelos tiles vetoriais.
LOCAL_UFS = {"TO"}

EARTH = 6378137.0
ORIGIN = math.pi * EARTH


class CarWmsError(Exception):
    pass


def wms_ufs():
    return [uf for uf in sicar_wfs.configured_ufs() if uf not in LOCAL_UFS]


def tile_bounds_3857(z, x, y):
    size = 2 * ORIGIN / (2 ** z)
    return (x * size - ORIGIN, ORIGIN - (y + 1) * size, (x + 1) * size - ORIGIN, ORIGIN - y * size)


def tile_bounds_lonlat(z, x, y):
    n = 2 ** z

    def lat(row):
        return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * row / n))))

    return (x / n * 360 - 180, lat(y + 1), (x + 1) / n * 360 - 180, lat(y))


def ufs_for_tile(z, x, y):
    xmin, ymin, xmax, ymax = tile_bounds_lonlat(z, x, y)
    ufs = []
    for uf in wms_ufs():
        box = sicar_wfs.UF_BBOX.get(uf)
        if box is None or not (xmax < box[0] or xmin > box[2] or ymax < box[1] or ymin > box[3]):
            ufs.append(uf)
    return ufs


def wms_url():
    return settings.SICAR_WFS_URL.rsplit("/", 1)[0] + "/wms"


def _fetch_png(session, uf, bbox):
    params = {
        "service": "WMS",
        "version": "1.1.1",
        "request": "GetMap",
        "layers": f"sicar:sicar_imoveis_{uf.lower()}",
        "styles": "",
        "format": "image/png",
        "transparent": "true",
        "srs": "EPSG:3857",
        "width": TILE_SIZE,
        "height": TILE_SIZE,
        "bbox": ",".join(f"{v:.3f}" for v in bbox),
    }
    response = session.get(wms_url(), params=params, timeout=settings.SICAR_WFS_TIMEOUT)
    response.raise_for_status()
    if not response.headers.get("content-type", "").startswith("image/"):
        # GeoServer devolve erro como XML com status 200.
        raise CarWmsError(response.text[:200])
    return response.content


def recolor(png_bytes):
    """Cinza do WMS -> véu leve; contorno escuro -> cor da camada."""
    rgba = np.asarray(Image.open(io.BytesIO(png_bytes)).convert("RGBA"), dtype=np.float32)
    lum = rgba[..., :3].mean(axis=2)
    alpha = rgba[..., 3]
    # 0 no cinza do preenchimento (~170), 1 no preto do contorno.
    line = np.clip((150 - lum) / 150, 0, 1)
    out = np.zeros(rgba.shape, dtype=np.uint8)
    out[..., 0], out[..., 1], out[..., 2] = LINE_RGB
    out[..., 3] = np.where(alpha > 0, np.maximum(line * 255, FILL_ALPHA), 0).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def car_wms_tile(z, x, y):
    """PNG do tile (bytes) ou None quando o tile não toca nenhuma UF do WMS.
    Levanta CarWmsError se todas as UFs falharem."""
    ufs = ufs_for_tile(z, x, y)
    if not ufs:
        return None
    key = f"car-wms:{','.join(ufs)}:{z}:{x}:{y}"
    cached = cache.get(key)
    if cached is not None:
        return cached or None

    bbox = tile_bounds_3857(z, x, y)
    session = sicar_wfs.new_session()

    def fetch(uf):
        try:
            return recolor(_fetch_png(session, uf, bbox))
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=len(ufs)) as pool:
        fetched = list(pool.map(fetch, ufs))
    images = [img for img in fetched if img is not None]
    if not images:
        raise CarWmsError("O WMS do SICAR não respondeu.")
    complete = len(images) == len(fetched)

    tile = images[0]
    for img in images[1:]:
        tile = Image.alpha_composite(tile, img)
    if tile.getbbox() is None:
        content = b""  # nada desenhado: guarda vazio para não pedir de novo
    else:
        buf = io.BytesIO()
        tile.save(buf, "PNG", optimize=True)
        content = buf.getvalue()
    if complete:
        # Tile com alguma UF faltando não vai para o cache: tenta de novo depois.
        cache.set(key, content, CACHE_SECONDS)
    return content or None
