"""Camadas federais lidas por API, do Brasil todo (ver `state_layers/models.py`).

Usam o mesmo `Source` das bases estaduais (`state_layers/sources.py`): de
onde baixar, como filtrar e como transformar a feição nos campos do Model.
Endereços testados em 16/12/2026; todos públicos, sem login.

- INDE (`geoservicos.inde.gov.br`): embargos do ICMBio, Cadastro Nacional de
  Unidades de Conservação (CNUC/MMA) e cavernas do CANIE (CECAV/ICMBio).
- SFB (`sistemas.florestal.gov.br`): Cadastro Nacional de Florestas Públicas.
- ANM (`geo.anm.gov.br`): processos minerários do SIGMINE.
- INCRA (`geoportal.incra.gov.br`): parcelas certificadas do SIGEF.

Como nas estaduais, nome de pessoa, CPF/CNPJ e titulares não são gravados."""
import unicodedata

from kernel.service.arcgis import fetch_arcgis_layer, pick
from state_layers.sources import UC_SOURCES, Source, date_br, join, number, text

INDE_WFS = "https://geoservicos.inde.gov.br/geoserver/ows"
SFB_WFS = "https://sistemas.florestal.gov.br/geoserver/ows"
SIGMINE_LAYER = "https://geo.anm.gov.br/arcgis/rest/services/SIGMINE/dados_anm/MapServer/0"
INCRA_WFS = "https://geoportal.incra.gov.br/geoserver/ows"
SIGEF_LAYER = "geonode:sigef_geo"

# Camadas da INDE e do SFB que mudam de nome a cada atualização (o CNUC
# carrega a data no nome). Ao trocar, conferir os campos usados abaixo.
CNUC_LAYER = "MMA:cnuc_2026_03"
CNFP_LAYER = "snif:cnfp_2025"
CANIE_LAYER = "ICMBio:canie_052026_p"

# Área de influência provisória de cavidade natural subterrânea (Resolução
# CONAMA 347/2004, art. 4º, § 3º): 250 m em torno da projeção da caverna.
CAVE_RADIUS_M = 250

UF_BY_NAME = {
    "ACRE": "AC", "ALAGOAS": "AL", "AMAPA": "AP", "AMAZONAS": "AM", "BAHIA": "BA",
    "CEARA": "CE", "DISTRITO FEDERAL": "DF", "ESPIRITO SANTO": "ES", "GOIAS": "GO",
    "MARANHAO": "MA", "MATO GROSSO": "MT", "MATO GROSSO DO SUL": "MS", "MINAS GERAIS": "MG",
    "PARA": "PA", "PARAIBA": "PB", "PARANA": "PR", "PERNAMBUCO": "PE", "PIAUI": "PI",
    "RIO DE JANEIRO": "RJ", "RIO GRANDE DO NORTE": "RN", "RIO GRANDE DO SUL": "RS",
    "RONDONIA": "RO", "RORAIMA": "RR", "SANTA CATARINA": "SC", "SAO PAULO": "SP",
    "SERGIPE": "SE", "TOCANTINS": "TO",
}


def uf_code(name):
    """"Minas Gerais" / "MINAS GERAIS" / "MG" → "MG"; desconhecido → ""."""
    raw = unicodedata.normalize("NFKD", text(name)).encode("ascii", "ignore").decode().upper().strip()
    if len(raw) == 2 and raw in UF_BY_NAME.values():
        return raw
    return UF_BY_NAME.get(raw, "")


def uf_codes(names):
    """"MINAS GERAIS, RIO DE JANEIRO, SÃO PAULO" → ["MG", "RJ", "SP"]."""
    return [code for code in (uf_code(part) for part in text(names).split(",")) if code]


# --- Embargos do ICMBio ------------------------------------------------------

def _icmbio_embargo(r):
    numero, serie = text(pick(r, "numero_emb")), text(pick(r, "serie"))
    return {
        "uf": uf_code(pick(r, "uf")),
        "term_number": f"{numero}-{serie}" if numero and serie else numero,
        "infraction_notice": text(pick(r, "numero_ai")),
        "process_number": text(pick(r, "processo")),
        "embargo_date": date_br(pick(r, "data")) or text(pick(r, "ano")),
        "municipality": text(pick(r, "municipio")),
        "conservation_unit": text(pick(r, "nome_uc")),
        "description": join(pick(r, "desc_inf_1"), pick(r, "tipo_infra")),
        "sanction": text(pick(r, "desc_san_1")),
        "situation": text(pick(r, "julgamento")) or "Embargado",
    }


ICMBIO_EMBARGO_SOURCES = [
    Source("BR", "ICMBio", "ICMBio: áreas embargadas (INDE)", "wfs", INDE_WFS, "ICMBio:embargos_icmbio",
           _icmbio_embargo),
]


# --- Unidades de conservação do CNUC -----------------------------------------

def _state_uc_ufs():
    """UFs cujas UCs estaduais já vêm do próprio órgão estadual."""
    return {src.uf for src in UC_SOURCES}


def _keep_cnuc(r):
    """Sem duplicar o que já tem base própria: as UCs só do Tocantins (bases
    do Naturatins) e as estaduais dos estados com API (`UC_SOURCES`)."""
    ufs = uf_codes(r.get("uf"))
    if ufs and set(ufs) == {"TO"}:
        return False
    if text(r.get("esfera")).lower() == "estadual" and ufs and set(ufs) <= _state_uc_ufs():
        return False
    return True


def _cnuc(r):
    return {
        "cnuc_code": text(pick(r, "cd_cnuc")),
        "name": text(pick(r, "nome_uc")),
        "category": text(pick(r, "categoria")),
        "group": text(pick(r, "grupo")),
        "sphere": text(pick(r, "esfera")),
        "managing_agency": text(pick(r, "org_gestor")),
        "ufs": ", ".join(uf_codes(pick(r, "uf"))),
        "legal_act": text(pick(r, "cria_ato")),
    }


CNUC_SOURCES = [
    Source("BR", "MMA (CNUC)", "MMA: Cadastro Nacional de UCs (CNUC)", "wfs", INDE_WFS, CNUC_LAYER, _cnuc,
           keep=_keep_cnuc),
]


# --- Florestas públicas (CNFP) -----------------------------------------------

# Terras indígenas e UCs do CNFP já estão nas bases da FUNAI, do CNUC e dos
# estados; aqui ficam as florestas não destinadas, assentamentos, áreas
# militares e outras destinações.
CNFP_SKIP = ("terra indigena", "unidade de conservacao")


def _fold(value):
    return unicodedata.normalize("NFKD", text(value)).encode("ascii", "ignore").decode().lower()


def _cnfp(r):
    return {
        "uf": uf_code(pick(r, "uf")),
        "agency": text(pick(r, "orgao")),
        "code": text(pick(r, "codigo")),
        "name": text(pick(r, "nome")),
        "legend": text(pick(r, "legenda")),
        "category": text(pick(r, "categoria")),
        "forest_type": text(pick(r, "tipo")),
        "government": text(pick(r, "governo")).capitalize(),
        "stage": text(pick(r, "estagio")).capitalize(),
        "municipality": text(pick(r, "municipio")).title(),
        "biome": text(pick(r, "bioma")).capitalize(),
        "declared_area_ha": number(pick(r, "area_ha")),
    }


CNFP_SOURCES = [
    # O GeoServer do SFB só entrega GML e a camada não tem campo único para
    # ordenar: vem inteira numa requisição (cerca de 21 mil feições).
    Source("BR", "SFB", "SFB: Cadastro Nacional de Florestas Públicas", "wfs_gml", SFB_WFS, CNFP_LAYER, _cnfp,
           keep=lambda r: not any(_fold(r.get("legenda")).startswith(skip) for skip in CNFP_SKIP)),
]


# --- Cavernas (CANIE) --------------------------------------------------------

def _cave(r):
    return {
        "uf": uf_code(pick(r, "estado")),
        "canie_number": text(pick(r, "num_canie")),
        "name": text(pick(r, "nome")),
        "municipality": text(pick(r, "municipio")),
        "validation": text(pick(r, "nvl_valida")),
    }


CAVE_SOURCES = [
    Source("BR", "CECAV/ICMBio", "CECAV: Cadastro Nacional de Cavernas (CANIE)", "wfs", INDE_WFS, CANIE_LAYER,
           _cave, buffer_m=CAVE_RADIUS_M),
]


# --- Processos minerários (SIGMINE) ------------------------------------------

def mining_fields(r):
    """Campos do `MiningProcess` a partir da feição normalizada do SIGMINE.
    `nome` (titular) fica de fora: pode ser pessoa física."""
    return {
        "process": text(pick(r, "processo")),
        "phase": text(pick(r, "fase")).capitalize(),
        "substance": text(pick(r, "subs")).capitalize(),
        "use": text(pick(r, "uso")),
        "uf": text(pick(r, "uf")).upper()[:2],
        "last_event": text(pick(r, "ult_evento")),
        "declared_area_ha": number(pick(r, "area_ha")),
    }


def fetch_mining(where="1=1", extent=None, allow_empty=False):
    return fetch_arcgis_layer(SIGMINE_LAYER, where=where, extent=extent, allow_empty=allow_empty)
