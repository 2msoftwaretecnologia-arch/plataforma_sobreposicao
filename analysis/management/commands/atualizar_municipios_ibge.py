"""Atualiza a lista de municípios do Brasil usada no "Ir para" do mapa.

    python manage.py atualizar_municipios_ibge

Baixa da API de Localidades do IBGE e grava
`analysis/static/analysis/data/brasil_municipios.json` no formato compacto
`[[código IBGE, nome, UF], ...]`. O contorno de cada município não fica aqui:
o mapa busca na API de Malhas do IBGE na hora em que o município é escolhido.
Rodar de novo só quando o IBGE criar ou renomear município (é raro).
"""
import json
from pathlib import Path

import requests
from django.core.management.base import BaseCommand, CommandError

URL = 'https://servicodados.ibge.gov.br/api/v1/localidades/municipios?view=nivelado'
DESTINO = Path(__file__).resolve().parents[2] / 'static' / 'analysis' / 'data' / 'brasil_municipios.json'


class Command(BaseCommand):
    help = 'Baixa a lista de municípios do IBGE para o "Ir para" do mapa.'
    requires_system_checks = []

    def handle(self, *args, **options):
        try:
            resposta = requests.get(URL, timeout=60)
            resposta.raise_for_status()
            dados = resposta.json()
        except (requests.RequestException, ValueError) as erro:
            raise CommandError(f'Não foi possível baixar a lista do IBGE: {erro}')

        municipios = sorted(
            {(str(m['municipio-id']), m['municipio-nome'], m['UF-sigla']) for m in dados},
            key=lambda m: m[0],
        )
        if len(municipios) < 5000:
            raise CommandError(f'O IBGE devolveu só {len(municipios)} municípios; arquivo mantido.')

        DESTINO.write_text(
            json.dumps([list(m) for m in municipios], ensure_ascii=False, separators=(',', ':')),
            encoding='utf-8',
        )
        self.stdout.write(self.style.SUCCESS(f'{len(municipios)} municípios gravados em {DESTINO.name}.'))
