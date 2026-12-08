from django.db import models
from kernel.models import GeoBaseModel

# Create your models here.
class DeforestationMapbiomas(GeoBaseModel):
    alert_code = models.CharField(
        max_length=70, 
        verbose_name="Código do alerta", 
        db_column='CODEALERTA'
    )
    
    detection_year = models.CharField(
        max_length=70, 
        verbose_name="Ano de detecção", 
        db_column='ANODETEC'
    )
    
    hash_id = models.CharField(
        max_length=64, 
        verbose_name="Hash ID", 
        db_column='hash_id', 
        unique=True, 
        null=True, 
        blank=True
    )
   
    class Meta:
        db_table = 'tb_area_deforestation_mapbiomas'
        verbose_name = "Deforestation Mapbiomas"
        verbose_name_plural = "Deforestation Mapbiomas"

    def __str__(self):
        return self.alert_code


class Embargoes(GeoBaseModel):
    property_name = models.CharField(
        max_length=300, 
        verbose_name="Nome do imovel", 
        db_column='nome_imove'
    )
    
    type_area = models.CharField(
        max_length=70, 
        verbose_name="Tipo de area", 
        db_column='tipo_area'
    )
    number_infraction_act = models.CharField(
        max_length=70, 
        verbose_name="numero do ato de infracao", 
        db_column='num_auto_i'
    )
    nome_embargado = models.CharField(
        max_length=300, 
        verbose_name="Nome do embargado", 
        db_column='nome_embar'
    )
    cpf_cnpj_embargado = models.CharField(
        max_length=70, 
        verbose_name="CPF/CNPJ do embargado", 
        db_column='cpf_cnpj_e'
    )
    control_unity = models.CharField(
        max_length=300, 
        verbose_name="Unidade controladora", 
        db_column='unid_contr'
    )
    process_number = models.CharField(
        max_length=70, 
        verbose_name="Numero do processo", 
        db_column='num_process'
    )
    act_description = models.CharField(
        max_length=300, 
        verbose_name="Descricao do ato de infracao", 
        db_column='des_tad'
    )
    infraction_description = models.CharField(
        max_length=300, 
        verbose_name="Descricao do infracao", 
        db_column='des_infrac'
    )
    embargoe_date = models.CharField(
        max_length=70, 
        verbose_name="Data do embargado", 
        db_column='dat_embarg'
    )
    priting_date = models.CharField(
        max_length=70, 
        verbose_name="Data de impressao", 
        db_column='dat_impres'
    )
    
    
    hash_id = models.CharField(
        max_length=64, 
        verbose_name="Hash ID", 
        db_column='hash_id', 
        unique=True, 
        null=True, 
        blank=True
    )
   
    class Meta:
        db_table = 'tb_embargoes'
        verbose_name = "Embargoes"
        verbose_name_plural = "Embargoes"

    def __str__(self):
        return self.property_name

class Prodes(GeoBaseModel):
    identification = models.CharField(
        max_length=100, 
        verbose_name="Identificação", 
        db_column='main_class'
    )
    
    image_date = models.CharField(
        max_length=70, 
        verbose_name="Data da imagem", 
        db_column='image_date'
    )
    year = models.CharField(
        max_length=70, 
        verbose_name="Ano", 
        db_column='year'
    )
    satelite = models.CharField(
        max_length=100, 
        verbose_name="Satélite", 
        db_column='satelite'
    )
    hash_id = models.CharField(
        max_length=64, 
        verbose_name="Hash ID", 
        db_column='hash_id', 
        unique=True, 
        null=True, 
        blank=True
    )
   
    class Meta:
        db_table = 'tb_prodes'
        verbose_name = "Prodes"
        verbose_name_plural = "Prodes"

    def __str__(self):
        return self.identification

# --- Painel de Monitoramento do Desmatamento no Tocantins (MPTO/Caoma) ---
# Camadas públicas do ArcGIS Online do Ministério Público do Tocantins, que
# alimentam o StoryMap do painel. Importadas por API (ver
# `deforestation_fires/tasks/mpto_importers.py`). Dados pessoais dos
# cadastrantes (telefone, e-mail, CPF) ficam de fora.

class MptoAuthorizedDeforestation(GeoBaseModel):
    """Áreas com Autorização de Exploração Florestal (AEF) emitida pelo
    Naturatins, desenhadas pelo MPTO (camada `ARD`)."""
    aef_number = models.CharField(max_length=50, verbose_name="Número da AEF", db_column="num_aef")
    process_number = models.CharField(max_length=100, verbose_name="Processo", db_column="processo", blank=True)
    holder_name = models.CharField(max_length=300, verbose_name="Titular da AEF", db_column="titular", blank=True)
    property_name = models.CharField(max_length=300, verbose_name="Nome do imóvel", db_column="nome_imovel", blank=True)
    car_number = models.CharField(max_length=100, verbose_name="Número do CAR (SIGCAR)", db_column="numero_car", blank=True)
    municipality = models.CharField(max_length=150, verbose_name="Município", db_column="municipio", blank=True)
    year = models.CharField(max_length=10, verbose_name="Ano", db_column="ano", blank=True)
    month = models.CharField(max_length=10, verbose_name="Mês", db_column="mes", blank=True)
    authorized_area_ha = models.FloatField(verbose_name="Área autorizada (ha)", db_column="area_autorizada_ha", null=True, blank=True)
    validity = models.CharField(max_length=100, verbose_name="Validade", db_column="validade", blank=True)

    class Meta:
        db_table = "tb_mpto_desmatamento_autorizado"
        verbose_name = "Autorização de desmatamento (Naturatins/MPTO)"
        verbose_name_plural = "Autorizações de desmatamento (Naturatins/MPTO)"

    def __str__(self):
        return f"AEF {self.aef_number}"


class MptoRealTimeAlert(GeoBaseModel):
    """Alertas de desmatamento (corte raso) do Brasil MAIS que o MPTO publica
    no monitoramento em tempo real (camada `Alertas_TempoReal`)."""
    alert_id = models.CharField(max_length=50, verbose_name="Identificador do alerta", db_column="id_alerta")
    alert_type = models.CharField(max_length=150, verbose_name="Tipo", db_column="tipo", blank=True)
    municipality = models.CharField(max_length=150, verbose_name="Município", db_column="municipio", blank=True)
    alert_area_ha = models.FloatField(verbose_name="Área do alerta (ha)", db_column="area_alerta_ha", null=True, blank=True)
    image_before_date = models.CharField(max_length=20, verbose_name="Data da imagem anterior", db_column="data_antes", blank=True)
    image_after_date = models.CharField(max_length=20, verbose_name="Data da imagem posterior", db_column="data_depois", blank=True)
    published_at = models.CharField(max_length=30, verbose_name="Data de publicação", db_column="data_publicacao", blank=True)

    class Meta:
        db_table = "tb_mpto_alertas_tempo_real"
        verbose_name = "Alerta de desmatamento em tempo real (MPTO)"
        verbose_name_plural = "Alertas de desmatamento em tempo real (MPTO)"

    def __str__(self):
        return f"Alerta {self.alert_id}"


class MptoDeforestationClassification(GeoBaseModel):
    """Imóveis do CAR com alerta que o MPTO classificou como desmatamento
    autorizado ou ilegal (camadas `Imoveis_alerta_23_24` e
    `imoveis_alerta_TempoReal`)."""
    car_number = models.CharField(max_length=100, verbose_name="Número do CAR (SIGCAR)", db_column="numero_car", blank=True)
    federal_car = models.CharField(max_length=100, verbose_name="CAR federal", db_column="car_federal", blank=True)
    property_name = models.CharField(max_length=300, verbose_name="Nome do imóvel", db_column="nome_imovel", blank=True)
    municipality = models.CharField(max_length=150, verbose_name="Município", db_column="municipio", blank=True)
    period = models.CharField(max_length=20, verbose_name="Período", db_column="periodo", blank=True)
    category = models.CharField(max_length=100, verbose_name="Classificação", db_column="categoria", blank=True)
    legal_ha = models.FloatField(verbose_name="Desmatamento legal (ha)", db_column="desmatamento_legal_ha", null=True, blank=True)
    illegal_ha = models.FloatField(verbose_name="Desmatamento ilegal (ha)", db_column="desmatamento_ilegal_ha", null=True, blank=True)
    alert_ha = models.FloatField(verbose_name="Área de alerta no imóvel (ha)", db_column="area_alerta_ha", null=True, blank=True)
    reference_date = models.CharField(max_length=20, verbose_name="Data de referência", db_column="data_referencia", blank=True)

    class Meta:
        db_table = "tb_mpto_classificacao_desmatamento"
        verbose_name = "Classificação legal/ilegal do desmatamento (MPTO)"
        verbose_name_plural = "Classificação legal/ilegal do desmatamento (MPTO)"

    def __str__(self):
        return f"{self.property_name} ({self.period})"


class MptoPropertyAlertHistory(GeoBaseModel):
    """Imóveis do CAR com a soma dos alertas de desmatamento por ano, de 2019
    em diante (camada `Imoveis_Alerta`)."""
    car_number = models.CharField(max_length=100, verbose_name="Número do CAR (SIGCAR)", db_column="numero_car", blank=True)
    federal_car = models.CharField(max_length=100, verbose_name="CAR federal", db_column="car_federal", blank=True)
    property_name = models.CharField(max_length=300, verbose_name="Nome do imóvel", db_column="nome_imovel", blank=True)
    municipality = models.CharField(max_length=150, verbose_name="Município", db_column="municipio", blank=True)
    alert_count = models.IntegerField(verbose_name="Quantidade de alertas", db_column="quantidade_alertas", null=True, blank=True)
    total_alert_ha = models.FloatField(verbose_name="Área total de alertas (ha)", db_column="area_alertas_ha", null=True, blank=True)
    alerts_by_year = models.CharField(max_length=300, verbose_name="Alertas por ano", db_column="alertas_por_ano", blank=True)

    class Meta:
        db_table = "tb_mpto_historico_alertas"
        verbose_name = "Histórico de alertas por imóvel (MPTO)"
        verbose_name_plural = "Histórico de alertas por imóvel (MPTO)"

    def __str__(self):
        return self.property_name
