"""KPIs de uso da plataforma para a tela de Buscas do painel: o que as
pessoas mais fazem e quais satélites usam.

Junta o que já tinha histórico (buscas, lotes, assistente, suporte) com os
`UsageEvent` gravados por `usage.py`. A equipe (staff) não entra: a ideia é
ver o uso dos clientes, não os testes internos.
"""
from collections import Counter, defaultdict
from datetime import timedelta

from django.contrib.auth.models import User
from django.db import connection
from django.db.models import Count
from django.utils import timezone

from analysis.models import CrossBatch, SearchHistory
from authentication.models import ConversaSuporte
from mcp_connector.models import McpAuditLog

from . import storage_charts as charts
from .models import UsageEvent
from .usage import ACOES, satelite_de
from .user_stats import avatar_color

# Fontes que já existiam antes do registro de uso: (chave, nome, ícone, model, campo de data)
FONTES = [
    ('buscas', 'Buscas de sobreposição', 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM20 20l-4-4', SearchHistory, 'created_at'),
    ('lotes', 'Lotes de cruzamento', 'M4 6h16M4 12h16M4 18h10', CrossBatch, 'created_at'),
    ('assistente', 'Assistente (Claude / ChatGPT)', 'M4 5h16v11H8l-4 4zM8 10h8', McpAuditLog, 'created_at'),
    ('suporte', 'Chamados de suporte', 'M12 21a9 9 0 1 0-9-9c0 1.6.4 3.1 1.2 4.4L3 21l4.6-1.2A9 9 0 0 0 12 21z',
     ConversaSuporte, 'criada_em'),
]

SATELITE_CORES = {
    'Google': 'var(--series-1)', 'Esri': 'var(--series-4)', 'Sentinel-2': 'var(--series-3)',
    'Landsat': 'var(--series-7)', 'CBERS': 'var(--series-2)', 'Planet': 'var(--series-5)',
}

_tabela_ok = False


def tabela_existe():
    """A migração 0024 já foi aplicada neste banco?"""
    global _tabela_ok
    if not _tabela_ok:
        _tabela_ok = UsageEvent._meta.db_table in connection.introspection.table_names()
    return _tabela_ok


def _janela(qs, campo, inicio, fim=None):
    if inicio:
        qs = qs.filter(**{f'{campo}__gte': inicio})
    if fim:
        qs = qs.filter(**{f'{campo}__lt': fim})
    return qs


def _clientes(qs):
    return qs.exclude(user__is_staff=True)


def _pct(n, d):
    return n / d * 100 if d else 0


def _contagens(inicio, fim, eventos_ok):
    """{chave: (n, pessoas)} de cada fonte e ação no intervalo, e o conjunto de
    pessoas ativas."""
    out, ativos = {}, set()
    for chave, _, _, model, campo in FONTES:
        qs = _clientes(_janela(model.objects.all(), campo, inicio, fim))
        users = list(qs.values_list('user_id', flat=True))
        out[chave] = (len(users), len({u for u in users if u}))
        ativos.update(u for u in users if u)
    if eventos_ok:
        qs = _clientes(_janela(UsageEvent.objects.all(), 'created_at', inicio, fim))
        for row in qs.values('acao').annotate(n=Count('id'), pessoas=Count('user', distinct=True)):
            out[row['acao']] = (row['n'], row['pessoas'])
        ativos.update(qs.exclude(user=None).values_list('user_id', flat=True).distinct())
    return out, ativos


def _delta(n, anterior):
    if anterior is None:
        return None
    if not anterior:
        return {'texto': 'novo', 'dir': 'up'} if n else None
    variacao = (n - anterior) / anterior * 100
    if abs(variacao) < 1:
        return {'texto': '=', 'dir': 'flat'}
    return {'texto': f"{'▲' if variacao > 0 else '▼'} {charts.format_percent_br(abs(variacao), 0)}",
            'dir': 'up' if variacao > 0 else 'down'}


def build_usage_dashboard(dias, inicio, now):
    eventos_ok = tabela_existe()
    atual, ativos = _contagens(inicio, None, eventos_ok)
    anterior = None
    if dias:
        anterior, _ = _contagens(inicio - timedelta(days=dias), inicio, eventos_ok)

    # ---- O que as pessoas fazem (a "tela inicial" é só visita; vai à parte)
    recursos = []
    for chave, nome, icone, _, _ in FONTES:
        recursos.append((chave, nome, icone))
    for acao, (nome, icone) in ACOES.items():
        if acao != 'tela':
            recursos.append((acao, nome, icone))
    linhas = []
    for chave, nome, icone in recursos:
        n, pessoas = atual.get(chave, (0, 0))
        if not n:
            continue
        linhas.append({
            'key': chave, 'label': nome, 'icon': icone, 'n': n, 'count': charts.format_count_br(n),
            'pessoas': pessoas,
            'delta': _delta(n, anterior.get(chave, (0, 0))[0]) if anterior is not None else None,
        })
    linhas.sort(key=lambda r: (-r['pessoas'], -r['n']))
    total_ativos = len(ativos)
    for r in linhas:
        r['alcance_css'] = charts._n(_pct(r['pessoas'], total_ativos))
        r['alcance'] = charts.format_percent_br(_pct(r['pessoas'], total_ativos), 0)

    # ---- Satélites
    sat_qs = (_clientes(_janela(UsageEvent.objects.filter(acao='satelite'), 'created_at', inicio))
              if eventos_ok else UsageEvent.objects.none())
    por_versao = list(sat_qs.values('detalhe').annotate(n=Count('id'), pessoas=Count('user', distinct=True)))
    familias, fam_pessoas = Counter(), defaultdict(set)
    for row in sat_qs.values('detalhe', 'user_id').annotate(n=Count('id')):
        fam = satelite_de(row['detalhe'])
        familias[fam] += row['n']
        if row['user_id']:
            fam_pessoas[fam].add(row['user_id'])
    total_sat = sum(familias.values())
    sat_segs = [{
        'label': fam, 'value': n, 'color': SATELITE_CORES.get(fam, f'var(--series-{(i % 8) + 1})'),
        'hint': f"{len(fam_pessoas[fam])} pessoa{'s' if len(fam_pessoas[fam]) != 1 else ''}",
    } for i, (fam, n) in enumerate(familias.most_common())]
    versoes = [{
        'label': r['detalhe'] or '—', 'satelite': satelite_de(r['detalhe']),
        'count': r['n'], 'pessoas': r['pessoas'],
        'share': charts.format_percent_br(_pct(r['n'], total_sat), 0), 'share_css': charts._n(_pct(r['n'], total_sat)),
        'color': SATELITE_CORES.get(satelite_de(r['detalhe']), 'var(--series-other)'),
    } for r in sorted(por_versao, key=lambda r: -r['n'])[:8]]

    # Quem mais usa imagens, com o satélite preferido de cada um
    por_pessoa = defaultdict(Counter)
    for row in sat_qs.exclude(user=None).values('user__username', 'detalhe').annotate(n=Count('id')):
        por_pessoa[row['user__username']][satelite_de(row['detalhe'])] += row['n']
    usuarios_sat = []
    for username, cont in sorted(por_pessoa.items(), key=lambda kv: -sum(kv[1].values()))[:6]:
        fav, fav_n = cont.most_common(1)[0]
        n = sum(cont.values())
        usuarios_sat.append({
            'username': username, 'initial': username[:1].upper(), 'color': avatar_color(username),
            'n': n, 'favorito': fav, 'favorito_pct': charts.format_percent_br(_pct(fav_n, n), 0),
            'satelites': len(cont), 'fav_color': SATELITE_CORES.get(fav, 'var(--series-other)'),
        })

    # Camadas temáticas, downloads e interface
    def _detalhes(acao, limite=6):
        if not eventos_ok:
            return []
        qs = _clientes(_janela(UsageEvent.objects.filter(acao=acao), 'created_at', inicio))
        rows = list(qs.values('detalhe').annotate(n=Count('id'), pessoas=Count('user', distinct=True)).order_by('-n'))
        total = sum(r['n'] for r in rows)
        return [{'label': r['detalhe'] or '—', 'count': r['n'], 'pessoas': r['pessoas'],
                 'share': charts.format_percent_br(_pct(r['n'], total), 0),
                 'share_css': charts._n(_pct(r['n'], total))} for r in rows[:limite]]

    telas = _detalhes('tela')
    sat_pessoas = len(set().union(*fam_pessoas.values())) if fam_pessoas else 0
    desde = (UsageEvent.objects.order_by('created_at').values_list('created_at', flat=True).first()
             if eventos_ok else None)
    clientes = User.objects.filter(is_active=True, is_staff=False).count()
    top = linhas[0] if linhas else None
    fav = familias.most_common(1)[0] if familias else None

    return {
        'eventos_ok': eventos_ok,
        'desde': timezone.localtime(desde) if desde else None,
        'ativos': total_ativos,
        'clientes': clientes,
        'ativos_pct': charts.format_percent_br(_pct(total_ativos, clientes), 0) if clientes else '—',
        'ativos_css': charts._n(_pct(total_ativos, clientes)),
        'acoes_total': sum(r['n'] for r in linhas),
        'top': top,
        'sat_favorito': fav[0] if fav else '',
        'sat_favorito_pct': charts.format_percent_br(_pct(fav[1], total_sat), 0) if fav else '',
        'sat_pessoas': sat_pessoas,
        'sat_pessoas_pct': charts.format_percent_br(_pct(sat_pessoas, total_ativos), 0) if total_ativos else '—',
        'sat_pessoas_css': charts._n(_pct(sat_pessoas, total_ativos)),
        'sat_total': total_sat,
        'recursos': linhas,
        'sat_donut': charts.build_donut(sat_segs, fmt=lambda v: f"{v:,.0f}".replace(',', '.')),
        'versoes': versoes,
        'usuarios_sat': usuarios_sat,
        'tematicas': _detalhes('tematica'),
        'telas': telas,
        'tela_top': telas[0] if telas else None,
    }
