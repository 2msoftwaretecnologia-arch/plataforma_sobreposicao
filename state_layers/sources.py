"""Camadas públicas dos órgãos ambientais estaduais, por tema.

Cada `Source` é uma camada de um estado: de onde baixar (WFS de GeoServer ou
ArcGIS REST), como filtrar e como transformar uma feição nos campos do
Model (ver `state_layers/models.py`). Endereços testados em 14/12/2026 (RJ em
16/12/2026); todos públicos, sem login. A SEMA-MT exige uma `authkey`, que ela
mesma publica no site para conexão ao Geoportal (ver `SEMA_MT_AUTHKEY`).

Os mapeadores recebem a feição com os nomes de campo normalizados
(`kernel.service.arcgis.normalize_columns`: minúsculas, sem acento) e só
devolvem o que a análise usa — nunca nome de pessoa, CPF/CNPJ, telefone ou
e-mail, mesmo quando a camada publica."""
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Callable, Optional

import pandas as pd
from django.conf import settings
from shapely.geometry import MultiPolygon

from kernel.service.arcgis import fetch_arcgis_layer, normalize_columns, pick
from kernel.service.wfs import fetch_wfs, fetch_wfs_gml

# Página grande: os GeoServers estaduais aceitam (limites de 100 mil a
# milhões por requisição) e menos páginas = menos risco de repetir/pular
# feição quando a camada não tem ordenação estável.
WFS_PAGE_SIZE = 50000

GO_WFS = "https://siga.meioambiente.go.gov.br/geoserver/ows"
MG_WFS = "https://geoserver.meioambiente.mg.gov.br/ows"
SC_WFS = "https://geo.ima.sc.gov.br/geoserver/wfs"
ES_WFS = "https://ide.geobases.es.gov.br/geoserver/wfs"
RO_WFS = "https://geoportal.sedam.ro.gov.br/geoserver/ows"
MT_WFS = "https://geo.sema.mt.gov.br/geoserver/ows"
CE_WFS = "https://geoservicos.inde.gov.br/geoserver/SEMACECE/ows"
SP_WFS = "https://datageo.ambiente.sp.gov.br/geoserver/datageo/wfs"
BA_WFS = "https://mapageobahia.inema.ba.gov.br/geoserver/wfs"
PR_WFS = "https://geoserver.pr.gov.br/geoserver/wfs"
PA_WFS = "https://car.semas.pa.gov.br/geoserver/ows"
AM_WFS = "https://sistemas.ipaam.am.gov.br/geoserver/ows"
PB_WFS = "https://sig.sudema.pb.gov.br/geoserver/wfs"

MS_ARCGIS = "https://www.pinms.ms.gov.br/arcgis/rest/services/IMASUL"
DF_ARCGIS = "https://onda.ibram.df.gov.br/server/rest/services"
PR_ARCGIS = "https://geopr.iat.pr.gov.br/server/rest/services/00_PUBLICACOES"
RJ_ARCGIS = "https://geoportal.inea.rj.gov.br/server/rest/services"

# Ano a partir do qual o Painel Verde de SP publica uma camada por ano.
SP_FIRST_YEAR = 2019


def sema_mt_params():
    # Chave pública divulgada pela SEMA-MT em
    # http://www.sema.mt.gov.br/transparencia/index.php/sistemas/simgeo
    # ("Caso queira acessar os dados do Geoportal diretamente no seu
    # computador..."). Se a SEMA trocar, basta ajustar SEMA_MT_AUTHKEY no .env.
    return {"authkey": settings.SEMA_MT_AUTHKEY}


@dataclass
class Source:
    uf: str
    agency: str
    label: str  # gravado em `source`; identifica a camada (máx. 100 caracteres)
    kind: str  # "wfs", "wfs_gml" (servidor sem GeoJSON) ou "arcgis"
    url: str
    layer: str = ""  # typeName do WFS (no ArcGIS a URL já é a camada)
    mapper: Callable = None
    cql: Optional[str] = None  # filtro no servidor (WFS)
    where: str = "1=1"  # filtro no servidor (ArcGIS)
    keep: Optional[Callable] = None  # filtro local, por feição normalizada
    extra_params: Callable = dict
    paged: bool = True  # False: o servidor recusa startIndex (vem tudo numa requisição)
    buffer_m: Optional[float] = None  # camada de pontos: vira círculo com este raio (metros)

    def fetch(self):
        if self.kind == "wfs":
            df = fetch_wfs(
                self.url, self.layer, cql_filter=self.cql,
                extra_params=self.extra_params(), page_size=WFS_PAGE_SIZE, paged=self.paged,
            )
            df = normalize_columns(df)
        elif self.kind == "wfs_gml":
            df = fetch_wfs_gml(self.url, self.layer, extra_params=self.extra_params(), page_size=WFS_PAGE_SIZE)
            df = normalize_columns(df.to_crs(epsg=SRID) if df.crs is not None else df)
        else:
            df = fetch_arcgis_layer(self.url, where=self.where)
        df = df[df.geometry.notna()]
        if self.buffer_m:
            df = buffer_points(df, self.buffer_m)
        df = df.set_geometry(df.geometry.map(polygonal))
        df = df[df.geometry.notna() & ~df.geometry.is_empty]
        if self.keep is not None and not df.empty:
            df = df[df.apply(self.keep, axis=1)]
        return df


# --- Conversões --------------------------------------------------------------

SRID = 4674
# Policônica do Brasil (SIRGAS 2000): metros, serve para o país todo.
BRAZIL_METRIC_EPSG = 5880


def buffer_points(df, radius_m):
    """Pontos (cavernas) viram círculos de `radius_m` metros, em SIRGAS 2000."""
    if df.empty:
        return df
    crs = df.crs or f"EPSG:{SRID}"
    circles = df.set_crs(crs, allow_override=True).geometry.to_crs(epsg=BRAZIL_METRIC_EPSG)
    circles = circles.buffer(radius_m, resolution=16).to_crs(epsg=SRID)
    return df.set_geometry(circles.values).set_crs(epsg=SRID, allow_override=True)


def polygonal(geom):
    """Só a parte de área: coleções mistas (polígono + linha/ponto, que
    algumas camadas publicam) viram MultiPolygon; sem área, None."""
    if geom is None or geom.geom_type in ("Polygon", "MultiPolygon"):
        return geom
    parts = []
    for part in getattr(geom, "geoms", []):
        if part.geom_type == "Polygon":
            parts.append(part)
        elif part.geom_type == "MultiPolygon":
            parts.extend(part.geoms)
    return MultiPolygon(parts) if parts else None


def text(value):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    value = str(value).replace("\r", " ").replace("\n", " ").strip()
    if "Ã" in value or "Â" in value:
        # Texto UTF-8 lido como latin1 e gravado de novo (camadas do IPAAM).
        try:
            value = value.encode("latin1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return re.sub(r"\s{2,}", " ", value)


def join(*parts, sep=" — "):
    seen, out = set(), []
    for part in map(text, parts):
        if part and part.lower() not in seen:
            seen.add(part.lower())
            out.append(part)
    return sep.join(out)


def number(value):
    """Aceita 12.5, "12.5", "1.500,00", "0,2236", "589.611,28"."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return None if pd.isna(value) else float(value)
    raw = re.sub(r"[^\d,.\-]", "", str(value))
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    try:
        return float(raw)
    except ValueError:
        return None


_DATE_PATTERNS = (
    (re.compile(r"^(\d{4})-(\d{2})-(\d{2})"), (1, 2, 3)),  # ISO
    (re.compile(r"^(\d{2})/(\d{2})/(\d{4})"), (3, 2, 1)),  # dd/mm/aaaa
    (re.compile(r"^(\d{2})-(\d{2})-(\d{4})"), (3, 2, 1)),  # dd-mm-aaaa
)


def date_br(value):
    """Data em dd/mm/aaaa. Aceita milissegundos desde 1970 (ArcGIS), ISO e
    dd/mm/aaaa; o que não reconhecer volta vazio."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.strftime("%d/%m/%Y")
    if isinstance(value, (int, float)) or re.fullmatch(r"-?\d{10,13}(\.0)?", str(value).strip()):
        try:
            return datetime.fromtimestamp(float(value) / 1000, tz=timezone.utc).strftime("%d/%m/%Y")
        except (ValueError, OverflowError, OSError):
            return ""
    raw = str(value).strip()
    for pattern, (y, m, d) in _DATE_PATTERNS:
        match = pattern.match(raw)
        if match:
            return f"{match.group(d)}/{match.group(m)}/{match.group(y)}"
    return ""


def municipality_from_ibge(code):
    from authentication.municipios import nome_municipio
    return nome_municipio(text(code))


# --- Embargos ----------------------------------------------------------------

def _go_embargo(r):
    return {
        "term_number": text(pick(r, "codigo", "codigo_infracao")),
        "process_number": text(pick(r, "codigo_processo")),
        "embargo_date": date_br(pick(r, "data_criacao")),
        "municipality": text(pick(r, "municipio_nome")),
        "description": join(pick(r, "categoria"), pick(r, "sub_categoria"), pick(r, "infracao")),
        "situation": "Embargado",
        "declared_area_ha": number(pick(r, "area")),
    }


def _ms_embargo(r):
    return {
        "term_number": text(pick(r, "numero_termo", "ai")),
        "process_number": "",
        "embargo_date": date_br(pick(r, "data_lavradura")),
        "municipality": text(pick(r, "municipio")),
        "description": join(pick(r, "motivo_autuacao"), f"CAR-MS {text(pick(r, 'carms'))}" if pick(r, "carms") else ""),
        "situation": text(pick(r, "tipo_penalidade")),
        "declared_area_ha": number(pick(r, "area_ha")),
    }


def _mg_embargo(r):
    return {
        "term_number": text(pick(r, "num_ai")),
        "process_number": text(pick(r, "num_ato_fi")),
        "embargo_date": date_br(pick(r, "data_fisca")),
        "municipality": text(pick(r, "local_fisc")),
        "description": join(pick(r, "atividade_"), pick(r, "descricao_")),
        "situation": join(pick(r, "penalidade"), pick(r, "outras_pen"), sep="; "),
        "declared_area_ha": None,
    }


def _sc_embargo(r):
    numero = text(pick(r, "embargo_numero"))
    serie = text(pick(r, "embargo_serie"))
    return {
        "term_number": f"{numero}-{serie}" if numero and serie else numero,
        "process_number": text(pick(r, "processo_numero")),
        "embargo_date": date_br(pick(r, "infracao_data")),
        "municipality": text(pick(r, "municipio", "aia_municipio")),
        "description": join(pick(r, "embargo_texto"), pick(r, "infracao_descricao")),
        "situation": text(pick(r, "esta_vigente")).capitalize(),
        "declared_area_ha": None,
    }


def _es_embargo(r):
    m2 = number(pick(r, "area_m2"))
    return {
        "term_number": text(pick(r, "n_iuf_embg")),
        "process_number": text(pick(r, "processo")),
        "embargo_date": date_br(pick(r, "iuf_data", "dt_vistor")),
        "municipality": text(pick(r, "municipio")),
        "description": join(pick(r, "tp_infrac"), pick(r, "item"), pick(r, "subitem")),
        "situation": "Embargado",
        "declared_area_ha": m2 / 10000 if m2 else None,
    }


def _ro_embargo(r):
    origem = text(pick(r, "origem"))
    return {
        "term_number": text(pick(r, "num_embarg", "termo_emba", "id_cadast")),
        "process_number": text(pick(r, "proc_sei", "num_bo_boa")),
        "embargo_date": date_br(pick(r, "data")),
        "municipality": text(pick(r, "municipio")).title(),
        "description": join(
            pick(r, "descric", "descric1", "assunto"),
            pick(r, "enquad_aut", "enqua_boa"),
            "registro do Batalhão de Polícia Ambiental" if origem == "BPA" else "",
        ),
        "situation": "Embargo ativo",
        "declared_area_ha": number(pick(r, "area")),
    }


def _mt_embargo_siga(r):
    return {
        "term_number": text(pick(r, "numero_termo_embargo", "numero_auto_infracao")),
        "process_number": text(pick(r, "numero_processo")),
        "embargo_date": date_br(pick(r, "data_do_auto")),
        "municipality": text(pick(r, "municipio_do_dano")),
        "description": join(pick(r, "tipo"), pick(r, "subtipo"), pick(r, "atividade")),
        "situation": join("Embargado", pick(r, "situacao"), sep=" — "),
        "declared_area_ha": number(pick(r, "area_ha", "area")),
    }


def _mt_embargo_sema(r):
    return {
        "term_number": text(pick(r, "t_embargo")),
        "process_number": text(pick(r, "n_processo")),
        "embargo_date": date_br(pick(r, "dat_lavrat")),
        "municipality": "",
        "description": join(pick(r, "dano"), f"desmate de {text(pick(r, 'ano_desmat'))}" if pick(r, "ano_desmat") else ""),
        "situation": "Embargado",
        "declared_area_ha": number(pick(r, "area_ha")),
    }


def _ce_embargo(r):
    termo = text(pick(r, "termo"))
    return {
        "term_number": termo,
        "process_number": text(pick(r, "auto")),
        # O ano está no começo do número do termo (ex.: 202211241-TRM).
        "embargo_date": termo[:4] if re.match(r"^20\d{2}", termo) else "",
        "municipality": text(pick(r, "municipio")),
        "description": "Termo de embargo da SEMACE",
        "situation": "Embargado",
        "declared_area_ha": number(pick(r, "area_ha")),
    }


EMBARGO_SOURCES = [
    Source("GO", "SEMAD-GO", "GO — SEMAD (SIGA-GO): áreas embargadas", "wfs", GO_WFS,
           "geonode:vw_embargo_ina_sga_poligono_publico", _go_embargo),
    Source("MS", "IMASUL", "MS — IMASUL: áreas embargadas", "arcgis",
           f"{MS_ARCGIS}/areas_embargadas_transparencia/FeatureServer/21", mapper=_ms_embargo),
    Source("MG", "SEMAD-MG (SISEMA)", "MG — SISEMA: áreas embargadas", "wfs", MG_WFS,
           "IDE:ide_2304_mg_areas_embargadas_sisema_pol", _mg_embargo),
    Source("SC", "IMA-SC", "SC — IMA: embargos (GAIA)", "wfs", SC_WFS, "ima:gaia_embargos", _sc_embargo),
    Source("ES", "IDAF-ES", "ES — IDAF: áreas fiscalizadas com embargo", "wfs", ES_WFS,
           "geonode:idaf_gelcof_fiscalizacao_area", _es_embargo, cql="n_iuf_embg IS NOT NULL"),
    Source("RO", "SEDAM-RO", "RO — SEDAM: embargos ativos", "wfs", RO_WFS,
           "copam:embargos_ativos_mv_public", _ro_embargo),
    Source("MT", "SEMA-MT", "MT — SEMA (SIGA): áreas embargadas", "wfs", MT_WFS,
           "Geoportal:AREA_EMBARGADA_SIGA_POLIGONO", _mt_embargo_siga, extra_params=sema_mt_params),
    Source("MT", "SEMA-MT", "MT — SEMA: áreas embargadas (cadastro anterior)", "wfs", MT_WFS,
           "Geoportal:AREAS_EMBARGADAS_SEMA", _mt_embargo_sema, extra_params=sema_mt_params),
    Source("CE", "SEMACE", "CE — SEMACE: termos de embargo 2012-2023", "wfs", CE_WFS,
           "SEMACECE:termo_embargo_poligono_20122023", _ce_embargo),
]


# --- Autorizações de supressão -----------------------------------------------

def _go_asv(r):
    return {
        "authorization_type": join("Conversão do uso do solo (ASV)", pick(r, "tipolicenca")),
        "number": "",
        "process_number": text(pick(r, "numero_processo")),
        "issue_date": date_br(pick(r, "dataemissaolicenca")),
        "expiry_date": date_br(pick(r, "datavalidadelicenca")),
        "municipality": municipality_from_ibge(pick(r, "municipioibge")),
        "car_number": "",
        "authorized_area_ha": None,
        "situation": "Emitida" if pick(r, "dataemissaolicenca") else "",
        "purpose": text(pick(r, "descricaoatividade")),
    }


def _ms_asv(r):
    return {
        "authorization_type": "Autorização de supressão vegetal (ASV)",
        "number": text(pick(r, "num_autorizacao")),
        "process_number": text(pick(r, "num_processo")),
        "issue_date": date_br(pick(r, "data_expedicao")),
        "expiry_date": date_br(pick(r, "data_validade")),
        "municipality": text(pick(r, "municipio")).title(),
        "car_number": text(pick(r, "car")),
        "authorized_area_ha": number(pick(r, "area_informada")),
        "situation": join(pick(r, "status_licenca"), pick(r, "validade_licenca"), sep=" — "),
        "purpose": text(pick(r, "tipo_empreendimento")),
    }


def _mg_ief(r):
    return {
        "authorization_type": text(pick(r, "modalidade")) or "Intervenção ambiental autorizada",
        "number": "",
        "process_number": text(pick(r, "n_processo")),
        "issue_date": date_br(pick(r, "data_publi")),
        "expiry_date": "",
        "municipality": text(pick(r, "municipio")),
        "car_number": "",
        "authorized_area_ha": number(pick(r, "area_autor")),
        "situation": "Deferida",
        "purpose": join(pick(r, "autorizado"), f"bioma {text(pick(r, 'bioma')).lower()}" if pick(r, "bioma") else "", sep="; "),
    }


def _mg_feam(r):
    return {
        "authorization_type": text(pick(r, "modalidade")) or "Intervenção ambiental autorizada",
        "number": text(pick(r, "n_proc_lic")),
        "process_number": text(pick(r, "n_proc_aia")),
        "issue_date": "",
        "expiry_date": "",
        "municipality": "",
        "car_number": "",
        "authorized_area_ha": number(pick(r, "area_autor")),
        "situation": text(pick(r, "regularid")),
        "purpose": text(pick(r, "fitofision")),
    }


def _sp_suppression(r):
    return {
        "authorization_type": text(pick(r, "dado")) or "Supressão autorizada",
        "number": text(pick(r, "num_referencia")),
        "process_number": "",
        # A data publicada vem corrompida ("0214 -May 6 4:1"); vale o ano.
        "issue_date": text(pick(r, "ano_referencia")),
        "expiry_date": "",
        "municipality": text(pick(r, "municipio")).title(),
        "car_number": "",
        "authorized_area_ha": number(pick(r, "areaha")),
        "situation": text(pick(r, "situacao_status")),
        "purpose": join(pick(r, "tipointervencao"), pick(r, "tipoarea"), sep="; "),
    }


def _ba_asv(r):
    return {
        "authorization_type": "Autorização de supressão de vegetação (ASV)",
        "number": f"Portaria {text(pick(r, 'portaria'))}" if pick(r, "portaria") else "",
        "process_number": text(pick(r, "processo")),
        "issue_date": date_br(pick(r, "dtportaria")),
        "expiry_date": "",
        "municipality": "",
        "car_number": "",
        "authorized_area_ha": number(pick(r, "area")),
        "situation": "Emitida",
        "purpose": text(pick(r, "objetivo")),
    }


def _mt_title(r):
    return {
        "authorization_type": text(pick(r, "modelo")) or text(pick(r, "objetivo")),
        "number": text(pick(r, "titulo")),
        "process_number": text(pick(r, "processo")),
        "issue_date": date_br(pick(r, "ativacao")),
        "expiry_date": date_br(pick(r, "vencimento")),
        "municipality": "",
        "car_number": "",
        "authorized_area_ha": number(pick(r, "area_ha")),
        "situation": text(pick(r, "situacao")),
        "purpose": text(pick(r, "objetivo")),
    }


def _ro_codef(r):
    return {
        "authorization_type": "Autorização de supressão de vegetação (ASV)",
        "number": "",
        "process_number": "",
        "issue_date": "",
        "expiry_date": "",
        "municipality": "",
        "car_number": text(pick(r, "car")),
        "authorized_area_ha": None,
        "situation": "",
        "purpose": "",
    }


def _pr_asv(r):
    return {
        "authorization_type": text(pick(r, "tipo_area")) or "Autorização de supressão de vegetação (ASV)",
        "number": text(pick(r, "num_autorizacao")),
        "process_number": "",
        "issue_date": date_br(pick(r, "dat_validade_inicio")),
        "expiry_date": date_br(pick(r, "dat_validade_fim")),
        "municipality": "",
        "car_number": text(pick(r, "cod_imovel")),
        "authorized_area_ha": None,
        "situation": "",
        "purpose": text(pick(r, "nom_atividade")),
    }


def _sp_suppression_sources():
    return [
        Source("SP", "SEMIL-SP (CETESB)", f"SP — Painel Verde: supressão autorizada {year}", "wfs", SP_WFS,
               f"datageo:VWM_PAINEL_VERDE_SUPRESSAO_CFA_{year}_POL", _sp_suppression, paged=False)
        for year in range(SP_FIRST_YEAR, date.today().year + 1)
    ]


def suppression_sources():
    return [
        Source("GO", "SEMAD-GO", "GO — SEMAD (SIGA-GO): ASV/conversão do solo", "wfs", GO_WFS,
               "geonode:vw_asv_ipe_sga_publico", _go_asv, cql="dataexclusao IS NULL"),
        Source("MS", "IMASUL", "MS — IMASUL: autorizações de supressão vegetal", "arcgis",
               f"{MS_ARCGIS}/lice_asv/FeatureServer/2", mapper=_ms_asv, where="status_licenca='Emitida'"),
        Source("MG", "IEF-MG", "MG — IEF: intervenção ambiental autorizada", "wfs", MG_WFS,
               "IDE:ide_2105_mg_area_autorizada_intervencao_ambiental_ief_pol", _mg_ief),
        Source("MG", "FEAM-MG", "MG — FEAM: intervenção ambiental autorizada", "wfs", MG_WFS,
               "IDE:ide_2105_mg_area_autoriz_interv_amb_feam_pol", _mg_feam),
        *_sp_suppression_sources(),
        Source("BA", "INEMA-BA", "BA — INEMA: ASV emitidas", "wfs", BA_WFS,
               "Vetor_Recortes_Tematicos:ato_autorizativo_asv_emitida_publico_inema", _ba_asv),
        Source("MT", "SEMA-MT", "MT — SEMA: autorizações de desmate", "wfs", MT_WFS,
               "Geoportal:AUTORIZACAO_DESMATE_SEMA", _mt_title, extra_params=sema_mt_params),
        Source("MT", "SEMA-MT", "MT — SEMA: autorizações de exploração florestal", "wfs", MT_WFS,
               "Geoportal:AUTORIZACAO_EXPLORACAO_SEMA", _mt_title, extra_params=sema_mt_params),
        Source("MT", "SEMA-MT", "MT — SEMA: AUTEX de planos de manejo", "wfs", MT_WFS,
               "Geoportal:AUTEX_PMFS_SEMA", _mt_title, extra_params=sema_mt_params),
        Source("RO", "SEDAM-RO", "RO — SEDAM: ASV", "wfs", RO_WFS, "codef:vw_areas_codef_asv", _ro_codef),
        Source("PR", "IAT-PR", "PR — IAT: supressão autorizada (SINAFLOR)", "wfs", PR_WFS,
               "sema_iap:sinaflor_autorizada_supressao_pol_p4674", _pr_asv),
    ]


# --- Unidades de conservação estaduais ---------------------------------------

def _uc(name_fields, category_fields=(), group_fields=(), legal_fields=(), group_default=""):
    def mapper(r):
        return {
            "name": text(pick(r, *name_fields)),
            "category": text(pick(r, *category_fields)) if category_fields else "",
            "group": (text(pick(r, *group_fields)) if group_fields else "") or group_default,
            "legal_act": text(pick(r, *legal_fields)) if legal_fields else "",
        }
    return mapper


def _rj_uc(r):
    # O INEA publica o nome em maiúsculas e só o ano de criação, sem o ato.
    criacao = text(pick(r, "criacao"))
    return {
        "name": text(pick(r, "nome")).title(),
        "category": text(pick(r, "categoria")),
        "group": text(pick(r, "tipo_1")) or text(pick(r, "tipo")).capitalize(),
        "legal_act": f"Criada em {criacao}" if criacao else "",
    }


def _is_state(field_name):
    return lambda r: text(r.get(field_name)).lower() == "estadual"


UC_SOURCES = [
    Source("GO", "SEMAD-GO", "GO — SEMAD: UCs estaduais", "wfs", GO_WFS, "geonode:ceuc_estadual",
           _uc(("nomeunidade",), ("categoria",), ("grupo",))),
    Source("DF", "IBRAM-DF", "DF — IBRAM: UCs distritais", "arcgis",
           f"{DF_ARCGIS}/Unidade_Conservacao/Unidades_de_Conservacao/FeatureServer/0",
           mapper=_uc(("nome",), ("sigla_1", "categoria"), ("uc_conserv",), ("legislacao",))),
    Source("MS", "IMASUL", "MS — IMASUL: UCs estaduais", "arcgis", f"{MS_ARCGIS}/ucs_limites/FeatureServer/0",
           mapper=_uc(("nome_uc",), ("categoria",), ("grupo_desc",), ("leis",)), where="esfera='Estadual'"),
    Source("MG", "IEF-MG", "MG — IEF: UCs estaduais", "wfs", MG_WFS, "IDE:ide_2010_mg_unidades_conservacao_estaduais_pol",
           _uc(("nome_uc",), ("categoria",), ("grupo",), ("ato_legal",))),
    Source("SP", "Fundação Florestal-SP", "SP — UCs estaduais de proteção integral", "wfs", SP_WFS,
           "datageo:Areas_Protegidas_PI_DG_UCs_Protecao_Integral",
           _uc(("unidade",), ("categoria",), group_default="Proteção Integral")),
    Source("SP", "Fundação Florestal-SP", "SP — UCs estaduais de uso sustentável", "wfs", SP_WFS,
           "datageo:Areas_Protegidas_US_DG_UCs_Uso_Sustentavel",
           _uc(("unidade",), ("categoria",), group_default="Uso Sustentável")),
    Source("PR", "IAT-PR", "PR — IAT: UCs estaduais", "arcgis", f"{PR_ARCGIS}/unidades_conservacao_estaduais/FeatureServer/0",
           mapper=_uc(("nome_uc",), ("categoria",), ("class_snuc",), ("ato_de_cri",))),
    Source("PA", "SEMAS-PA", "PA — SEMAS: UCs estaduais", "wfs", PA_WFS, "monitoramento-pa:unidade_conservacao_estadual",
           _uc(("nome_uc",))),
    Source("MT", "SEMA-MT", "MT — SEMA: UCs estaduais", "wfs", MT_WFS, "Geoportal:UNIDADES_CONSERVACAO",
           _uc(("nome",), ("categoria",), ("grupo",), ("ato_legal",)), keep=_is_state("jurisdicao"),
           extra_params=sema_mt_params),
    Source("RO", "SEDAM-RO", "RO — SEDAM: UCs estaduais", "wfs", RO_WFS, "cuc:limites_ucs_estaduais",
           _uc(("nome_uc",), ("categoria",), ("grupo",), ("cria_ato",))),
    Source("AM", "SEMA-AM / IPAAM", "AM — UCs estaduais", "wfs", AM_WFS, "base_referencia_am:unidades_conservacao_estaduais",
           _uc(("nome",), ("categoria",), ("uso",), ("decreto",))),
    Source("BA", "INEMA-BA", "BA — INEMA: UCs estaduais (2026)", "wfs", BA_WFS, "Vetor_Recursos_Ambientais:_uc_inema_2026_",
           _uc(("nome_ofici", "nome_uc"), ("categori_1",), ("grupo",), ("l_vigente", "l_criacao"))),
    Source("PB", "SUDEMA-PB", "PB — SUDEMA: UCs estaduais", "wfs", PB_WFS, "sigsudema:webgis_uc",
           _uc(("nome",), legal_fields=("decreto",))),
    Source("ES", "IEMA-ES", "ES — IEMA: UCs estaduais (2019)", "wfs", ES_WFS, "geonode:_2019_10_25_iema_ucs_estaduais",
           _uc(("nom_unidad",), ("tip_unidad",), legal_fields=("dcr_legisl",))),
    Source("RJ", "INEA-RJ", "RJ — INEA: UCs estaduais", "arcgis",
           f"{RJ_ARCGIS}/unidades_de_conservacao/FeatureServer/1",
           mapper=_rj_uc, keep=_is_state("jurisdicao")),
]


# --- Alertas de desmatamento -------------------------------------------------

def _ba_harpia(r):
    when = date_br(pick(r, "view_date"))
    return {
        "alert_id": text(pick(r, "gid")),
        "alert_class": text(pick(r, "class_name")),
        "detection_date": when,
        "year": when[-4:],
        "municipality": "",
        "alert_area_ha": number(pick(r, "area_ha")),
    }


def _df_alert(r):
    when = date_br(pick(r, "data"))
    return {
        "alert_id": text(pick(r, "idt_alerta")),
        "alert_class": "Supressão de vegetação",
        "detection_date": when,
        "year": text(pick(r, "ano")) or when[-4:],
        "municipality": "Brasília",
        "alert_area_ha": number(pick(r, "area_ha")),
    }


def _pa_ldi(r):
    when = date_br(pick(r, "data_desmatamento"))
    return {
        "alert_id": text(pick(r, "codigo")),
        "alert_class": "Desmatamento ilegal (LDI)",
        "detection_date": when,
        "year": text(pick(r, "ano")) or when[-4:],
        "municipality": municipality_from_ibge(pick(r, "id_municipio")),
        "alert_area_ha": number(pick(r, "area")),
    }


ALERT_SOURCES = [
    Source("BA", "INEMA-BA", "BA — INEMA: monitoramento da vegetação (Harpia)", "wfs", BA_WFS,
           "Vetor_Recortes_Tematicos:harpia_monitoramento_vegetacao_inema", _ba_harpia,
           # Reservatórios (enchimento de represa) não são desmatamento.
           keep=lambda r: not text(r.get("class_name")).lower().startswith("reservat")),
    Source("DF", "IBRAM-DF", "DF — IBRAM: alertas de supressão de vegetação", "arcgis",
           f"{DF_ARCGIS}/Monitoramento_Ambiental/Alerta_Supressao_Vegetacao_DF/FeatureServer/2", mapper=_df_alert),
    Source("PA", "SEMAS-PA", "PA — SEMAS: Lista de Desmatamento Ilegal (LDI)", "wfs", PA_WFS,
           "ldi:ldi_regiao_desmatada_publicado", _pa_ldi, cql="suspenso = false"),
]
