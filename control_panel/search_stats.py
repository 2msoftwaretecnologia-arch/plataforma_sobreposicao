"""Números, gráficos e mapa da tela de Buscas do painel.

O `result_data` de cada busca é um JSON grande (geometrias de todas as
sobreposições), lento de ler em massa. Como uma busca não muda depois de
gravada, o que o painel precisa dela ("fatos": ponto no mapa, município,
tempo de execução e bases com conflito) é extraído uma única vez, por SQL, e
guardado no cache sem prazo. Buscas novas são calculadas ao serem gravadas
(ver `signals.py`); as antigas, aos poucos a cada visita ou de uma vez com
`manage.py preparar_painel_buscas`.
"""
import re
from collections import Counter, defaultdict
from datetime import timedelta
from statistics import median

from django.core.cache import cache
from django.db import connection
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from analysis.models import SearchHistory

from . import storage_charts as charts
from .user_stats import avatar_color, fmt_buscas, last_seen

FACTS_KEY = 'painel:busca:v1:{}'
FACTS_BATCH = 15
TOP_SLICES = 5
MAP_POPUP_BUSCAS = 6  # buscas listadas ao clicar num ponto do mapa (as mais recentes)

PERIODOS = {'7': ('7 dias', 7), '30': ('30 dias', 30), '90': ('90 dias', 90), 'tudo': ('Tudo', None)}

RESULTADOS = {
    'conflito': ('Com conflito', Q(sucesso=True, conflitos_count__gt=0)),
    'limpa': ('Sem conflito', Q(sucesso=True, conflitos_count=0)),
    'erro': ('Com erro', Q(sucesso=False)),
}

TIPO_ICONES = {
    'car': 'M4 5h16v14H4zM8 9h8M8 13h5',
    'shapefile': 'M12 3 3 8l9 5 9-5zM3 13l9 5 9-5',
    'kml': 'M12 21s-7-6.2-7-11a7 7 0 0 1 14 0c0 4.8-7 11-7 11zM12 12.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z',
    'coordenadas': 'M12 3v4M12 17v4M3 12h4M17 12h4M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8z',
    'demonstrativo': 'M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6',
    'recibo': 'M7 3h7l5 5v13H7zM14 3v5h5M10 14l2 2 4-4',
    'sigef': 'M4 20 9 4l6 9 5-5M4 20h16',
}

DIAS_SEMANA = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom']
HEAT_RAMP = ['#cce3fd', '#84b9f3', '#338ced', '#1b64be', '#0e3d7e']

_FACTS_SQL = """
WITH base AS (
    SELECT h.id, h.result_data->'resultado' AS r
    FROM tb_search_history h
    WHERE h.id = ANY(%s)
), dados AS (
    SELECT id,
           CASE WHEN r->>'tempo_execucao_segundos' ~ '^[0-9.eE+-]+$'
                THEN (r->>'tempo_execucao_segundos')::float END AS tempo,
           CASE WHEN r->>'alvo_wkt' LIKE '%%POLYGON%%'
                THEN ST_PointOnSurface(ST_SetSRID(ST_GeomFromText(r->>'alvo_wkt'), 4674)) END AS pt,
           ARRAY(
               SELECT b->>'nome_base'
               FROM jsonb_array_elements(CASE WHEN jsonb_typeof(r->'resultados_por_base') = 'array'
                                              THEN r->'resultados_por_base' ELSE '[]'::jsonb END) b
               WHERE COALESCE(NULLIF(b->>'total_areas_com_sobreposicao', '')::int, 0) > 0
           ) AS bases
    FROM base
)
SELECT d.id, d.tempo, ST_Y(d.pt), ST_X(d.pt), m."NOME", d.bases
FROM dados d
LEFT JOIN LATERAL (
    SELECT "NOME" FROM tb_area_municipios m
    WHERE d.pt IS NOT NULL AND ST_Intersects(m.geometria_util, d.pt) LIMIT 1
) m ON true
"""


# --------------------------------------------------------------------------
# Fatos por busca (com cache permanente)
# --------------------------------------------------------------------------

def compute_facts(ids):
    """Extrai e guarda no cache os fatos das buscas `ids`. Devolve {id: fatos}."""
    ids = list(ids)
    if not ids:
        return {}
    with connection.cursor() as cursor:
        cursor.execute(_FACTS_SQL, [ids])
        rows = cursor.fetchall()
    facts = {}
    for pk, tempo, lat, lon, municipio, bases in rows:
        facts[pk] = {
            'tempo': tempo,
            'lat': round(lat, 5) if lat is not None else None,
            'lon': round(lon, 5) if lon is not None else None,
            'municipio': municipio or '',
            'bases': list(bases or []),
        }
    for pk in ids:  # id sem linha (apagado no meio do caminho): não tenta de novo
        facts.setdefault(pk, {'tempo': None, 'lat': None, 'lon': None, 'municipio': '', 'bases': []})
    cache.set_many({FACTS_KEY.format(pk): f for pk, f in facts.items()}, timeout=None)
    return facts


def get_facts(ids, compute_limit=FACTS_BATCH):
    """Fatos das buscas `ids` (na ordem dada, mais importantes primeiro).
    Calcula no máximo `compute_limit` que faltam. Devolve (fatos, faltando)."""
    ids = list(ids)
    cached = cache.get_many([FACTS_KEY.format(pk) for pk in ids])
    facts = {pk: cached[FACTS_KEY.format(pk)] for pk in ids if FACTS_KEY.format(pk) in cached}
    missing = [pk for pk in ids if pk not in facts]
    if missing and compute_limit:
        facts.update(compute_facts(missing[:compute_limit]))
        missing = missing[compute_limit:]
    return facts, len(missing)


# --------------------------------------------------------------------------
# Formatação
# --------------------------------------------------------------------------

def short_base(nome):
    return re.sub(r'^Base de (Dados )?(de |do |da )?', '', nome or '').strip() or nome


def fmt_ha(value):
    if value is None:
        return '—'
    if value >= 1000:
        return f"{value:,.0f}".replace(',', '.') + ' ha'
    return f"{value:.1f}".replace('.', ',') + ' ha'


def fmt_seconds(value):
    if value is None:
        return '—'
    return f"{value:.1f}".replace('.', ',') + ' s'


def fmt_big(value):
    value = float(value or 0)
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}".replace('.', ',') + ' mi'
    if value >= 10_000:
        return f"{value / 1_000:.0f} mil"
    return f"{value:,.0f}".replace(',', '.')


# --------------------------------------------------------------------------
# Filtros
# --------------------------------------------------------------------------

def period_from(params, now):
    periodo = params.get('periodo', '30')
    if periodo not in PERIODOS:
        periodo = '30'
    dias = PERIODOS[periodo][1]
    inicio = now - timedelta(days=dias) if dias else None
    return periodo, dias, inicio


def filter_searches(params, inicio):
    qs = SearchHistory.objects.select_related('user').defer('result_data')
    if inicio:
        qs = qs.filter(created_at__gte=inicio)
    tipo = params.get('tipo', '').strip()
    if tipo in SearchHistory.SearchType.values:
        qs = qs.filter(search_type=tipo)
    else:
        tipo = ''
    resultado = params.get('resultado', '')
    if params.get('erros') == '1':  # links antigos
        resultado = 'erro'
    if resultado in RESULTADOS:
        qs = qs.filter(RESULTADOS[resultado][1])
    else:
        resultado = ''
    q = params.get('q', '').strip()
    if q:
        qs = qs.filter(Q(car_input__icontains=q) | Q(municipio__icontains=q) | Q(user__username__icontains=q))
    return qs, {'tipo': tipo, 'resultado': resultado, 'q': q, 'ativos': bool(tipo or resultado or q)}


# --------------------------------------------------------------------------
# Painel
# --------------------------------------------------------------------------

def _heatmap(datas):
    grid = [[0] * 24 for _ in range(7)]
    for dt in datas:
        local = timezone.localtime(dt)
        grid[local.weekday()][local.hour] += 1
    peak = max(max(row) for row in grid)
    rows = []
    for d, row in enumerate(grid):
        cells = []
        for h, n in enumerate(row):
            level = 0 if n == 0 else min(len(HEAT_RAMP), 1 + int((n / peak) * len(HEAT_RAMP) - 1e-9)) if peak else 0
            cells.append({
                'n': n, 'level': level,
                'color': HEAT_RAMP[level - 1] if level else '',
                'tip': f"{DIAS_SEMANA[d]}, {h:02d}h–{h + 1:02d}h",
                'value': fmt_buscas(n),
            })
        rows.append({'label': DIAS_SEMANA[d], 'cells': cells, 'total': sum(row)})
    busiest = max(((d, h) for d in range(7) for h in range(24)), key=lambda dh: grid[dh[0]][dh[1]])
    total = sum(map(sum, grid))
    por_dia = [sum(row) for row in grid]
    por_hora = [sum(grid[d][h] for d in range(7)) for h in range(24)]
    melhor_dia = max(range(7), key=lambda d: por_dia[d])
    melhor_hora = max(range(24), key=lambda h: por_hora[h])
    comercial = sum(grid[d][h] for d in range(5) for h in range(8, 18))
    return {
        'rows': rows,
        'hours': [f"{h:02d}h" if h % 3 == 0 else '' for h in range(24)],
        'ramp': HEAT_RAMP,
        'peak': peak,
        'busiest': (f"{DIAS_SEMANA[busiest[0]]}, {busiest[1]:02d}h" if peak else ''),
        'resumo': [
            {'label': 'Dia mais movimentado', 'value': DIAS_SEMANA[melhor_dia],
             'note': charts.format_percent_br(por_dia[melhor_dia] / total * 100, 0) + ' das buscas'},
            {'label': 'Horário de pico', 'value': f"{melhor_hora:02d}h–{melhor_hora + 1:02d}h",
             'note': fmt_buscas(por_hora[melhor_hora])},
            {'label': 'Fora do horário comercial', 'value': charts.format_percent_br((total - comercial) / total * 100, 0),
             'note': 'noites, madrugadas e fins de semana'},
        ] if total else [],
    }


def _ranked(counter, total, color_from_slot=True):
    items = []
    for i, (label, n) in enumerate(counter.most_common(8)):
        share = n / total * 100 if total else 0
        items.append({
            'label': label, 'n': n, 'count': fmt_buscas(n),
            'share': charts.format_percent_br(share, 0), 'share_css': charts._n(share),
            'color': f'var(--series-{(i % 6) + 1})' if color_from_slot else 'var(--accent)',
        })
    return items


def _map_buscas(rows):
    """As buscas mais recentes de um ponto do mapa, para a janela que abre
    ao clicar nele (cada uma leva ao resultado em `busca_detalhe`)."""
    labels_tipo = dict(SearchHistory.SearchType.choices)
    recentes = sorted(rows, key=lambda r: r['created_at'], reverse=True)[:MAP_POPUP_BUSCAS]
    return [{
        'url': reverse('control_panel:busca_detalhe', args=[r['id']]),
        'quem': r['user__username'] or 'usuário removido',
        'quando': timezone.localtime(r['created_at']).strftime('%d/%m/%Y %H:%M'),
        'alvo': r['car_input'] or labels_tipo.get(r['search_type'], r['search_type']),
        'conflitos': r['conflitos_count'],
    } for r in recentes]


def build_searches_dashboard(qs_periodo, dias, inicio, now):
    rows = list(qs_periodo.values('id', 'search_type', 'sucesso', 'conflitos_count', 'area_ha',
                                  'created_at', 'user_id', 'user__username', 'car_input'))
    total = len(rows)
    ok = [r for r in rows if r['sucesso']]
    erros = total - len(ok)
    com_conflito = sum(1 for r in ok if r['conflitos_count'] > 0)
    area_total = sum(r['area_ha'] or 0 for r in ok)
    pessoas = len({r['user_id'] for r in rows if r['user_id']})

    prev_total = None
    if dias:
        prev_total = SearchHistory.objects.filter(created_at__gte=inicio - timedelta(days=dias),
                                                  created_at__lt=inicio).count()

    # Fatos: mais recentes primeiro, para o que aparece na tela vir antes.
    facts, faltando = get_facts([r['id'] for r in sorted(ok, key=lambda r: r['created_at'], reverse=True)])
    with_facts = [facts[r['id']] for r in ok if r['id'] in facts]
    tempos = [f['tempo'] for f in with_facts if f.get('tempo') is not None]

    # Série diária (dias sem busca entram como zero)
    hoje = timezone.localdate(now)
    if dias:
        inicio_dia = hoje - timedelta(days=dias - 1)
    else:
        inicio_dia = min((timezone.localdate(r['created_at']) for r in rows), default=hoje)
    por_dia = Counter(timezone.localdate(r['created_at']) for r in rows)
    n_dias = (hoje - inicio_dia).days + 1
    serie = [(inicio_dia + timedelta(days=i), por_dia.get(inicio_dia + timedelta(days=i), 0)) for i in range(n_dias)]

    # Tempo de resposta: mediana por dia (só dias com busca)
    tempos_dia = defaultdict(list)
    for r in ok:
        f = facts.get(r['id'])
        if f and f.get('tempo') is not None:
            tempos_dia[timezone.localdate(r['created_at'])].append(f['tempo'])
    serie_tempo = [(d, round(median(v), 2)) for d, v in sorted(tempos_dia.items())]

    tipos = Counter(r['search_type'] for r in rows)
    labels_tipo = dict(SearchHistory.SearchType.choices)
    tipo_segs = [{'label': labels_tipo.get(k, k), 'value': v, 'color': f'var(--series-{i + 1})'}
                 for i, (k, v) in enumerate(tipos.most_common(TOP_SLICES))]
    resto = sum(v for _, v in tipos.most_common()[TOP_SLICES:])
    if resto:
        tipo_segs.append({'label': 'Outros tipos', 'value': resto, 'color': charts.OTHER_COLOR})

    bases = Counter(short_base(b) for f in with_facts for b in f.get('bases', []))
    municipios = Counter(f['municipio'] for f in with_facts if f.get('municipio'))
    fora = sum(1 for f in with_facts if f.get('lat') is not None and not f.get('municipio'))

    # Mapa: agrupa buscas no mesmo lugar
    pontos = {}
    for r in ok:
        f = facts.get(r['id'])
        if not f or f.get('lat') is None:
            continue
        key = (round(f['lat'], 4), round(f['lon'], 4))
        p = pontos.setdefault(key, {'lat': f['lat'], 'lon': f['lon'], 'n': 0, 'conflito': 0,
                                    'municipio': f.get('municipio') or 'Fora do Tocantins',
                                    'ultima': r['created_at'], 'buscas': []})
        p['n'] += 1
        p['conflito'] += 1 if r['conflitos_count'] > 0 else 0
        p['ultima'] = max(p['ultima'], r['created_at'])
        p['buscas'].append(r)
    map_points = [{'lat': p['lat'], 'lon': p['lon'], 'n': p['n'], 'conflito': p['conflito'],
                   'municipio': p['municipio'], 'ultima': timezone.localtime(p['ultima']).strftime('%d/%m/%Y'),
                   'buscas': _map_buscas(p['buscas'])}
                  for p in pontos.values()]

    quem = Counter(r['user__username'] for r in rows if r['user__username'])
    pct = lambda n, d: (n / d * 100) if d else 0
    taxa = pct(len(ok), total)

    return {
        'total': total,
        'prev_total': prev_total,
        'delta': (total - prev_total) if prev_total is not None else None,
        'sucesso': len(ok),
        'erros': erros,
        'taxa': charts.format_percent_br(taxa, 0) if total else '—',
        'taxa_css': charts._n(taxa),
        'conflito_n': com_conflito,
        'conflito_pct': charts.format_percent_br(pct(com_conflito, len(ok)), 0) if ok else '—',
        'conflito_css': charts._n(pct(com_conflito, len(ok))),
        'area_total': fmt_big(area_total),
        'area_media': fmt_ha(area_total / len(ok)) if ok else '—',
        'pessoas': pessoas,
        'tempo_mediano': fmt_seconds(median(tempos)) if tempos else '—',
        'tempo_p90': fmt_seconds(sorted(tempos)[min(len(tempos) - 1, int(len(tempos) * 0.9))]) if tempos else '—',
        'faltando': faltando,
        'spark': charts.build_sparkline([v for _, v in serie[-60:]]),
        'serie_chart': charts.build_time_chart(serie, kind='count', chart_id='chart-buscas-dia', fmt=fmt_buscas),
        'tempo_chart': charts.build_time_chart(serie_tempo, kind='count', chart_id='chart-tempo', fmt=fmt_seconds,
                                               width=440, height=330),
        'heatmap': _heatmap([r['created_at'] for r in rows]) if rows else None,
        'tipo_donut': charts.build_donut(tipo_segs, fmt=fmt_buscas),
        'resultado_donut': charts.build_donut([
            {'label': 'Com conflito', 'value': com_conflito, 'color': 'var(--series-2)',
             'hint': 'Encontrou sobreposição com alguma base'},
            {'label': 'Sem conflito', 'value': len(ok) - com_conflito, 'color': 'var(--series-3)',
             'hint': 'Área livre de sobreposições'},
            {'label': 'Com erro', 'value': erros, 'color': 'var(--series-8)', 'hint': 'A análise não terminou'},
        ], fmt=fmt_buscas),
        'bases': _ranked(bases, len(with_facts)),
        'municipios': _ranked(municipios, len(with_facts)),
        'fora_to': fora,
        'map_points': map_points,
        'top_users': [{
            'username': u, 'initial': u[:1].upper(), 'color': avatar_color(u),
            'count': fmt_buscas(n), 'share': charts.format_percent_br(pct(n, total), 0),
            'share_css': charts._n(pct(n, total)),
        } for u, n in quem.most_common(5)],
        'facts_n': len(with_facts),
    }


def decorate_rows(page, facts, now):
    for busca in page:
        f = facts.get(busca.pk) or {}
        busca.tipo_icon = TIPO_ICONES.get(busca.search_type, TIPO_ICONES['car'])
        busca.municipio_exib = busca.municipio or f.get('municipio') or ''
        busca.uf_exib = busca.uf or ('TO' if f.get('municipio') else '')
        busca.tempo_exib = fmt_seconds(f.get('tempo')) if f.get('tempo') is not None else ''
        busca.area_exib = fmt_ha(busca.area_ha) if busca.area_ha is not None else '—'
        busca.quando = last_seen(busca.created_at, now)
        busca.avatar_color = avatar_color(busca.user.username) if busca.user else 'var(--series-other)'
        busca.bases_conflito = [short_base(b) for b in f.get('bases', [])]
    return page
