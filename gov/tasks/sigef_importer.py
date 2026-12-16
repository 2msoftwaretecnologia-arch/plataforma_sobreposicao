import pandas as pd

from gov.models import Sigef
from kernel.service.bulk_shapefile_importer import BulkShapefileImporter
from kernel.service.wfs import fetch_wfs

# Imóveis certificados no SIGEF (particulares e públicos) do Tocantins, direto
# do GeoServer do geoportal do INCRA (WFS), sem shapefile. Até 12/2026 vinham
# do i3Geo do Acervo Fundiário (acervofundiario.incra.gov.br), que saiu do ar;
# o geoportal tem a mesma camada para o Brasil todo, e fora do TO a análise
# busca só o retângulo da área (ver `live_layers`).
GEOPORTAL_URL = "https://geoportal.incra.gov.br/geoserver/ows"
SIGEF_LAYER = "geonode:sigef_geo"
TOCANTINS_IBGE = 17
PROPERTIES = "parcela_codigo,nome_area,codigo_imovel,status,uf_id,geometry"


class SigefImporter(BulkShapefileImporter):
    model = Sigef
    archive_field = "sigef_zip_file"
    source = "Base Sigef"

    def missing_archive_message(self):
        return "Nenhum arquivo de sigef foi configurado."

    def load_dataframe(self):
        return fetch_wfs(
            GEOPORTAL_URL,
            SIGEF_LAYER,
            cql_filter=f"uf_id={TOCANTINS_IBGE}",
            properties=PROPERTIES,
            sort_by="parcela_codigo",
        )

    def natural_key(self, row):
        return row.get("parcela_codigo")

    def format_fields(self, row):
        return {
            "name": _text(row.get("nome_area")) or "Sem Nome",
            "installment_code": _text(row.get("parcela_codigo")) or "Sem Parcela",
            "property_code": _text(row.get("codigo_imovel")) or "Sem Propriedade",
            "status": _text(row.get("status")) or "Sem Status",
        }


def _text(value):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return str(value).strip()
