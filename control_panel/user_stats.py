"""Números e gráficos da tela de Usuários do painel."""
import zlib
from collections import Counter
from datetime import timedelta

from django.contrib.auth.models import User
from django.db.models import Count, F, Max, Q
from django.db.models.functions import TruncDate
from django.utils import timezone

from analysis.models import SearchHistory
from authentication import municipios
from authentication.models import UserProfile

from . import storage_charts as charts

AVATAR_COLORS = 6
TOP_SLICES = 5


def plural(n, um, varios):
    return f"{n} {um if n == 1 else varios}"


def fmt_usuarios(n):
    return plural(int(n), 'usuário', 'usuários')


def fmt_buscas(n):
    return plural(int(n), 'busca', 'buscas')


def avatar_color(username):
    """Cor estável por usuário (não muda de uma visita para outra)."""
    return f"var(--series-{zlib.crc32(username.encode()) % AVATAR_COLORS + 1})"


def last_seen(when, now):
    if when is None:
        return 'Nunca entrou'
    delta = now - when
    if delta < timedelta(hours=1):
        return 'Agora há pouco'
    if delta < timedelta(days=1):
        return f"Há {plural(int(delta.total_seconds() // 3600), 'hora', 'horas')}"
    if delta < timedelta(days=30):
        return f"Há {plural(delta.days, 'dia', 'dias')}"
    if delta < timedelta(days=365):
        return f"Há {plural(delta.days // 30, 'mês', 'meses')}"
    return f"Há {plural(delta.days // 365, 'ano', 'anos')}"


def activity_level(when, now):
    if when is None:
        return 'nunca'
    days = (now - when).days
    if days <= 7:
        return 'semana'
    if days <= 30:
        return 'mes'
    return 'inativo'


def _segments(counter, labels, other_label='Outros'):
    """Maiores fatias em ordem fixa de cor; o restante vira uma fatia cinza."""
    items = [(k, v) for k, v in counter.most_common() if k]
    segments = [
        {'label': labels.get(k, k), 'value': v, 'color': f'var(--series-{i + 1})'}
        for i, (k, v) in enumerate(items[:TOP_SLICES])
    ]
    rest = sum(v for _, v in items[TOP_SLICES:])
    if rest:
        segments.append({'label': other_label, 'value': rest, 'color': charts.OTHER_COLOR})
    if counter.get(''):
        segments.append({'label': 'Não informado', 'value': counter[''], 'color': 'var(--free)'})
    return segments


def _cumulative_series(join_dates, today):
    if not join_dates:
        return []
    start = min(join_dates)
    per_day = Counter(join_dates)
    series, total, day = [], 0, start
    while day <= today:
        total += per_day.get(day, 0)
        series.append((day, total))
        day += timedelta(days=1)
    if len(series) == 1:  # base criada hoje: estende para ter uma linha
        series.insert(0, (start - timedelta(days=1), 0))
    return series


def build_users_dashboard(now=None):
    now = now or timezone.now()
    today = timezone.localdate(now)
    users = list(User.objects.values('id', 'is_staff', 'date_joined', 'last_login'))
    total = len(users)
    profiles = {p['user_id']: p for p in UserProfile.objects.values(
        'user_id', 'profissao', 'objetivos', 'onboarding_completo', 'vinculo',
        'municipio', 'volume_mensal', 'origem', 'aceita_contato')}

    # Situação do cadastro
    admins = sum(1 for u in users if u['is_staff'])
    completos = sum(1 for u in users if not u['is_staff'] and profiles.get(u['id'], {}).get('onboarding_completo'))
    pendentes = total - admins - completos

    # Engajamento pelo último acesso
    levels = Counter(activity_level(u['last_login'], now) for u in users)
    ativos_30 = levels['semana'] + levels['mes']

    # Novos usuários: 30 dias contra os 30 anteriores
    novos_30 = sum(1 for u in users if u['date_joined'] >= now - timedelta(days=30))
    novos_ant = sum(1 for u in users if now - timedelta(days=60) <= u['date_joined'] < now - timedelta(days=30))

    join_dates = [timezone.localdate(u['date_joined']) for u in users]
    growth = _cumulative_series(join_dates, today)

    # Buscas por dia nos últimos 30 dias (dias sem busca entram como zero)
    since = today - timedelta(days=29)
    per_day = dict(
        SearchHistory.objects.filter(created_at__date__gte=since)
        .annotate(dia=TruncDate('created_at')).values('dia').annotate(n=Count('id')).values_list('dia', 'n')
    )
    search_series = [(since + timedelta(days=i), per_day.get(since + timedelta(days=i), 0)) for i in range(30)]
    buscas_30 = sum(n for _, n in search_series)

    # Quem mais usa (30 dias)
    top_rows = list(
        SearchHistory.objects.filter(created_at__gte=now - timedelta(days=30), user__isnull=False)
        .values('user__username').annotate(n=Count('id'), ultima=Max('created_at')).order_by('-n')[:6]
    )
    top_users = [{
        'username': r['user__username'],
        'initial': r['user__username'][:1].upper(),
        'color': avatar_color(r['user__username']),
        'count': fmt_buscas(r['n']),
        'share': charts.format_percent_br(r['n'] / buscas_30 * 100 if buscas_30 else 0, 0),
        'share_css': charts._n(r['n'] / buscas_30 * 100 if buscas_30 else 0),
        'last': last_seen(r['ultima'], now),
    } for r in top_rows]

    def contar(campo):
        return Counter(profiles.get(u['id'], {}).get(campo, '') for u in users)

    profissoes = contar('profissao')
    # Objetivos: cada usuário pode marcar mais de um, então a soma das
    # fatias é o número de marcações (quem não respondeu conta uma vez).
    objetivos = Counter()
    for u in users:
        objetivos.update(profiles.get(u['id'], {}).get('objetivos') or [''])
    aceitam_contato = sum(1 for u in users if profiles.get(u['id'], {}).get('aceita_contato'))

    pct = lambda n: (n / total * 100) if total else 0
    donut = lambda segs, **kw: charts.build_donut(segs, fmt=fmt_usuarios, **kw)

    return {
        'total': total,
        'admins': admins,
        'novos_30': novos_30,
        'novos_delta': novos_30 - novos_ant,
        'ativos_30': ativos_30,
        'ativos_pct': charts.format_percent_br(pct(ativos_30), 0),
        'ativos_css': charts._n(pct(ativos_30)),
        'completos_pct': charts.format_percent_br(pct(completos + admins), 0),
        'completos_css': charts._n(pct(completos + admins)),
        'pendentes': pendentes,
        'completos_total': completos + admins,
        'buscas_30': buscas_30,
        'buscas_por_ativo': (f"{buscas_30 / ativos_30:.1f}".replace('.', ',') if ativos_30 else '0'),
        'spark_total': charts.build_sparkline([v for _, v in growth[-60:]]),
        'spark_buscas': charts.build_sparkline([v for _, v in search_series]),
        'growth_chart': charts.build_time_chart(growth, kind='count', chart_id='chart-crescimento', fmt=fmt_usuarios),
        'search_chart': charts.build_time_chart(search_series, kind='count', chart_id='chart-buscas', fmt=fmt_buscas),
        'engagement_donut': donut([
            {'label': 'Ativos na semana', 'value': levels['semana'], 'color': 'var(--series-1)', 'hint': 'Entraram nos últimos 7 dias'},
            {'label': 'Ativos no mês', 'value': levels['mes'], 'color': 'var(--series-3)', 'hint': 'Entre 8 e 30 dias atrás'},
            {'label': 'Inativos', 'value': levels['inativo'], 'color': 'var(--series-4)', 'hint': 'Sem entrar há mais de 30 dias'},
            {'label': 'Nunca entraram', 'value': levels['nunca'], 'color': 'var(--free)'},
        ]),
        'status_donut': donut([
            {'label': 'Cadastro completo', 'value': completos, 'color': 'var(--series-3)'},
            {'label': 'Onboarding pendente', 'value': pendentes, 'color': 'var(--series-4)'},
            {'label': 'Administradores', 'value': admins, 'color': 'var(--series-7)'},
        ]),
        'profissao_donut': donut(_segments(profissoes, dict(UserProfile.PROFISSAO_CHOICES), 'Outras profissões')),
        'objetivo_donut': charts.build_donut(_segments(objetivos, UserProfile.OBJETIVO_LABELS),
                                             fmt=lambda n: plural(int(n), 'marcação', 'marcações')),
        'vinculo_donut': donut(_segments(contar('vinculo'), dict(UserProfile.VINCULO_CHOICES))),
        'municipio_donut': donut(_segments(contar('municipio'), municipios.nomes(), 'Outros municípios')),
        'volume_donut': donut(_segments(contar('volume_mensal'), dict(UserProfile.VOLUME_CHOICES))),
        'origem_donut': donut(_segments(contar('origem'), dict(UserProfile.ORIGEM_CHOICES))),
        'aceitam_contato': aceitam_contato,
        'top_users': top_users,
    }


# --------------------------------------------------------------------------
# Lista de usuários com filtros
# --------------------------------------------------------------------------

STATUS_FILTROS = {
    'admin': ('Administradores', Q(is_staff=True)),
    'completo': ('Cadastro completo', Q(is_staff=False, profile__onboarding_completo=True)),
    'pendente': ('Onboarding pendente', Q(is_staff=False) & (Q(profile__onboarding_completo=False) | Q(profile__isnull=True))),
    'contato': ('Aceitam contato', Q(profile__aceita_contato=True)),
}

ORDENS = {
    'recentes': ('Mais recentes', ['-date_joined']),
    'acesso': ('Último acesso', ['-last_login', '-date_joined']),
    'buscas': ('Mais buscas', ['-num_buscas', '-date_joined']),
    'nome': ('Nome (A–Z)', ['username']),
}


def filter_users(params):
    """Aplica busca/filtros/ordem da querystring. Devolve (queryset, filtros)."""
    qs = (User.objects.select_related('profile').prefetch_related('groups')
          .annotate(num_buscas=Count('search_history', distinct=True)))
    q = params.get('q', '').strip()
    status = params.get('status', '')
    grupo = params.get('grupo', '')
    ordem = params.get('ordem', '') if params.get('ordem', '') in ORDENS else 'recentes'

    if q:
        qs = qs.filter(Q(username__icontains=q) | Q(email__icontains=q)
                       | Q(first_name__icontains=q) | Q(last_name__icontains=q)
                       | Q(profile__nome__icontains=q) | Q(profile__whatsapp__icontains=q)
                       | Q(profile__empresa__icontains=q))
    if status in STATUS_FILTROS:
        qs = qs.filter(STATUS_FILTROS[status][1])
    else:
        status = ''
    if grupo == 'sem':
        qs = qs.filter(groups__isnull=True)
    elif grupo.isdigit():
        qs = qs.filter(groups__pk=int(grupo))
    else:
        grupo = ''

    order = ORDENS[ordem][1]
    if ordem == 'acesso':
        order = [F('last_login').desc(nulls_last=True), '-date_joined']
    qs = qs.order_by(*order).distinct()
    filtros = {'q': q, 'status': status, 'grupo': grupo, 'ordem': ordem,
               'ativos': bool(q or status or grupo)}
    return qs, filtros


def decorate_user(usuario, now):
    usuario.avatar_color = avatar_color(usuario.username)
    usuario.last_seen = last_seen(usuario.last_login, now)
    usuario.activity = activity_level(usuario.last_login, now)
    usuario.access_group_ids = {g.pk for g in usuario.groups.all()}
    return usuario
