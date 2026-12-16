"""Bases nacionais consultadas ao vivo fora do Tocantins.

PRODES, MapBiomas Alerta, SIGEF (INCRA) e processos minerários (SIGMINE/ANM)
são importados inteiros só para o Tocantins (o Brasil todo passaria de 3
milhões de polígonos no PRODES; o SIGEF e o SIGMINE, de centenas de mil). Para uma área em outro
estado, a análise busca na API só o que cai no retângulo da área, antes de
cruzar a camada, e grava no banco (upsert pela chave da feição), como o
SICAR (`car_system/services/sicar_wfs.py`). O banco vira cache: se a API
cair, a análise usa o que já está gravado e mostra um aviso.

As feições do Tocantins ficam de fora do filtro (já vêm da importação
semanal), então não há duplicata com a base importada."""
import logging
from dataclasses import dataclass
from typing import Callable

from django.conf import settings
from django.db import transaction

from car_system.services import sicar_wfs
from deforestation_fires.models import DeforestationMapbiomas, Prodes
from deforestation_fires.tasks.deforestation_mapbiomas_importer import (
    LAYER as MAPBIOMAS_LAYER,
    PROPERTIES as MAPBIOMAS_PROPERTIES,
    WFS_URL as MAPBIOMAS_URL,
    DeforestationMapbiomasImporter,
)
from deforestation_fires.tasks.prodes_importer import (
    PROPERTIES as PRODES_PROPERTIES,
    WFS_URL as PRODES_URL,
    ProdesImporter,
)
from gov.models import Sigef
from gov.tasks.sigef_importer import (
    GEOPORTAL_URL as SIGEF_URL,
    PROPERTIES as SIGEF_PROPERTIES,
    SIGEF_LAYER,
    TOCANTINS_IBGE,
    SigefImporter,
)
from kernel.service.arcgis import normalize_columns
from kernel.service.wfs import fetch_wfs
from state_layers import national_sources
from state_layers.models import MiningProcess
from state_layers.tasks.importers import MiningProcessImporter

logger = logging.getLogger(__name__)

# UFs importadas inteiras (não precisam de consulta ao vivo).
BULK_UFS = {"TO"}
# Acima disso (área do tamanho de vários municípios) o resto fica com o que
# já está no banco.
MAX_FEATURES = 20000
PAGE_SIZE = 5000


@dataclass
class LiveLayer:
    model: type
    importer: type
    label: str  # nome no aviso ao usuário
    source: str  # gravado em `source` das feições trazidas ao vivo
    fetchers: tuple  # funções (extent) -> GeoDataFrame em SIRGAS 2000
    hash_id: Callable  # chave única (coluna hash_id) de uma feição


def _bbox_cql(extent, geom_field="geom"):
    xmin, ymin, xmax, ymax = extent
    return f"BBOX({geom_field},{xmin},{ymin},{xmax},{ymax},'EPSG:4674')"


def _prodes_fetcher(workspace, not_tocantins):
    def fetch(extent):
        return fetch_wfs(
            PRODES_URL.format(workspace=workspace),
            f"{workspace}:yearly_deforestation",
            cql_filter=f"{_bbox_cql(extent)} AND {not_tocantins}",
            properties=PRODES_PROPERTIES,
            sort_by="fid",
            page_size=PAGE_SIZE,
            allow_empty=True,
        )
    return fetch


def _mapbiomas_fetch(extent):
    return fetch_wfs(
        MAPBIOMAS_URL,
        MAPBIOMAS_LAYER,
        cql_filter=f"{_bbox_cql(extent)} AND states NOT LIKE '%TOCANTINS%'",
        properties=MAPBIOMAS_PROPERTIES,
        sort_by="alert_code",
        page_size=PAGE_SIZE,
        allow_empty=True,
    )


def _sigef_fetch(extent):
    return fetch_wfs(
        SIGEF_URL,
        SIGEF_LAYER,
        cql_filter=f"{_bbox_cql(extent, 'geometry')} AND uf_id<>{TOCANTINS_IBGE}",
        properties=SIGEF_PROPERTIES,
        sort_by="parcela_codigo",
        page_size=PAGE_SIZE,
        allow_empty=True,
    )


def _mining_fetch(extent):
    return normalize_columns(national_sources.fetch_mining(where="UF<>'TO'", extent=extent, allow_empty=True))


LIVE_LAYERS = {
    Prodes: LiveLayer(
        model=Prodes,
        importer=ProdesImporter,
        label="PRODES (INPE)",
        source="Prodes (consulta ao vivo)",
        fetchers=(
            # Cada monitoramento grafa o estado de um jeito (ver prodes_importer).
            _prodes_fetcher("prodes-cerrado-nb", "state<>'TOCANTINS'"),
            _prodes_fetcher("prodes-legal-amz", "state<>'TO'"),
        ),
        hash_id=lambda row: row.get("uuid"),
    ),
    DeforestationMapbiomas: LiveLayer(
        model=DeforestationMapbiomas,
        importer=DeforestationMapbiomasImporter,
        label="MapBiomas Alerta",
        source="MapBiomas Alerta (consulta ao vivo)",
        fetchers=(_mapbiomas_fetch,),
        # A importação do TO deixa hash_id vazio; aqui ele vira a chave do upsert.
        hash_id=lambda row: f"mb:{row.get('alert_code')}" if row.get("alert_code") else None,
    ),
    Sigef: LiveLayer(
        model=Sigef,
        importer=SigefImporter,
        label="SIGEF (INCRA)",
        source="SIGEF (consulta ao vivo)",
        fetchers=(_sigef_fetch,),
        hash_id=lambda row: row.get("parcela_codigo"),
    ),
    MiningProcess: LiveLayer(
        model=MiningProcess,
        importer=MiningProcessImporter,
        label="cadastro de processos minerários (SIGMINE/ANM)",
        source="SIGMINE (consulta ao vivo)",
        fetchers=(_mining_fetch,),
        hash_id=lambda row: row.get("processo"),
    ),
}


def enabled():
    return bool(getattr(settings, "LIVE_LAYERS_ENABLED", True))


def _extent(geom):
    xmin, ymin, xmax, ymax = geom.extent
    if xmin == xmax or ymin == ymax:
        eps = 1e-5  # ponto: o filtro não aceita retângulo sem área
        xmin, ymin, xmax, ymax = xmin - eps, ymin - eps, xmax + eps, ymax + eps
    return xmin, ymin, xmax, ymax


def needs_live(geom):
    """A área toca algum estado que não é importado inteiro?"""
    ufs = sicar_wfs.ufs_for_extent(_extent(geom), list(sicar_wfs.uf_shapes()))
    return any(uf not in BULK_UFS for uf in ufs)


def _save(live, rows):
    importer = live.importer()
    instances = {}
    for row in rows:
        key = live.hash_id(row)
        if not key or row.get("geometry") is None:
            continue
        instance = importer._build_instance(row, None)
        instance.source = live.source
        instance.hash_id = str(key)[:64]
        if instance.usable_geometry is not None:
            instances[instance.hash_id] = instance
    if not instances:
        return 0
    fields = [
        f.name for f in live.model._meta.concrete_fields
        if not f.primary_key and f.name not in ("hash_id", "created_at", "created_by")
    ]
    # Ordem fixa: duas análises gravando as mesmas feições não entram em deadlock.
    ordered = [instances[k] for k in sorted(instances)]
    with transaction.atomic():
        live.model.objects.bulk_create(
            ordered, batch_size=1000, update_conflicts=True, unique_fields=["hash_id"], update_fields=fields,
        )
    return len(ordered)


def sync_geometry(model, geom):
    """Traz da API as feições da camada `model` no retângulo de `geom`.
    Devolve um aviso (texto) quando a API falhou ou a área é grande demais;
    nunca levanta exceção."""
    live = LIVE_LAYERS.get(model)
    if live is None or geom is None or not enabled() or not needs_live(geom):
        return None
    extent = _extent(geom)
    rows, partial = [], False
    try:
        for fetch in live.fetchers:
            df = fetch(extent)
            if len(df) > MAX_FEATURES:
                df, partial = df.iloc[:MAX_FEATURES], True
            rows.extend(r for _, r in df.iterrows())
    except Exception as exc:  # rede, HTTP, JSON
        logger.warning("Consulta ao vivo de %s falhou: %s", live.label, exc)
        return (f"Não foi possível consultar o {live.label} atualizado para esta área (serviço fora do ar "
                "ou lento). A análise usou o que já está guardado na plataforma, que pode estar incompleto.")
    try:
        _save(live, rows)
    except Exception as exc:
        logger.warning("Consulta ao vivo de %s: falha ao gravar %s feições: %s", live.label, len(rows), exc)
        return (f"Não foi possível guardar o {live.label} desta área; a análise usou o que já estava "
                "na plataforma, que pode estar incompleto.")
    if partial:
        return (f"A área é grande demais para trazer todo o {live.label} na hora; parte veio da base "
                "guardada na plataforma.")
    return None
