"""Área em metros no fuso UTM certo (SIRGAS 2000) para qualquer ponto do Brasil.

Antes toda área era calculada no fuso 22S (EPSG:31982), o do Tocantins. Longe
dele o UTM distorce: no oeste da Bahia o erro passa de 1%, no litoral do
Nordeste chega a ~8% e no Acre a ~11%. Aqui o fuso sai da longitude do
centro da geometria, como se faz em laudo (18S, no Acre, a 25S, em Fernando
de Noronha). Áreas no hemisfério norte (RR, AP) usam o mesmo fuso "S": a
falsa origem não muda a escala, então a área é a mesma.
"""

FIRST_ZONE, LAST_ZONE = 18, 25
# SIRGAS 2000 / UTM zona NS = EPSG 31960 + N (31978 = 18S ... 31985 = 25S).
EPSG_BASE = 31960


def utm_zone(lon):
    zone = int((lon + 180) // 6) + 1
    return max(FIRST_ZONE, min(LAST_ZONE, zone))


def utm_srid_for(geom):
    """SRID do fuso UTM SIRGAS 2000 onde cai o centro da geometria (lon/lat)."""
    xmin, _, xmax, _ = geom.extent
    return EPSG_BASE + utm_zone((xmin + xmax) / 2)


def area_m2(geom, srid=None):
    """Área em m² projetando no fuso `srid` (padrão: o da própria geometria)."""
    return geom.transform(srid or utm_srid_for(geom), clone=True).area
