"""Veredito rápido de uma área: ela tem problema ambiental ou não?

Usado por sistemas externos (o CRM da Agropassos confere a carteira de imóveis
toda noite, ver `analysis/views_api.py`). Roda a mesma análise e as mesmas
regras do relatório, com três cortes que não mudam o veredito:

- só cruza as bases que podem dar "alerta" ou "atenção" no guia do relatório
  (`base_guide`); as informativas (CAR, hidrografia, zoneamento...) ficam de
  fora, e com elas a consulta ao WFS do SICAR;
- não compara os mapas do MapBiomas 2008 × hoje (baixa imagens pela rede);
- não grava histórico de análise.

O veredito é o pior nível entre o semáforo do relatório e as bases com
sobreposição relevante (acima do limite residual). Assim, assentamento e as
bases do MPTO, que o semáforo não pergunta, também contam, como no resumo do
conector MCP.
"""
from analysis.services.analyze_coordinates.overlap.final_result_builder import FinalResultBuilder
from analysis.services.analyze_coordinates.search_all import SearchAll
from analysis.services.view_services.report_service import (
    ALERTA,
    ATENCAO,
    INFO,
    NIVEL_ORDEM,
    base_guide,
    build_report_context,
)

# Sobe quando as regras mudarem, para quem guarda o resultado saber que ele
# precisa ser refeito.
VERSAO_REGRAS = 1
# Itens listados por base (o total sempre vem).
MAX_ITENS_POR_BASE = 10

OK = 'ok'
VEREDITOS = {
    ALERTA: 'Há pontos de alerta',
    ATENCAO: 'Há pontos para conferir',
    OK: 'Nenhum problema encontrado',
}

_nomes = FinalResultBuilder()


def nome_base(layer):
    return _nomes._base_name(layer)


def decide_veredito(layer):
    """A base pode mudar o veredito (nível alerta ou atenção no guia)?"""
    return base_guide(nome_base(layer))['nivel'] != INFO


def _pior(niveis):
    niveis = [n for n in niveis if n in (ALERTA, ATENCAO)]
    return min(niveis, key=NIVEL_ORDEM.get) if niveis else OK


def _ocorrencia(base):
    itens = base['areas_relevantes']
    return {
        'base': base['guia']['titulo'],
        'nivel': base['guia']['nivel'],
        'quantidade': len(itens),
        'area_ha': round(base['total_area'], 4),
        'percentual_do_imovel': round(base['pct'], 2) if base['pct'] is not None else None,
        'itens': [
            {'descricao': item.get('item_info') or '', 'area_ha': round(float(item.get('area') or 0), 4)}
            for item in itens[:MAX_ITENS_POR_BASE]
        ],
        'itens_nao_listados': max(len(itens) - MAX_ITENS_POR_BASE, 0),
    }


def veredito_da_area(geometry, user=None):
    """Analisa a geometria (GEOSGeometry, SIRGAS 2000) e devolve o veredito.

    `user` define as bases liberadas (`LayerAccessPolicy`); sem usuário, as
    bases restritas ficam de fora e aparecem em `bases_nao_verificadas`.
    """
    busca = SearchAll(user=user, layer_filter=decide_veredito)
    resultado = busca.execute(geometry, save_debug_files=False)
    contexto = build_report_context({'resultado': resultado}, com_uso_solo=False)

    ocorrencias = [_ocorrencia(b) for b in contexto['bases_com_ocorrencia']]
    checklist = [
        {'pergunta': c['pergunta'], 'status': c['status'], 'resposta': c['resposta']}
        for c in contexto['checklist']
        if c['status'] != 'sem_dado'
    ]
    veredito = _pior([contexto['veredito']] + [o['nivel'] for o in ocorrencias])

    cruzadas = busca._get_layers()
    verificadas = [base_guide(nome_base(layer))['titulo'] for layer in cruzadas]
    nao_verificadas = [
        base_guide(nome_base(layer))['titulo'] for layer in busca.formatters.formatters
        if decide_veredito(layer) and layer not in cruzadas
    ]

    return {
        'veredito': veredito,
        'veredito_texto': VEREDITOS[veredito],
        'area_ha': round(float(resultado.get('tamanho_area') or 0), 4),
        'limite_residual_ha': round(contexto['limite_residual'], 4),
        'checklist': checklist,
        'ocorrencias': ocorrencias,
        'bases_verificadas': sorted(verificadas),
        'bases_nao_verificadas': sorted(nao_verificadas),
        'versao_regras': VERSAO_REGRAS,
        'tempo_segundos': round(resultado.get('tempo_execucao_segundos') or 0, 2),
    }
