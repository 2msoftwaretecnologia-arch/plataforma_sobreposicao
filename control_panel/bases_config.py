"""
Catálogo estático das bases de dados (camadas importadas de SHP) usadas na
análise de sobreposição, e de quais colunas de cada uma são efetivamente
extraídas pelo pipeline (ver `analysis/services/analyze_coordinates/overlap`).

Este arquivo é a fonte de exibição para o painel "Bases de Dados (SHP)".
Cada entrada espelha manualmente o que o respectivo Formatter
(`*/services/formatter/*.py`) devolve em `format()` — não há introspecção
automática porque essa lógica é definida em código, não em dados.

Se uma nova camada/SHP for adicionada (novo Model + Formatter), inclua aqui
a entrada correspondente para que ela apareça no painel.

Cada coluna extraída tem um campo "saida": é a chave que o Formatter
efetivamente devolve em `format()`. Quando "saida" é None, o valor só é usado
para montar o texto descritivo (item_info) e não existe como campo separado
no resultado — por isso não pode ser desligado individualmente no painel de
"Colunas no resultado da análise" (ver `toggleable_fields.py`).
"""

BASES_CONFIG = [
    {
        "modelo": "ZoningArea",
        "nome_base": "Base de Dados de Zoneamento",
        "tabela": "tb_area_zoneamento",
        "arquivo_upload": "zoning_zip_file",
        # O ZEE vem direto do Geoportal da SEPLAN-TO; o arquivo enviado é só o
        # zoneamento interno da APA do Cantão, que substitui o polígono único
        # da APA no ZEE (ver `environmental_layers/tasks/zoning_importer.py`).
        "fonte_api": "API do Geoportal SEPLAN-TO — Zoneamento Ecológico-Econômico do Tocantins",
        "arquivo_complementar": "Zoneamento da APA Ilha do Bananal/Cantão (plano de manejo 2026) — substitui o polígono único da APA no ZEE",
        "cor": "#F57C00",
        "colunas_extraidas": [
            {"campo": "zone_name", "coluna_bd": "nome_zona", "rotulo": "Nome da Zona", "saida": "zona"},
            {"campo": "zone_acronym", "coluna_bd": "sigla_zona", "rotulo": "Sigla da Zona", "saida": "sigla"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "PhytoecologyArea",
        "nome_base": "Base de Dados de Fitoecologias",
        "tabela": "tb_area_fitoecologia",
        "arquivo_upload": "phytoecology_zip_file",
        # Sem shapefile: o importador busca direto do GeoServer do IBGE.
        "fonte_api": "API do IBGE (BDIA) — Vegetação 1:250.000 do Tocantins, com a classe da Reserva Legal calculada",
        "cor": "#6A1B9A",
        "colunas_extraidas": [
            {"campo": "phyto_name", "coluna_bd": "nome_fitoecologia", "rotulo": "Nome da Fitoecologia", "saida": "nome"},
            {"campo": "phyto_type", "coluna_bd": "tipo_fitoecologia", "rotulo": "Tipo (Reserva Legal)", "saida": "tipo"},
        ],
        "campos_calculados": [
            "Área de interseção (ha)",
            "Área preservada (% da fitoecologia)",
            "Texto descritivo",
            "Geometria da interseção",
        ],
    },
    {
        "modelo": "EnvironmentalProtectionArea",
        "nome_base": "Base de Dados de APAs",
        "tabela": "tb_area_apa",
        "arquivo_upload": "environmental_protection_zip_file",
        "cor": "#C62828",
        "colunas_extraidas": [
            {"campo": "unit_name", "coluna_bd": "nome_unidade_conservacao", "rotulo": "Nome da Unidade", "saida": "unidade"},
            {"campo": "domains", "coluna_bd": "dominios", "rotulo": "Domínios", "saida": "dominios"},
            {"campo": "class_group", "coluna_bd": "grupo_classe", "rotulo": "Classe", "saida": "classe"},
            {"campo": "legal_basis", "coluna_bd": "fundo_legal", "rotulo": "Fundo Legal", "saida": "fundo_legal"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "IndigenousArea",
        "nome_base": "Base de Dados de Indígenas",
        "tabela": "tb_area_terra_indigena",
        "arquivo_upload": "indigenous_zip_file",
        # Sem shapefile: o importador baixa o GeoPackage da FUNAI publicado pela ANA.
        "fonte_api": "FUNAI (via catálogo SNIRH/ANA) — Terras Indígenas do Brasil",
        "cor": "#8E24AA",
        "colunas_extraidas": [
            {"campo": "indigenous_name", "coluna_bd": "NOME_AREA", "rotulo": "Nome da Área", "saida": "nome_area"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "SicarRecord",
        "nome_base": "Base de Dados Sicar",
        "tabela": "tb_registro_sicar",
        "arquivo_upload": "sicar_zip_file",
        "cor": "#efff00",
        "colunas_extraidas": [
            {"campo": "car_number", "coluna_bd": "numero_car", "rotulo": "Número do CAR", "saida": None},
            {"campo": "status", "coluna_bd": "status", "rotulo": "Status", "saida": "status"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "DeclaredHydrography",
        "nome_base": "Base de Dados de Hidrografia Declarada",
        "tabela": "tb_hidrografia_declarada",
        "arquivo_upload": "hydrography_zip_file",
        "cor": "#0288D1",
        "colunas_extraidas": [
            {"campo": "category_source", "coluna_bd": "nom_tema", "rotulo": "Categoria do Recurso", "saida": "categoria"},
            {"campo": "car_number", "coluna_bd": "cod_imovel", "rotulo": "Número do CAR", "saida": None},
            {"campo": "pending", "coluna_bd": "des_condic", "rotulo": "Pendentes de Declaração", "saida": "pendencia"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "CarEstadual2023",
        "nome_base": "Base de Dados CAR Estadual (13/02/2023)",
        "tabela": "tb_car_estadual_2023",
        "arquivo_upload": "car_estadual_2023_zip_file",
        "cor": "#AFB42B",
        "colunas_extraidas": [
            {"campo": "car_number", "coluna_bd": "numero_car", "rotulo": "Número do CAR Estadual", "saida": "numero_car"},
            {"campo": "property_name", "coluna_bd": "nom_imovel", "rotulo": "Nome do Imóvel", "saida": "nome_imovel"},
            {"campo": "status", "coluna_bd": "status", "rotulo": "Status", "saida": "status"},
            {"campo": "federal_car_number", "coluna_bd": "carfederal", "rotulo": "Número do CAR Federal", "saida": "car_federal"},
            {"campo": "city", "coluna_bd": "municipio", "rotulo": "Município", "saida": "municipio"},
            {"campo": "ibge_code", "coluna_bd": "cod_ibge", "rotulo": "Código IBGE", "saida": "cod_ibge"},
            {"campo": "declared_area_ha", "coluna_bd": "ha_imovel", "rotulo": "Área Declarada (ha)", "saida": "area_declarada_ha"},
            {"campo": "fiscal_modules", "coluna_bd": "mf_imovel", "rotulo": "Módulos Fiscais", "saida": "modulos_fiscais"},
            {"campo": "registration_date", "coluna_bd": "cadastro", "rotulo": "Data do Cadastro", "saida": "data_cadastro"},
            {"campo": "contact_email", "coluna_bd": "email_cont", "rotulo": "E-mail de Contato", "saida": "email_contato"},
            {"campo": "contact_phone", "coluna_bd": "telefone_c", "rotulo": "Telefone de Contato", "saida": "telefone_contato"},
            {"campo": "registrant_name", "coluna_bd": "nome_cadas", "rotulo": "Cadastrante", "saida": "cadastrante"},
            {"campo": "area_type", "coluna_bd": "tipo_area", "rotulo": "Tipo de Área", "saida": "tipo_area"},
            {"campo": "information", "coluna_bd": "informacoe", "rotulo": "Proprietário(s) (CPF/CNPJ - Nome)", "saida": "proprietario"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    *[
        # Temas declarados no CAR (download por estado do SICAR): todos têm
        # as mesmas colunas e o mesmo Formatter (`DeclaredThemeFormatter`).
        {
            "modelo": modelo,
            "nome_base": nome_base,
            "tabela": tabela,
            "arquivo_upload": arquivo_upload,
            "cor": cor,
            "colunas_extraidas": [
                {"campo": "category_source", "coluna_bd": "nom_tema", "rotulo": "Tema", "saida": "categoria"},
                {"campo": "car_number", "coluna_bd": "cod_imovel", "rotulo": "Número do CAR", "saida": None},
                {"campo": "pending", "coluna_bd": "des_condic", "rotulo": "Condição do Cadastro", "saida": "pendencia"},
            ],
            "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
        }
        for modelo, nome_base, tabela, arquivo_upload, cor in (
            ("DeclaredApp", "Base de Dados de APP Declarada", "tb_app_declarada", "declared_app_zip_file", "#00BFA5"),
            ("DeclaredNativeVegetation", "Base de Dados de Vegetação Nativa Declarada", "tb_vegetacao_nativa_declarada", "declared_native_vegetation_zip_file", "#1B5E20"),
            ("DeclaredLegalReserve", "Base de Dados de Reserva Legal Declarada", "tb_reserva_legal_declarada", "declared_legal_reserve_zip_file", "#7CB342"),
            ("DeclaredConsolidatedArea", "Base de Dados de Área Consolidada Declarada", "tb_area_consolidada_declarada", "declared_consolidated_area_zip_file", "#A1887F"),
            ("DeclaredRestrictedUse", "Base de Dados de Área de Uso Restrito Declarada", "tb_uso_restrito_declarado", "declared_restricted_use_zip_file", "#FBC02D"),
            ("DeclaredFallowArea", "Base de Dados de Área de Pousio Declarada", "tb_area_pousio_declarada", "declared_fallow_area_zip_file", "#FFB74D"),
            ("DeclaredAdministrativeEasement", "Base de Dados de Servidão Administrativa Declarada", "tb_servidao_administrativa_declarada", "declared_administrative_easement_zip_file", "#546E7A"),
        )
    ],
    {
        "modelo": "Quilombolas",
        "nome_base": "Base de Dados de Quilombolas",
        "tabela": "tb_area_quilombolas",
        "arquivo_upload": "quilombolas_zip_file",
        "cor": "#5D4037",
        "colunas_extraidas": [
            {"campo": "name", "coluna_bd": "nm_comunid", "rotulo": "Nome da Comunidade", "saida": "nome"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "Paths",
        "nome_base": "Base de Dados de Veredas",
        "tabela": "tb_area_veredas",
        "arquivo_upload": "paths_zip_file",
        "cor": "#00897B",
        "colunas_extraidas": [
            {"campo": "hash_id", "coluna_bd": "hash_id", "rotulo": "Hash ID", "saida": "hash_id"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo (fixo: \"Vereda\")", "Geometria da interseção"],
    },
    {
        "modelo": "ConservationUnits",
        "nome_base": "Base de Dados de Unidades de Conservação",
        "tabela": "tb_area_unidades_conservacao",
        "arquivo_upload": "conservation_units_zip_file",
        "cor": "#388E3C",
        "colunas_extraidas": [
            {"campo": "unit", "coluna_bd": "Unidades", "rotulo": "Unidade", "saida": "unit"},
            {"campo": "domain", "coluna_bd": "Dominios", "rotulo": "Domínio", "saida": "domain"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "MunicipalBoundaries",
        "nome_base": "Base de Dados de Municípios",
        "tabela": "tb_area_municipios",
        "arquivo_upload": "municipal_boundaries_zip_file",
        "cor": "#1976D2",
        "colunas_extraidas": [
            {"campo": "name", "coluna_bd": "NOME", "rotulo": "Nome do Município", "saida": "name"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "Sigef",
        "nome_base": "Base de Dados Sigef",
        "tabela": "tb_area_sigef",
        "arquivo_upload": "sigef_zip_file",
        # Sem shapefile: o importador busca direto do geoportal do INCRA (GeoServer).
        "fonte_api": "API do geoportal do INCRA — imóveis certificados SIGEF: Tocantins importado; outros estados consultados ao vivo na análise",
        "cor": "#D81B60",
        "colunas_extraidas": [
            {"campo": "name", "coluna_bd": "nome_area", "rotulo": "Nome da Área", "saida": "nome"},
            {"campo": "status", "coluna_bd": "status", "rotulo": "Status", "saida": "status"},
            {"campo": "property_code", "coluna_bd": "propriedade_co", "rotulo": "Código do Imóvel", "saida": None},
            {"campo": "installment_code", "coluna_bd": "codigo_imo", "rotulo": "Parcela", "saida": None},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "Ruralsettlement",
        "nome_base": "Base de Dados de Assentamentos Rurais",
        "tabela": "tb_assentamento_rural",
        "arquivo_upload": "ruralsettlement_zip_file",
        # Sem shapefile: o importador busca direto do Acervo Fundiário do INCRA (i3Geo).
        "fonte_api": "API do Acervo Fundiário do INCRA — projetos de assentamento, Tocantins",
        "cor": "#00ACC1",
        "colunas_extraidas": [
            {"campo": "project_name", "coluna_bd": "nome_proje", "rotulo": "Nome do Projeto", "saida": "nome"},
            {"campo": "method_obtaining", "coluna_bd": "forma_obte", "rotulo": "Método de Obtenção", "saida": None},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "SnicTotal",
        "nome_base": "Base de Dados SNIC Total",
        "tabela": "tb_snic_total",
        "arquivo_upload": "snic_total_zip_file",
        # Sem shapefile: o importador busca direto do Acervo Fundiário do INCRA (i3Geo).
        "fonte_api": "API do Acervo Fundiário do INCRA — imóveis certificados SNCI (privados e públicos), Tocantins",
        "cor": "#EF6C00",
        "colunas_extraidas": [
            {"campo": "property_name", "coluna_bd": "nome_imove", "rotulo": "Nome do Imóvel", "saida": "nome"},
            {"campo": "property_code", "coluna_bd": "cod_imovel", "rotulo": "Código do Imóvel", "saida": None},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "DeforestationMapbiomas",
        "nome_base": "Base de Deforestação Mapbiomas",
        "tabela": "tb_area_deforestation_mapbiomas",
        "arquivo_upload": "deforestation_mapbiomas_zip_file",
        # Sem shapefile: o importador busca direto do GeoServer público do MapBiomas Alerta.
        "fonte_api": "API do MapBiomas Alerta — alertas do Tocantins (atualização semanal); nos outros estados, consulta ao vivo na área analisada",
        "cor": "#FF0000",
        "colunas_extraidas": [
            {"campo": "alert_code", "coluna_bd": "CODEALERTA", "rotulo": "Código do Alerta", "saida": "alert_code"},
            {"campo": "detection_year", "coluna_bd": "ANODETEC", "rotulo": "Ano de Detecção", "saida": "detection_year"},
            {"campo": "source", "coluna_bd": "source", "rotulo": "Fonte", "saida": "source"},
        ],
        "campos_calculados": [
            "Área de interseção (ha)",
            "Texto descritivo",
            "Link para o MapBiomas Alerta",
            "Geometria da interseção",
        ],
    },
    {
        "modelo": "Embargoes",
        "nome_base": "Base de Embargos do IBAMA",
        "tabela": "tb_embargoes",
        "arquivo_upload": "adm_embargos_ibama_a_zip_file",
        "cor": "#FF5722",
        "colunas_extraidas": [
            {"campo": "property_name", "coluna_bd": "nome_imove", "rotulo": "Nome do Imóvel", "saida": "property_name"},
            {"campo": "type_area", "coluna_bd": "tipo_area", "rotulo": "Tipo de Área", "saida": "type_area"},
            {"campo": "number_infraction_act", "coluna_bd": "num_auto_i", "rotulo": "Número do Auto de Infração", "saida": "number_infraction_act"},
            {"campo": "nome_embargado", "coluna_bd": "nome_embar", "rotulo": "Nome do Embargado", "saida": "nome_embargado"},
            {"campo": "cpf_cnpj_embargado", "coluna_bd": "cpf_cnpj_e", "rotulo": "CPF/CNPJ do Embargado", "saida": "cpf_cnpj_embargado"},
            {"campo": "control_unity", "coluna_bd": "unid_contr", "rotulo": "Unidade Controladora", "saida": "control_unity"},
            {"campo": "process_number", "coluna_bd": "num_process", "rotulo": "Número do Processo", "saida": "process_number"},
            {"campo": "act_description", "coluna_bd": "des_tad", "rotulo": "Descrição do Ato de Infração", "saida": "act_description"},
            {"campo": "infraction_description", "coluna_bd": "des_infrac", "rotulo": "Descrição da Infração", "saida": "infraction_description"},
            {"campo": "embargoe_date", "coluna_bd": "dat_embarg", "rotulo": "Data do Embargo", "saida": "embargoe_date"},
            {"campo": "priting_date", "coluna_bd": "dat_impres", "rotulo": "Data de Impressão", "saida": "priting_date"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "Prodes",
        "nome_base": "Base de Dados Prodes",
        "tabela": "tb_prodes",
        "arquivo_upload": "prodes_zip_file",
        # Sem shapefile: o importador busca direto da API do INPE (TerraBrasilis).
        "fonte_api": "API do INPE (TerraBrasilis) — PRODES Cerrado e Amazônia Legal, Tocantins; nos outros estados, consulta ao vivo na área analisada",
        "cor": "#D84315",
        "colunas_extraidas": [
            {"campo": "identification", "coluna_bd": "main_class", "rotulo": "Identificação", "saida": "identificacao"},
            {"campo": "year", "coluna_bd": "year", "rotulo": "Ano", "saida": "ano"},
            {"campo": "satelite", "coluna_bd": "satelite", "rotulo": "Satélite", "saida": "satelite"},
            {"campo": "image_date", "coluna_bd": "image_date", "rotulo": "Data da Imagem", "saida": "data_da_imagem"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    # --- Painel de Monitoramento do Desmatamento no Tocantins (MPTO) ---
    # https://storymaps.arcgis.com/stories/ca3768747cdc4274bade5ed9179bed0d
    # Sem arquivo: os importadores leem as camadas públicas do ArcGIS Online
    # do MPTO (ver `deforestation_fires/tasks/mpto_importers.py`).
    {
        "modelo": "MptoAuthorizedDeforestation",
        "nome_base": "Base de Autorizações de Desmatamento do Naturatins (MPTO)",
        "tabela": "tb_mpto_desmatamento_autorizado",
        "arquivo_upload": None,
        "fonte_api": "API do ArcGIS do MPTO (Painel de Desmatamento) — áreas com AEF emitida pelo Naturatins",
        "cor": "#2E7D32",
        "colunas_extraidas": [
            {"campo": "aef_number", "coluna_bd": "num_aef", "rotulo": "Número da AEF", "saida": "numero_aef"},
            {"campo": "process_number", "coluna_bd": "processo", "rotulo": "Processo", "saida": "processo"},
            {"campo": "holder_name", "coluna_bd": "titular", "rotulo": "Titular da AEF", "saida": "titular"},
            {"campo": "property_name", "coluna_bd": "nome_imovel", "rotulo": "Nome do Imóvel", "saida": "imovel"},
            {"campo": "car_number", "coluna_bd": "numero_car", "rotulo": "Número do CAR (SIGCAR)", "saida": "numero_car"},
            {"campo": "municipality", "coluna_bd": "municipio", "rotulo": "Município", "saida": "municipio"},
            {"campo": "year", "coluna_bd": "ano", "rotulo": "Ano", "saida": "ano"},
            {"campo": "month", "coluna_bd": "mes", "rotulo": "Mês", "saida": None},
            {"campo": "authorized_area_ha", "coluna_bd": "area_autorizada_ha", "rotulo": "Área Autorizada (ha)", "saida": "area_autorizada_ha"},
            {"campo": "validity", "coluna_bd": "validade", "rotulo": "Validade", "saida": "validade"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "MptoRealTimeAlert",
        "nome_base": "Base de Alertas de Desmatamento em Tempo Real (MPTO)",
        "tabela": "tb_mpto_alertas_tempo_real",
        "arquivo_upload": None,
        "fonte_api": "API do ArcGIS do MPTO (Painel de Desmatamento) — alertas Brasil MAIS de corte raso, atualizados toda semana",
        "cor": "#B71C1C",
        "colunas_extraidas": [
            {"campo": "alert_id", "coluna_bd": "id_alerta", "rotulo": "Identificador do Alerta", "saida": "alerta"},
            {"campo": "alert_type", "coluna_bd": "tipo", "rotulo": "Tipo", "saida": "tipo"},
            {"campo": "image_before_date", "coluna_bd": "data_antes", "rotulo": "Data da Imagem Anterior", "saida": "data_antes"},
            {"campo": "image_after_date", "coluna_bd": "data_depois", "rotulo": "Data da Imagem Posterior", "saida": "data_depois"},
            {"campo": "municipality", "coluna_bd": "municipio", "rotulo": "Município", "saida": "municipio"},
            {"campo": "alert_area_ha", "coluna_bd": "area_alerta_ha", "rotulo": "Área do Alerta (ha)", "saida": "area_alerta_ha"},
            {"campo": "published_at", "coluna_bd": "data_publicacao", "rotulo": "Data de Publicação", "saida": None},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Ano do alerta", "Geometria da interseção"],
    },
    {
        "modelo": "MptoDeforestationClassification",
        "nome_base": "Base de Desmatamento Legal e Ilegal por Imóvel (MPTO)",
        "tabela": "tb_mpto_classificacao_desmatamento",
        "arquivo_upload": None,
        "fonte_api": "API do ArcGIS do MPTO (Painel de Desmatamento) — imóveis com alerta classificados em 2023, 2024 e 2025",
        "cor": "#AD1457",
        "colunas_extraidas": [
            {"campo": "property_name", "coluna_bd": "nome_imovel", "rotulo": "Nome do Imóvel", "saida": "imovel"},
            {"campo": "car_number", "coluna_bd": "numero_car", "rotulo": "Número do CAR (SIGCAR)", "saida": "numero_car"},
            {"campo": "federal_car", "coluna_bd": "car_federal", "rotulo": "CAR Federal", "saida": "car_federal"},
            {"campo": "municipality", "coluna_bd": "municipio", "rotulo": "Município", "saida": "municipio"},
            {"campo": "period", "coluna_bd": "periodo", "rotulo": "Período", "saida": "periodo"},
            {"campo": "category", "coluna_bd": "categoria", "rotulo": "Classificação", "saida": "categoria"},
            {"campo": "legal_ha", "coluna_bd": "desmatamento_legal_ha", "rotulo": "Desmatamento Legal (ha)", "saida": "desmatamento_legal_ha"},
            {"campo": "illegal_ha", "coluna_bd": "desmatamento_ilegal_ha", "rotulo": "Desmatamento Ilegal (ha)", "saida": "desmatamento_ilegal_ha"},
            {"campo": "reference_date", "coluna_bd": "data_referencia", "rotulo": "Data de Referência", "saida": "data_referencia"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "MptoPropertyAlertHistory",
        "nome_base": "Base de Histórico de Alertas por Imóvel (MPTO)",
        "tabela": "tb_mpto_historico_alertas",
        "arquivo_upload": None,
        "fonte_api": "API do ArcGIS do MPTO (Painel de Desmatamento) — imóveis com a soma de alertas por ano, desde 2019",
        "cor": "#E65100",
        "colunas_extraidas": [
            {"campo": "property_name", "coluna_bd": "nome_imovel", "rotulo": "Nome do Imóvel", "saida": "imovel"},
            {"campo": "car_number", "coluna_bd": "numero_car", "rotulo": "Número do CAR (SIGCAR)", "saida": "numero_car"},
            {"campo": "federal_car", "coluna_bd": "car_federal", "rotulo": "CAR Federal", "saida": "car_federal"},
            {"campo": "municipality", "coluna_bd": "municipio", "rotulo": "Município", "saida": "municipio"},
            {"campo": "alert_count", "coluna_bd": "quantidade_alertas", "rotulo": "Quantidade de Alertas", "saida": "quantidade_alertas"},
            {"campo": "total_alert_ha", "coluna_bd": "area_alertas_ha", "rotulo": "Área Total de Alertas (ha)", "saida": "area_alertas_ha"},
            {"campo": "alerts_by_year", "coluna_bd": "alertas_por_ano", "rotulo": "Alertas por Ano", "saida": "alertas_por_ano"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    # Bases estaduais (fora o Tocantins), sem arquivo: os importadores leem as
    # APIs públicas dos órgãos ambientais de cada estado (ver
    # `state_layers/sources.py`). Uma tabela por tema, com a UF e o órgão.
    {
        "modelo": "StateEmbargo",
        "nome_base": "Base de Embargos Estaduais",
        "tabela": "tb_embargo_estadual",
        "arquivo_upload": None,
        "fonte_api": "APIs dos órgãos estaduais — embargos de GO, MS, MG, SC, ES, RO, MT e CE (atualização semanal)",
        "cor": "#BF360C",
        "colunas_extraidas": [
            {"campo": "uf", "coluna_bd": "uf", "rotulo": "UF", "saida": "uf"},
            {"campo": "agency", "coluna_bd": "orgao", "rotulo": "Órgão", "saida": "orgao"},
            {"campo": "term_number", "coluna_bd": "numero_termo", "rotulo": "Termo/Auto", "saida": "numero_termo"},
            {"campo": "process_number", "coluna_bd": "processo", "rotulo": "Processo", "saida": "processo"},
            {"campo": "embargo_date", "coluna_bd": "data_embargo", "rotulo": "Data", "saida": "data_embargo"},
            {"campo": "municipality", "coluna_bd": "municipio", "rotulo": "Município", "saida": "municipio"},
            {"campo": "description", "coluna_bd": "descricao", "rotulo": "Infração", "saida": "infracao"},
            {"campo": "situation", "coluna_bd": "situacao", "rotulo": "Situação", "saida": "situacao"},
            {"campo": "declared_area_ha", "coluna_bd": "area_informada_ha", "rotulo": "Área Informada (ha)", "saida": "area_informada_ha"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "StateSuppressionAuthorization",
        "nome_base": "Base de Autorizações de Supressão Estaduais",
        "tabela": "tb_autorizacao_supressao_estadual",
        "arquivo_upload": None,
        "fonte_api": "APIs dos órgãos estaduais — ASV, autorizações de desmate e exploração florestal de GO, MS, MG, SP, BA, MT, RO e PR (atualização semanal)",
        "cor": "#558B2F",
        "colunas_extraidas": [
            {"campo": "uf", "coluna_bd": "uf", "rotulo": "UF", "saida": "uf"},
            {"campo": "agency", "coluna_bd": "orgao", "rotulo": "Órgão", "saida": "orgao"},
            {"campo": "authorization_type", "coluna_bd": "tipo", "rotulo": "Tipo", "saida": "tipo_autorizacao"},
            {"campo": "number", "coluna_bd": "numero", "rotulo": "Número", "saida": "numero_autorizacao"},
            {"campo": "process_number", "coluna_bd": "processo", "rotulo": "Processo", "saida": "processo"},
            {"campo": "issue_date", "coluna_bd": "data_emissao", "rotulo": "Emissão", "saida": "data_emissao"},
            {"campo": "expiry_date", "coluna_bd": "data_validade", "rotulo": "Validade", "saida": "data_validade"},
            {"campo": "municipality", "coluna_bd": "municipio", "rotulo": "Município", "saida": "municipio"},
            {"campo": "car_number", "coluna_bd": "numero_car", "rotulo": "CAR", "saida": "numero_car"},
            {"campo": "authorized_area_ha", "coluna_bd": "area_autorizada_ha", "rotulo": "Área Autorizada (ha)", "saida": "area_autorizada_ha"},
            {"campo": "situation", "coluna_bd": "situacao", "rotulo": "Situação", "saida": "situacao"},
            {"campo": "purpose", "coluna_bd": "finalidade", "rotulo": "Finalidade", "saida": "finalidade"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "StateConservationUnit",
        "nome_base": "Base de Unidades de Conservação Estaduais",
        "tabela": "tb_uc_estadual",
        "arquivo_upload": None,
        "fonte_api": "APIs dos órgãos estaduais — UCs estaduais de GO, DF, MS, MG, SP, PR, PA, MT, RO, AM, BA, PB, ES e RJ (atualização semanal)",
        "cor": "#00695C",
        "colunas_extraidas": [
            {"campo": "uf", "coluna_bd": "uf", "rotulo": "UF", "saida": "uf"},
            {"campo": "agency", "coluna_bd": "orgao", "rotulo": "Órgão", "saida": "orgao"},
            {"campo": "name", "coluna_bd": "nome", "rotulo": "Nome da Unidade", "saida": "nome_uc"},
            {"campo": "category", "coluna_bd": "categoria", "rotulo": "Categoria", "saida": "categoria"},
            {"campo": "group", "coluna_bd": "grupo", "rotulo": "Grupo", "saida": "grupo"},
            {"campo": "legal_act", "coluna_bd": "ato_legal", "rotulo": "Ato Legal", "saida": "ato_legal"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "StateDeforestationAlert",
        "nome_base": "Base de Alertas de Desmatamento Estaduais",
        "tabela": "tb_alerta_desmatamento_estadual",
        "arquivo_upload": None,
        "fonte_api": "APIs dos órgãos estaduais — Harpia (INEMA-BA), alertas do IBRAM-DF e Lista de Desmatamento Ilegal da SEMAS-PA (atualização semanal)",
        "cor": "#C2185B",
        "colunas_extraidas": [
            {"campo": "uf", "coluna_bd": "uf", "rotulo": "UF", "saida": "uf"},
            {"campo": "agency", "coluna_bd": "orgao", "rotulo": "Órgão", "saida": "orgao"},
            {"campo": "alert_id", "coluna_bd": "id_alerta", "rotulo": "Identificador", "saida": "id_alerta"},
            {"campo": "alert_class", "coluna_bd": "classe", "rotulo": "Tipo", "saida": "tipo_alerta"},
            {"campo": "detection_date", "coluna_bd": "data_deteccao", "rotulo": "Data", "saida": "data_alerta"},
            {"campo": "year", "coluna_bd": "ano", "rotulo": "Ano", "saida": "ano_alerta"},
            {"campo": "municipality", "coluna_bd": "municipio", "rotulo": "Município", "saida": "municipio"},
            {"campo": "alert_area_ha", "coluna_bd": "area_alerta_ha", "rotulo": "Área do Alerta (ha)", "saida": "area_alerta_ha"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    # Bases federais por API, do Brasil todo (ver `state_layers/national_sources.py`).
    {
        "modelo": "IcmbioEmbargo",
        "nome_base": "Base de Embargos do ICMBio",
        "tabela": "tb_embargo_icmbio",
        "arquivo_upload": None,
        "fonte_api": "API da INDE — áreas embargadas pelo ICMBio, Brasil todo (atualização semanal)",
        "cor": "#E64A19",
        "colunas_extraidas": [
            {"campo": "uf", "coluna_bd": "uf", "rotulo": "UF", "saida": "uf"},
            {"campo": "term_number", "coluna_bd": "numero_termo", "rotulo": "Termo de Embargo", "saida": "numero_termo"},
            {"campo": "infraction_notice", "coluna_bd": "auto_infracao", "rotulo": "Auto de Infração", "saida": "auto_infracao"},
            {"campo": "process_number", "coluna_bd": "processo", "rotulo": "Processo", "saida": "processo"},
            {"campo": "embargo_date", "coluna_bd": "data_embargo", "rotulo": "Data", "saida": "data_embargo"},
            {"campo": "municipality", "coluna_bd": "municipio", "rotulo": "Município", "saida": "municipio"},
            {"campo": "conservation_unit", "coluna_bd": "unidade_conservacao", "rotulo": "Unidade de Conservação", "saida": "nome_uc_embargo"},
            {"campo": "description", "coluna_bd": "descricao", "rotulo": "Infração", "saida": "infracao"},
            {"campo": "sanction", "coluna_bd": "sancao", "rotulo": "Sanção", "saida": "sancao"},
            {"campo": "situation", "coluna_bd": "situacao", "rotulo": "Situação", "saida": "situacao"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "NationalConservationUnit",
        "nome_base": "Base de Unidades de Conservação do Brasil (CNUC)",
        "tabela": "tb_uc_cnuc",
        "arquivo_upload": None,
        "fonte_api": "API da INDE — Cadastro Nacional de Unidades de Conservação (MMA): UCs federais e municipais do Brasil todo e estaduais dos estados sem API própria (atualização semanal)",
        "cor": "#2E7D32",
        "colunas_extraidas": [
            {"campo": "name", "coluna_bd": "nome", "rotulo": "Nome da Unidade", "saida": "nome_uc"},
            {"campo": "category", "coluna_bd": "categoria", "rotulo": "Categoria", "saida": "categoria"},
            {"campo": "group", "coluna_bd": "grupo", "rotulo": "Grupo", "saida": "grupo"},
            {"campo": "sphere", "coluna_bd": "esfera", "rotulo": "Esfera", "saida": "esfera"},
            {"campo": "managing_agency", "coluna_bd": "orgao_gestor", "rotulo": "Órgão Gestor", "saida": "orgao"},
            {"campo": "ufs", "coluna_bd": "ufs", "rotulo": "UFs", "saida": "uf"},
            {"campo": "cnuc_code", "coluna_bd": "codigo_cnuc", "rotulo": "Código CNUC", "saida": "codigo_cnuc"},
            {"campo": "legal_act", "coluna_bd": "ato_legal", "rotulo": "Ato Legal", "saida": "ato_legal"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "PublicForest",
        "nome_base": "Base de Florestas Públicas (CNFP)",
        "tabela": "tb_floresta_publica",
        "arquivo_upload": None,
        "fonte_api": "API do Serviço Florestal Brasileiro — Cadastro Nacional de Florestas Públicas 2025, sem terras indígenas e UCs (atualização semanal)",
        "cor": "#33691E",
        "colunas_extraidas": [
            {"campo": "uf", "coluna_bd": "uf", "rotulo": "UF", "saida": "uf"},
            {"campo": "agency", "coluna_bd": "orgao", "rotulo": "Órgão", "saida": "orgao"},
            {"campo": "code", "coluna_bd": "codigo", "rotulo": "Código", "saida": "codigo_floresta"},
            {"campo": "name", "coluna_bd": "nome", "rotulo": "Nome", "saida": "nome_floresta"},
            {"campo": "legend", "coluna_bd": "destinacao", "rotulo": "Destinação", "saida": "destinacao"},
            {"campo": "category", "coluna_bd": "categoria", "rotulo": "Categoria", "saida": "categoria"},
            {"campo": "forest_type", "coluna_bd": "tipo", "rotulo": "Tipo", "saida": "tipo_floresta"},
            {"campo": "government", "coluna_bd": "governo", "rotulo": "Esfera", "saida": "esfera"},
            {"campo": "stage", "coluna_bd": "estagio", "rotulo": "Estágio", "saida": "estagio"},
            {"campo": "municipality", "coluna_bd": "municipio", "rotulo": "Município", "saida": "municipio"},
            {"campo": "biome", "coluna_bd": "bioma", "rotulo": "Bioma", "saida": "bioma"},
            {"campo": "declared_area_ha", "coluna_bd": "area_informada_ha", "rotulo": "Área Informada (ha)", "saida": "area_informada_ha"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "MiningProcess",
        "nome_base": "Base de Processos Minerários (ANM)",
        "tabela": "tb_processo_minerario",
        "arquivo_upload": None,
        "fonte_api": "API do SIGMINE (ANM) — processos minerários ativos: Tocantins importado; outros estados consultados ao vivo na análise",
        "cor": "#795548",
        "colunas_extraidas": [
            {"campo": "process", "coluna_bd": "processo", "rotulo": "Processo", "saida": "processo_minerario"},
            {"campo": "phase", "coluna_bd": "fase", "rotulo": "Fase", "saida": "fase"},
            {"campo": "substance", "coluna_bd": "substancia", "rotulo": "Substância", "saida": "substancia"},
            {"campo": "use", "coluna_bd": "uso", "rotulo": "Uso", "saida": "uso_mineral"},
            {"campo": "uf", "coluna_bd": "uf", "rotulo": "UF", "saida": "uf"},
            {"campo": "last_event", "coluna_bd": "ultimo_evento", "rotulo": "Último Evento", "saida": "ultimo_evento"},
            {"campo": "declared_area_ha", "coluna_bd": "area_informada_ha", "rotulo": "Área Informada (ha)", "saida": "area_informada_ha"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "Cave",
        "nome_base": "Base de Cavernas (CANIE)",
        "tabela": "tb_caverna_canie",
        "arquivo_upload": None,
        "fonte_api": "API da INDE — Cadastro Nacional de Informações Espeleológicas (CECAV/ICMBio), com raio de 250 m (CONAMA 347/2004) em volta de cada caverna (atualização semanal)",
        "cor": "#4E342E",
        "colunas_extraidas": [
            {"campo": "uf", "coluna_bd": "uf", "rotulo": "UF", "saida": "uf"},
            {"campo": "name", "coluna_bd": "nome", "rotulo": "Nome", "saida": "nome_caverna"},
            {"campo": "canie_number", "coluna_bd": "numero_canie", "rotulo": "Nº CANIE", "saida": "numero_canie"},
            {"campo": "municipality", "coluna_bd": "municipio", "rotulo": "Município", "saida": "municipio"},
            {"campo": "validation", "coluna_bd": "validacao", "rotulo": "Validação", "saida": "validacao"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo", "Geometria da interseção"],
    },
    {
        "modelo": "Highways",
        "nome_base": "Base de Dados de Rodovias",
        "tabela": "tb_highways",
        "arquivo_upload": "highways_zip_file",
        "cor": "#9E9E9E",
        "colunas_extraidas": [
            {"campo": "NOME_2011", "coluna_bd": "NOME_2011", "rotulo": "Nome da Via", "saida": "NOME_2011"},
            {"campo": "CLAS_2011", "coluna_bd": "CLAS_2011", "rotulo": "Tipo da Via", "saida": "CLAS_2011"},
        ],
        "campos_calculados": ["Área de interseção (ha)", "Geometria da interseção"],
    },
    {
        "modelo": "Ipuca",
        "nome_base": "Base de Dados IPUCA",
        "tabela": "tb_ipuca",
        "arquivo_upload": "ipuca_zip_file",
        "cor": "#673AB7",
        "colunas_extraidas": [],
        "campos_calculados": ["Área de interseção (ha)", "Texto descritivo (fixo: \"Área IPUCA\")", "Geometria da interseção"],
    },
]


def get_bases_config():
    """Retorna o catálogo com contagens já calculadas para cada base."""
    bases = []
    for base in BASES_CONFIG:
        entry = dict(base)
        entry["total_colunas"] = len(base["colunas_extraidas"])
        bases.append(entry)
    return bases


def get_toggleable_fields(modelo):
    """Colunas da base `modelo` que existem como chave própria no resultado do
    Formatter (campo "saida" preenchido) — ou seja, que podem ser ligadas ou
    desligadas individualmente no resultado da análise de sobreposição.

    Colunas com "saida": None ficam de fora porque só existem embutidas no
    texto descritivo (item_info), não como campo separado.
    """
    base = next((b for b in BASES_CONFIG if b["modelo"] == modelo), None)
    if base is None:
        return []
    return [c for c in base["colunas_extraidas"] if c.get("saida")]
