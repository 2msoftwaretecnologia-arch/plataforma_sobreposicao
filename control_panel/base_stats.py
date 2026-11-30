"""Números e gráficos da tela de Bases de Dados do painel."""
from collections import defaultdict

from django.db import connection
from django.utils import timezone

from analysis.models import SearchHistory

from . import storage_charts as charts
from .layer_updates import layer_update_dates
from .models import LayerUpdate
from .search_stats import get_facts
from .user_stats import last_seen

TOP_SLICES = 6


def table_sizes(tabelas):
    """{tabela: bytes} (tabela + índices + TOAST) das tabelas pedidas."""
    if not tabelas:
        return {}
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT c.relname, pg_total_relation_size(c.oid)
            FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relkind IN ('r', 'p') AND n.nspname = 'public' AND c.relname = ANY(%s)
            """,
            [list(tabelas)],
        )
        return {name: int(size) for name, size in cursor.fetchall()}


def freshness(when, now):
    if when is None:
        return 'desconhecida', 'Sem data de atualização'
    days = (now - when).days
    if days <= 7:
        return 'recente', 'Atualizada esta semana'
    if days <= 30:
        return 'ok', 'Atualizada no último mês'
    if days <= 180:
        return 'antiga', 'Atualizada há mais de 1 mês'
    return 'velha', 'Atualizada há mais de 6 meses'


def conflict_shares():
    """{nome_base: (buscas com conflito nessa base, buscas consideradas)}.
    Usa só o que a tela de Buscas já deixou no cache (não calcula nada)."""
    ids = list(SearchHistory.objects.filter(sucesso=True).values_list('id', flat=True))
    facts, _ = get_facts(ids, compute_limit=0)
    counts = defaultdict(int)
    for f in facts.values():
        for nome in set(f.get('bases', [])):
            counts[nome] += 1
    return counts, len(facts)


def enrich(bases, now):
    """Acrescenta tamanho, datas, histórico e uso em buscas a cada base."""
    sizes = table_sizes({b['tabela'] for b in bases})
    datas = layer_update_dates()
    historico = defaultdict(list)
    for modelo, total, quando in (LayerUpdate.objects.filter(modelo__in=[b['modelo'] for b in bases])
                                  .order_by('finished_at').values_list('modelo', 'total', 'finished_at')):
        historico[modelo].append((quando, total))
    conflitos, buscas_consideradas = conflict_shares()

    for base in bases:
        size = sizes.get(base['tabela'], 0)
        base['tamanho_bytes'] = size
        base['tamanho'] = charts.format_bytes_br(size) if size else '—'
        base['registros_fmt'] = f"{base['total_registros']:,}".replace(',', '.')

        quando, origem = datas.get(base['modelo'], (None, None))
        base['atualizada_em'] = quando
        base['atualizada_rel'] = last_seen(quando, now) if quando else 'Sem data'
        base['atualizada_origem'] = {'importacao': 'última importação', 'arquivo': 'data do arquivo enviado'}.get(origem, '')
        base['frescor'], base['frescor_label'] = freshness(quando, now)

        hist = historico.get(base['modelo'], [])
        base['importacoes'] = [
            {'quando': timezone.localtime(q).strftime('%d/%m/%Y %H:%M'), 'rel': last_seen(q, now),
             'total': f"{t:,}".replace(',', '.')}
            for q, t in reversed(hist[-5:])
        ]
        base['importacoes_n'] = len(hist)
        base['spark_registros'] = charts.build_sparkline([t for _, t in hist[-20:]], width=200, height=40) if len(hist) > 1 else None

        n = conflitos.get(base['nome_base'], 0)
        share = n / buscas_consideradas * 100 if buscas_consideradas else 0
        base['conflito_n'] = n
        base['conflito_pct'] = charts.format_percent_br(share, 0)
        base['conflito_css'] = charts._n(share)
        base['tipo_fonte'] = 'api' if base.get('fonte_api') else 'arquivo'
    return buscas_consideradas


def dashboard(bases, buscas_consideradas):
    total = len(bases)
    com_dados = sum(1 for b in bases if b['status_code'] == 'ok')
    pendentes = sum(1 for b in bases if b['status_code'] == 'pendente')
    vazias = total - com_dados - pendentes
    restritas = sum(1 for b in bases if b['restrita'])
    registros = sum(b['total_registros'] for b in bases)
    espaco = sum(b['tamanho_bytes'] for b in bases)
    pct = lambda n, d: n / d * 100 if d else 0

    por_tamanho = sorted(bases, key=lambda b: b['tamanho_bytes'], reverse=True)
    segs = [{'label': b['nome_curto'], 'value': b['tamanho_bytes'], 'color': f'var(--series-{i + 1})'}
            for i, b in enumerate(por_tamanho[:TOP_SLICES]) if b['tamanho_bytes']]
    resto = sum(b['tamanho_bytes'] for b in por_tamanho[TOP_SLICES:])
    if resto:
        segs.append({'label': f'Outras {total - TOP_SLICES} bases', 'value': resto, 'color': charts.OTHER_COLOR})

    por_registros = sorted(bases, key=lambda b: b['total_registros'], reverse=True)
    reg_segs = [{'label': b['nome_curto'], 'value': b['total_registros'], 'color': f'var(--series-{i + 1})'}
                for i, b in enumerate(por_registros[:TOP_SLICES]) if b['total_registros']]
    reg_resto = sum(b['total_registros'] for b in por_registros[TOP_SLICES:])
    if reg_resto:
        reg_segs.append({'label': f'Outras {total - TOP_SLICES} bases', 'value': reg_resto, 'color': charts.OTHER_COLOR})

    frescor = defaultdict(int)
    for b in bases:
        frescor[b['frescor']] += 1

    fmt_bases = lambda n: f"{int(n)} base{'s' if int(n) != 1 else ''}"
    fmt_reg = lambda n: f"{int(n):,}".replace(',', '.') + ' registros'

    conflito_rank = sorted((b for b in bases if b['conflito_n']), key=lambda b: b['conflito_n'], reverse=True)

    return {
        'total': total,
        'com_dados': com_dados,
        'com_dados_pct': charts.format_percent_br(pct(com_dados, total), 0),
        'com_dados_css': charts._n(pct(com_dados, total)),
        'pendentes': pendentes,
        'vazias': vazias,
        'restritas': restritas,
        'abertas': total - restritas,
        'registros': charts.format_count_br(registros) if registros >= 1000 else str(registros),
        'registros_exato': f"{registros:,}".replace(',', '.'),
        'espaco': charts.format_bytes_br(espaco),
        'api': sum(1 for b in bases if b.get('fonte_api')),
        'arquivo': sum(1 for b in bases if not b.get('fonte_api')),
        'recentes': frescor['recente'] + frescor['ok'],
        'recentes_pct': charts.format_percent_br(pct(frescor['recente'] + frescor['ok'], total), 0),
        'recentes_css': charts._n(pct(frescor['recente'] + frescor['ok'], total)),
        'buscas_consideradas': buscas_consideradas,
        'espaco_donut': charts.build_donut(segs),
        'registros_donut': charts.build_donut(reg_segs, fmt=fmt_reg),
        'situacao_donut': charts.build_donut([
            {'label': 'Com dados', 'value': com_dados, 'color': 'var(--series-3)'},
            {'label': 'Aguardando processamento', 'value': pendentes, 'color': 'var(--series-4)'},
            {'label': 'Sem arquivo e sem dados', 'value': vazias, 'color': 'var(--free)'},
        ], fmt=fmt_bases),
        'frescor_donut': charts.build_donut([
            {'label': 'Esta semana', 'value': frescor['recente'], 'color': 'var(--series-1)'},
            {'label': 'No último mês', 'value': frescor['ok'], 'color': 'var(--series-3)'},
            {'label': 'Há mais de 1 mês', 'value': frescor['antiga'], 'color': 'var(--series-4)'},
            {'label': 'Há mais de 6 meses', 'value': frescor['velha'], 'color': 'var(--series-8)'},
            {'label': 'Sem data', 'value': frescor['desconhecida'], 'color': 'var(--free)'},
        ], fmt=fmt_bases),
        'conflito_rank': conflito_rank[:8],
    }
