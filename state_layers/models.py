"""Bases públicas dos órgãos ambientais estaduais (fora o Tocantins) e de
órgãos federais (ICMBio, MMA, SFB, ANM), lidas direto das APIs (GeoServer/WFS
e ArcGIS REST) de cada um.

Cada tema junta vários estados numa tabela só: `uf` e `agency` dizem de onde
veio cada feição e `source` identifica a camada de origem (ver
`state_layers/sources.py`). Dados pessoais que algumas camadas publicam
(nome de pessoa física, CPF/CNPJ, telefone, e-mail) não são gravados."""
from django.db import models

from kernel.models import GeoBaseModel


class StateLayerBase(GeoBaseModel):
    uf = models.CharField(max_length=2, verbose_name="UF", db_column="uf", db_index=True)
    agency = models.CharField(max_length=120, verbose_name="Órgão", db_column="orgao", blank=True)

    class Meta:
        abstract = True


class StateEmbargo(StateLayerBase):
    """Áreas embargadas pelos órgãos ambientais estaduais."""
    term_number = models.CharField(max_length=100, verbose_name="Termo/auto", db_column="numero_termo", blank=True)
    process_number = models.CharField(max_length=100, verbose_name="Processo", db_column="processo", blank=True)
    embargo_date = models.CharField(max_length=20, verbose_name="Data", db_column="data_embargo", blank=True)
    municipality = models.CharField(max_length=150, verbose_name="Município", db_column="municipio", blank=True)
    description = models.CharField(max_length=500, verbose_name="Infração", db_column="descricao", blank=True)
    situation = models.CharField(max_length=150, verbose_name="Situação", db_column="situacao", blank=True)
    declared_area_ha = models.FloatField(verbose_name="Área informada (ha)", db_column="area_informada_ha", null=True, blank=True)

    class Meta:
        db_table = "tb_embargo_estadual"
        verbose_name = "Embargo estadual"
        verbose_name_plural = "Embargos estaduais"

    def __str__(self):
        return f"{self.uf} {self.term_number or self.pk}"


class StateSuppressionAuthorization(StateLayerBase):
    """Autorizações de supressão de vegetação / desmate / exploração florestal
    emitidas pelos órgãos ambientais estaduais (ASV, AD, AEF, AUTEX...)."""
    authorization_type = models.CharField(max_length=200, verbose_name="Tipo", db_column="tipo", blank=True)
    number = models.CharField(max_length=100, verbose_name="Número", db_column="numero", blank=True)
    process_number = models.CharField(max_length=100, verbose_name="Processo", db_column="processo", blank=True)
    issue_date = models.CharField(max_length=20, verbose_name="Emissão", db_column="data_emissao", blank=True)
    expiry_date = models.CharField(max_length=20, verbose_name="Validade", db_column="data_validade", blank=True)
    municipality = models.CharField(max_length=150, verbose_name="Município", db_column="municipio", blank=True)
    car_number = models.CharField(max_length=100, verbose_name="CAR", db_column="numero_car", blank=True)
    authorized_area_ha = models.FloatField(verbose_name="Área autorizada (ha)", db_column="area_autorizada_ha", null=True, blank=True)
    situation = models.CharField(max_length=150, verbose_name="Situação", db_column="situacao", blank=True)
    purpose = models.CharField(max_length=300, verbose_name="Finalidade", db_column="finalidade", blank=True)

    class Meta:
        db_table = "tb_autorizacao_supressao_estadual"
        verbose_name = "Autorização de supressão estadual"
        verbose_name_plural = "Autorizações de supressão estaduais"

    def __str__(self):
        return f"{self.uf} {self.authorization_type} {self.number or self.process_number}"


class StateConservationUnit(StateLayerBase):
    """Unidades de conservação estaduais (e distritais, no DF)."""
    name = models.CharField(max_length=300, verbose_name="Nome", db_column="nome", blank=True)
    category = models.CharField(max_length=200, verbose_name="Categoria", db_column="categoria", blank=True)
    group = models.CharField(max_length=100, verbose_name="Grupo", db_column="grupo", blank=True)
    legal_act = models.CharField(max_length=500, verbose_name="Ato legal", db_column="ato_legal", blank=True)

    class Meta:
        db_table = "tb_uc_estadual"
        verbose_name = "Unidade de conservação estadual"
        verbose_name_plural = "Unidades de conservação estaduais"

    def __str__(self):
        return f"{self.uf} {self.name}"


class StateDeforestationAlert(StateLayerBase):
    """Alertas de desmatamento dos sistemas estaduais de monitoramento."""
    alert_id = models.CharField(max_length=100, verbose_name="Identificador", db_column="id_alerta", blank=True)
    alert_class = models.CharField(max_length=150, verbose_name="Classe", db_column="classe", blank=True)
    detection_date = models.CharField(max_length=20, verbose_name="Data", db_column="data_deteccao", blank=True)
    year = models.CharField(max_length=10, verbose_name="Ano", db_column="ano", blank=True)
    municipality = models.CharField(max_length=150, verbose_name="Município", db_column="municipio", blank=True)
    alert_area_ha = models.FloatField(verbose_name="Área do alerta (ha)", db_column="area_alerta_ha", null=True, blank=True)

    class Meta:
        db_table = "tb_alerta_desmatamento_estadual"
        verbose_name = "Alerta de desmatamento estadual"
        verbose_name_plural = "Alertas de desmatamento estaduais"

    def __str__(self):
        return f"{self.uf} {self.alert_id}"


# --- Bases federais por API, do Brasil todo ----------------------------------
# Mesma ideia das estaduais: lidas das APIs públicas (INDE, SFB, ANM) e
# atualizadas toda semana (ver `state_layers/national_sources.py`).

class IcmbioEmbargo(StateLayerBase):
    """Áreas embargadas pelo ICMBio (em geral dentro ou no entorno de UCs federais)."""
    term_number = models.CharField(max_length=100, verbose_name="Termo de embargo", db_column="numero_termo", blank=True)
    infraction_notice = models.CharField(max_length=300, verbose_name="Auto de infração", db_column="auto_infracao", blank=True)
    process_number = models.CharField(max_length=100, verbose_name="Processo", db_column="processo", blank=True)
    embargo_date = models.CharField(max_length=20, verbose_name="Data", db_column="data_embargo", blank=True)
    municipality = models.CharField(max_length=150, verbose_name="Município", db_column="municipio", blank=True)
    conservation_unit = models.CharField(max_length=300, verbose_name="Unidade de conservação", db_column="unidade_conservacao", blank=True)
    description = models.CharField(max_length=500, verbose_name="Infração", db_column="descricao", blank=True)
    sanction = models.CharField(max_length=500, verbose_name="Sanção", db_column="sancao", blank=True)
    # O julgamento às vezes vem com o andamento todo (passa de 200 caracteres).
    situation = models.CharField(max_length=300, verbose_name="Situação", db_column="situacao", blank=True)

    class Meta:
        db_table = "tb_embargo_icmbio"
        verbose_name = "Embargo do ICMBio"
        verbose_name_plural = "Embargos do ICMBio"

    def __str__(self):
        return f"{self.uf} {self.term_number or self.pk}"


class NationalConservationUnit(GeoBaseModel):
    """Unidades de conservação do Cadastro Nacional (CNUC/MMA): federais,
    municipais e as estaduais dos estados sem API própria."""
    cnuc_code = models.CharField(max_length=30, verbose_name="Código CNUC", db_column="codigo_cnuc", blank=True)
    name = models.CharField(max_length=300, verbose_name="Nome", db_column="nome", blank=True)
    category = models.CharField(max_length=200, verbose_name="Categoria", db_column="categoria", blank=True)
    group = models.CharField(max_length=100, verbose_name="Grupo", db_column="grupo", blank=True)
    sphere = models.CharField(max_length=30, verbose_name="Esfera", db_column="esfera", blank=True)
    managing_agency = models.CharField(max_length=300, verbose_name="Órgão gestor", db_column="orgao_gestor", blank=True)
    ufs = models.CharField(max_length=100, verbose_name="UFs", db_column="ufs", blank=True)
    legal_act = models.CharField(max_length=500, verbose_name="Ato legal", db_column="ato_legal", blank=True)

    class Meta:
        db_table = "tb_uc_cnuc"
        verbose_name = "Unidade de conservação (CNUC)"
        verbose_name_plural = "Unidades de conservação (CNUC)"

    def __str__(self):
        return self.name


class PublicForest(StateLayerBase):
    """Florestas públicas do Cadastro Nacional (CNFP/SFB), sem as terras
    indígenas e UCs, que já têm base própria."""
    code = models.CharField(max_length=60, verbose_name="Código", db_column="codigo", blank=True)
    name = models.CharField(max_length=300, verbose_name="Nome", db_column="nome", blank=True)
    legend = models.CharField(max_length=100, verbose_name="Destinação", db_column="destinacao", blank=True)
    category = models.CharField(max_length=100, verbose_name="Categoria", db_column="categoria", blank=True)
    forest_type = models.CharField(max_length=20, verbose_name="Tipo", db_column="tipo", blank=True)
    government = models.CharField(max_length=30, verbose_name="Esfera", db_column="governo", blank=True)
    stage = models.CharField(max_length=60, verbose_name="Estágio", db_column="estagio", blank=True)
    municipality = models.CharField(max_length=150, verbose_name="Município", db_column="municipio", blank=True)
    biome = models.CharField(max_length=60, verbose_name="Bioma", db_column="bioma", blank=True)
    declared_area_ha = models.FloatField(verbose_name="Área informada (ha)", db_column="area_informada_ha", null=True, blank=True)

    class Meta:
        db_table = "tb_floresta_publica"
        verbose_name = "Floresta pública (CNFP)"
        verbose_name_plural = "Florestas públicas (CNFP)"

    def __str__(self):
        return f"{self.uf} {self.code or self.name}"


class MiningProcess(GeoBaseModel):
    """Processos minerários ativos da ANM (SIGMINE). O Tocantins é importado
    inteiro; fora dele, a análise busca só o retângulo da área (ver
    `live_layers`). O titular não é gravado (pode ser pessoa física)."""
    process = models.CharField(max_length=30, verbose_name="Processo", db_column="processo", blank=True)
    phase = models.CharField(max_length=100, verbose_name="Fase", db_column="fase", blank=True)
    substance = models.CharField(max_length=150, verbose_name="Substância", db_column="substancia", blank=True)
    use = models.CharField(max_length=150, verbose_name="Uso", db_column="uso", blank=True)
    uf = models.CharField(max_length=2, verbose_name="UF", db_column="uf", blank=True, db_index=True)
    last_event = models.CharField(max_length=300, verbose_name="Último evento", db_column="ultimo_evento", blank=True)
    declared_area_ha = models.FloatField(verbose_name="Área informada (ha)", db_column="area_informada_ha", null=True, blank=True)
    hash_id = models.CharField(max_length=64, verbose_name="Hash ID", db_column="hash_id", unique=True, null=True, blank=True)

    class Meta:
        db_table = "tb_processo_minerario"
        verbose_name = "Processo minerário (ANM)"
        verbose_name_plural = "Processos minerários (ANM)"

    def __str__(self):
        return self.process


class Cave(StateLayerBase):
    """Cavernas do Cadastro Nacional de Informações Espeleológicas (CANIE/
    CECAV-ICMBio). O ponto vira um círculo de 250 m: a área de influência
    provisória da Resolução CONAMA 347/2004 (art. 4º, § 3º)."""
    canie_number = models.CharField(max_length=40, verbose_name="Nº CANIE", db_column="numero_canie", blank=True)
    name = models.CharField(max_length=300, verbose_name="Nome", db_column="nome", blank=True)
    municipality = models.CharField(max_length=150, verbose_name="Município", db_column="municipio", blank=True)
    validation = models.CharField(max_length=60, verbose_name="Validação", db_column="validacao", blank=True)

    class Meta:
        db_table = "tb_caverna_canie"
        verbose_name = "Caverna (CANIE)"
        verbose_name_plural = "Cavernas (CANIE)"

    def __str__(self):
        return self.name or self.canie_number
