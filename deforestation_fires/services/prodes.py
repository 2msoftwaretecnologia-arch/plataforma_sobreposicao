"""Quais desmatamentos do PRODES importam para a análise.

A base guarda todo o histórico do INPE no Tocantins (2002 em diante), mas o
que pesa para o Código Florestal é o desmatamento depois de 22/07/2008: o
anterior é área rural consolidada e serve só de histórico.

O "ano" do PRODES fecha em julho: o ano N cobre de agosto de N-1 a julho de
N. Por isso o PRODES 2008 (imagens de junho a setembro de 2008) é anterior ao
marco, e o 2009 é o primeiro depois dele. No Cerrado o mapeamento foi bienal
até 2012, então o "2010" junta 2008-2010: inteiro depois do marco.
"""

MARCO_LEGAL = '22/07/2008'
PRIMEIRO_ANO_POS_MARCO = 2009


def _is_prodes(nome_base):
    return 'prodes' in (nome_base or '').lower()


def ano_prodes(item):
    """Ano do PRODES de um item do resultado (`ano`), ou None se não houver."""
    valor = item.get('ano') if isinstance(item, dict) else None
    try:
        return int(float(str(valor).strip()))
    except (TypeError, ValueError):
        return None


def prodes_pos_marco(item):
    """True se o desmatamento é depois de 22/07/2008. Sem ano, conta como
    depois: melhor mostrar a mais do que esconder um desmatamento recente."""
    ano = ano_prodes(item)
    return ano is None or ano >= PRIMEIRO_ANO_POS_MARCO


def separar_prodes(items):
    """(depois do marco, antes do marco), cada um na ordem recebida."""
    depois = [i for i in items or [] if prodes_pos_marco(i)]
    antes = [i for i in items or [] if not prodes_pos_marco(i)]
    return depois, antes


def _area(item):
    try:
        return float(item.get('area') or 0)
    except (TypeError, ValueError):
        return 0.0


def resumo_prodes(items):
    """Contagem, área e anos dos desmatamentos de antes e de depois do marco."""
    depois, antes = separar_prodes(items)

    def bloco(lista):
        anos = sorted({a for a in (ano_prodes(i) for i in lista) if a is not None})
        return {
            'itens': lista,
            'quantidade': len(lista),
            'area': sum(_area(i) for i in lista),
            'anos': anos,
        }

    return {'depois': bloco(depois), 'antes': bloco(antes), 'marco': MARCO_LEGAL}


def base_prodes_sem_relevantes(base):
    """Base do PRODES cujos itens são todos anteriores ao marco."""
    if not _is_prodes(base.get('nome_base')):
        return False
    items = base.get('areas_encontradas') or []
    return bool(items) and not any(prodes_pos_marco(i) for i in items)
