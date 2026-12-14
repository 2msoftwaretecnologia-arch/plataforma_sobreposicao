"""Bases públicas dos órgãos ambientais estaduais (fora o Tocantins),
lidas direto das APIs (GeoServer/WFS e ArcGIS REST) de cada estado.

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
