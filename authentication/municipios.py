"""Estados e municípios do Brasil para o questionário inicial.

Lista do IBGE (API de localidades), salva em
`authentication/static/authentication/data/municipios_br.json` e servida
também como estático: a tela carrega só os municípios do estado escolhido.
O perfil guarda o código IBGE do município (7 dígitos; os 2 primeiros são o
código do estado).

Para atualizar a lista, baixar de novo
https://servicodados.ibge.gov.br/api/v1/localidades/municipios?view=nivelado
e gerar o arquivo no mesmo formato:
{"estados": [[sigla, nome], ...], "municipios": {sigla: [[codigo, nome], ...]}}.
"""
import json
from functools import lru_cache
from pathlib import Path

from django.conf import settings

ARQUIVO = Path(settings.BASE_DIR) / 'authentication' / 'static' / 'authentication' / 'data' / 'municipios_br.json'
ESTATICO = 'authentication/data/municipios_br.json'

UF_PADRAO = 'TO'  # a plataforma é do Tocantins: o select já vem nele


@lru_cache(maxsize=1)
def _dados():
    return json.loads(ARQUIVO.read_text(encoding='utf-8'))


def estados():
    """[(sigla, nome), ...] em ordem alfabética do nome."""
    return [tuple(e) for e in _dados()['estados']]


def municipios_da_uf(uf):
    """[(codigo_ibge, nome), ...] do estado, em ordem alfabética."""
    return [tuple(m) for m in _dados()['municipios'].get(uf, [])]


@lru_cache(maxsize=1)
def _indice():
    """codigo_ibge -> (nome, uf)."""
    return {codigo: (nome, uf)
            for uf, lista in _dados()['municipios'].items()
            for codigo, nome in lista}


def todos():
    """[(codigo_ibge, nome), ...] do Brasil inteiro (para validar o select)."""
    return [(codigo, nome) for codigo, (nome, _) in _indice().items()]


def nome_municipio(codigo):
    """Só o nome ("Palmas"); código desconhecido volta vazio."""
    item = _indice().get(str(codigo or '').strip())
    return item[0] if item else ''


def uf_de(codigo):
    item = _indice().get(codigo)
    return item[1] if item else ''


def nome(codigo):
    """"Palmas – TO"; código desconhecido volta como veio."""
    item = _indice().get(codigo)
    return f'{item[0]} – {item[1]}' if item else (codigo or '')


@lru_cache(maxsize=1)
def nomes():
    return {codigo: f'{nome} – {uf}' for codigo, (nome, uf) in _indice().items()}
