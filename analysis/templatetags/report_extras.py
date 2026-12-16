from django import template
from django.utils.formats import number_format

from deforestation_fires.services.prodes import base_prodes_sem_relevantes, prodes_pos_marco, resumo_prodes

register = template.Library()

# Ordem importa: mantém correspondência com os mesmos trechos de nome usados
# em report_print.html para escolher a tabela de cada base.
_BASE_ICONS = (
    ("Florestas Públicas", "🌳"),
    ("Processos Minerários", "⛏️"),
    ("Cavernas", "🦇"),
    ("Alertas de Desmatamento Estaduais", "🛰️"),
    ("Autorizações de Supressão Estaduais", "✅"),
    ("Alertas de Desmatamento em Tempo Real", "🛰️"),
    ("Desmatamento Legal e Ilegal", "⚖️"),
    ("Histórico de Alertas por Imóvel", "📈"),
    ("Autorizações de Desmatamento", "✅"),
    ("Sigef", "📐"),
    ("Zoneamento", "🗺️"),
    ("Municípios", "🏛️"),
    ("Municipios", "🏛️"),
    ("Municpios", "🏛️"),
    ("APAs", "🌿"),
    ("Indígenas", "🪶"),
    ("Indigenas", "🪶"),
    ("Quilombolas", "🏘️"),
    ("Assentamentos", "🏡"),
    ("Sicar", "📄"),
    ("CAR", "📄"),
    ("Fitoecologias", "🌳"),
    ("Veredas", "💧"),
    ("Hidrografia", "💧"),
    ("APP Declarada", "🏞️"),
    ("Vegetação Nativa", "🌲"),
    ("Reserva Legal", "🍃"),
    ("Área Consolidada", "🚜"),
    ("Uso Restrito", "⛰️"),
    ("Pousio", "🌾"),
    ("Servidão", "⚡"),
    ("IPUCA", "🌱"),
    ("Unidades de Conservação", "🏞️"),
    ("SNIC", "🏭"),
    ("Deforestação", "🔥"),
    ("Mapbiomas", "🔥"),
    ("Embargos", "🚫"),
    ("Embargoes", "🚫"),
    ("Prodes", "📡"),
)


@register.filter
def base_icon(nome_base):
    """Retorna um emoji representativo para o nome da base de sobreposição."""
    nome_base = nome_base or ""
    for chave, icone in _BASE_ICONS:
        if chave in nome_base:
            return icone
    return "📌"


# Classifica cada base em um nível de risco, para permitir destacar
# visualmente (cor/borda) o que exige atenção imediata (embargos,
# desmatamento) do que é apenas cadastral/informativo.
_BASE_SEVERITY = (
    ("Florestas Públicas", "warning"),
    ("Processos Minerários", "info"),
    ("Cavernas", "warning"),
    ("Alertas de Desmatamento Estaduais", "critical"),
    ("Autorizações de Supressão Estaduais", "info"),
    ("Alertas de Desmatamento em Tempo Real", "critical"),
    ("Desmatamento Legal e Ilegal", "warning"),
    ("Histórico de Alertas por Imóvel", "warning"),
    ("Autorizações de Desmatamento", "info"),
    ("Embargos", "critical"),
    ("Embargoes", "critical"),
    ("Prodes", "critical"),
    ("Deforesta", "critical"),
    ("Mapbiomas", "critical"),
    ("APAs", "warning"),
    ("Indígenas", "warning"),
    ("Indigenas", "warning"),
    ("Quilombolas", "warning"),
    ("Unidades de Conservação", "warning"),
    ("Veredas", "warning"),
    ("Hidrografia", "warning"),
    ("IPUCA", "warning"),
    ("Assentamentos", "warning"),
)


@register.filter
def base_severity(nome_base):
    """Classifica uma base em 'critical', 'warning' ou 'info' conforme o risco que representa."""
    nome_base = nome_base or ""
    for chave, nivel in _BASE_SEVERITY:
        if chave in nome_base:
            return nivel
    return "info"


def base_severity_of(base):
    """Gravidade de uma base do resultado, olhando também o que foi achado nela:
    PRODES só com desmatamento anterior a 22/07/2008 (área consolidada) é
    informativo, não crítico."""
    if base_prodes_sem_relevantes(base):
        return "info"
    return base_severity(base.get("nome_base"))


@register.filter
def prodes_resumo(base):
    """Desmatamentos do PRODES separados em depois/antes de 22/07/2008."""
    return resumo_prodes(base.get("areas_encontradas") if isinstance(base, dict) else base)


@register.filter
def prodes_item_pos_marco(item):
    """Desmatamento do PRODES depois de 22/07/2008 (o que importa na análise)."""
    return prodes_pos_marco(item)


@register.filter
def itens_da_base(base):
    """Itens de uma base na ordem da lista: no PRODES, os desmatamentos depois
    de 22/07/2008 vêm antes dos antigos (cada grupo continua por área)."""
    itens = base.get("areas_encontradas") or []
    if "prodes" not in (base.get("nome_base") or "").lower():
        return itens
    resumo = resumo_prodes(itens)
    return resumo["depois"]["itens"] + resumo["antes"]["itens"]


@register.filter
def pct_of_property(area, total_area):
    """Porcentagem que `area` (ha) representa de `total_area` (ha), ou None se não for calculável."""
    try:
        area = float(area or 0)
        total_area = float(total_area or 0)
    except (TypeError, ValueError):
        return None
    if total_area <= 0:
        return None
    return round((area / total_area) * 100, 1)


@register.filter
def bases_overview(bases):
    """Resume a lista de bases consultadas: quantas têm sobreposição e quantas são críticas/de atenção."""
    bases = bases or []
    com_sobreposicao = [b for b in bases if b.get("areas_encontradas")]
    sem_sobreposicao = [b for b in bases if not b.get("areas_encontradas")]
    criticas_nomes = [b.get("nome_base") for b in com_sobreposicao if base_severity_of(b) == "critical"]
    atencao_nomes = [b.get("nome_base") for b in com_sobreposicao if base_severity_of(b) == "warning"]
    criticas = len(criticas_nomes)
    atencao = len(atencao_nomes)
    return {
        "total": len(bases),
        "com_sobreposicao": len(com_sobreposicao),
        "sem_sobreposicao": len(sem_sobreposicao),
        "criticas": criticas,
        "atencao": atencao,
        "informativas": len(com_sobreposicao) - criticas - atencao,
        "criticas_nomes": criticas_nomes,
        "atencao_nomes": atencao_nomes,
    }


_SEVERITY_GROUPS = (
    ("critical", "Críticas", "Embargos e desmatamento: exigem atenção imediata."),
    ("warning", "De atenção", "Áreas protegidas, territórios e recursos hídricos."),
    ("info", "Informativas", "Cadastros, zoneamento e dados de referência."),
)


@register.filter
def bases_by_severity(bases):
    """Agrupa as bases com sobreposição por gravidade (crítica → atenção → informativa),
    mantendo a ordem original (maior área primeiro) dentro de cada grupo.
    Grupos sem bases ficam de fora."""
    grupos = []
    for chave, rotulo, descricao in _SEVERITY_GROUPS:
        itens = [
            b for b in (bases or [])
            if b.get("areas_encontradas") and base_severity_of(b) == chave
        ]
        if itens:
            grupos.append({"key": chave, "label": rotulo, "description": descricao, "bases": itens})
    return grupos


@register.filter
def bases_sem_sobreposicao(bases):
    """Bases consultadas que não tiveram nenhuma sobreposição."""
    return [b for b in (bases or []) if not b.get("areas_encontradas")]


@register.filter
def ha(value):
    """Área em hectares no formato brasileiro, com 2 casas (ex.: '1.234,57 ha')."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return "-"
    if 0 < value < 0.01:
        return "menos de 0,01 ha"
    return f"{number_format(value, 2, use_l10n=True, force_grouping=True)} ha"


# Alqueire goiano, a medida usada no Tocantins.
_HA_POR_ALQUEIRE = 4.84


@register.filter
def alqueires(value):
    """Converte hectares para alqueires goianos (ex.: '22,2 alqueires')."""
    try:
        value = float(value) / _HA_POR_ALQUEIRE
    except (TypeError, ValueError):
        return ""
    return f"{number_format(value, 1, use_l10n=True, force_grouping=True)} alqueires"


@register.filter
def pct(value):
    """Porcentagem no formato brasileiro, com 1 casa (ex.: '35,2%')."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return ""
    if 0 < value < 0.1:
        return "menos de 0,1%"
    casas = 0 if round(value, 1).is_integer() else 1
    return f"{number_format(value, casas, use_l10n=True)}%"


_ZONING_MEANINGS = (
    # Zonas do plano de manejo da APA Ilha do Bananal/Cantão (2026).
    ("ZPROD", "APA do Cantão — Produção: atividades produtivas já consolidadas, ordenadas pelo plano de manejo."),
    ("ZUR", "APA do Cantão — Uso Restrito: proteção prioritária de ambientes sensíveis (nascentes, veredas, beira de rios); ocupação mínima."),
    ("ZUM", "APA do Cantão — Uso Moderado: vegetação nativa relevante; admite produção compatível com a conservação."),
    ("ZAA", "APA do Cantão — Adequação Ambiental: faixas junto à rede de drenagem destinadas a recomposição e regularização ambiental."),
    ("ZPOP", "APA do Cantão — Populacional: assentamentos rurais e infraestrutura comunitária."),
    ("ZUI", "APA do Cantão — Urbano-Industrial: áreas urbanizadas ou de expansão urbana."),
    ("ZUC", "APA do Cantão — Uso Comunitário: recursos naturais usados por comunidades tradicionais e povos originários."),
    ("ZDI", "Desenvolvimento intensivo: indicada para produção em larga escala, com restrições ambientais moderadas."),
    ("ZDE", "Desenvolvimento extensivo: indicada para pecuária, silvicultura ou agricultura de baixo impacto."),
    ("ZCE", "Conservação ecológica: prioriza a natureza; atividades humanas muito restritas."),
    ("ZAU", "Agropecuária e uso sustentável."),
    ("ZPA", "Proteção ambiental, semelhante a uma APA."),
    ("ZRE", "Recuperação ecológica: áreas degradadas que devem ser recuperadas."),
    ("ZMC", "Mineração, com licenciamento específico."),
    ("ZIT", "Interesse turístico: recreação e ecoturismo."),
    ("ZEUS", "Expansão urbana sustentável."),
    ("ZER", "Expansão restrita, com limitações legais."),
    ("ZR", "Zona rural, com uso agropecuário variado."),
    ("ZU", "Zona urbana."),
    ("ZP", "Preservação permanente."),
)


@register.filter
def zoning_meaning(sigla):
    """Explicação em linguagem simples para a sigla de zoneamento."""
    sigla = (sigla or "").strip().upper()
    if not sigla:
        return "-"
    for chave, texto in _ZONING_MEANINGS:
        if sigla == chave or sigla.startswith(chave + "-"):
            return texto
    return "Zona definida pelo zoneamento do Estado."
