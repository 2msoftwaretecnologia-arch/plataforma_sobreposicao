"""Municípios do Tocantins para o questionário inicial.

Vêm do mesmo arquivo usado pelo tour das bases 3D (139 sedes, código IBGE).
O perfil guarda o código IBGE (ou `FORA_DO_TOCANTINS`), não o nome.
"""
import json
from functools import lru_cache
from pathlib import Path

from django.conf import settings

ARQUIVO = Path(settings.BASE_DIR) / 'analysis' / 'static' / 'analysis' / 'data' / 'tocantins_municipios.json'

FORA_DO_TOCANTINS = 'fora_to'
FORA_DO_TOCANTINS_NOME = 'Fora do Tocantins'


@lru_cache(maxsize=1)
def municipios():
    """[(codigo_ibge, nome), ...] em ordem alfabética."""
    dados = json.loads(ARQUIVO.read_text(encoding='utf-8'))
    return sorted(((m['codigo'], m['nome']) for m in dados), key=lambda m: m[1])


@lru_cache(maxsize=1)
def nomes():
    return {**dict(municipios()), FORA_DO_TOCANTINS: FORA_DO_TOCANTINS_NOME}


def escolhas():
    """Opções do select: primeiro "Fora do Tocantins", depois os municípios."""
    return [(FORA_DO_TOCANTINS, FORA_DO_TOCANTINS_NOME), *municipios()]


def nome(codigo):
    return nomes().get(codigo, codigo or '')
