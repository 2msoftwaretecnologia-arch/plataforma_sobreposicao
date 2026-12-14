from functools import wraps

from django.contrib import messages
from django.contrib.auth.models import User, Group
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from analysis.models import SearchHistory
from analysis.services.view_services.imagery_service import imagery_config
from analysis.services.view_services.result_map_formatter import format_data_map
from kernel.utils import cached_model_count, reset_db

from . import storage_charts as charts
from . import base_stats, search_stats, usage_stats, user_stats, utils
from .bases_config import BASES_CONFIG, get_bases_config, get_toggleable_fields
from .column_toggle_service import get_active_map_for_layer, set_field_active
from .layer_registry import LAYER_REGISTRY
from .tasks import process_layer_task

PERIODOS = {'7': 7, '30': 30, '90': 90}
PAINEL_TZ = 'America/Sao_Paulo'


def _horario_de_brasilia(view):
    """O projeto roda em UTC; as telas do painel mostram datas, dias e
    horários (mapa de calor) no horário de Brasília."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        with timezone.override(PAINEL_TZ):
            return view(*args, **kwargs)
    return wrapper
TOP_TABLES = 6


def _percent(part, whole):
    return (part / whole) * 100 if whole else 0


def _table_segments(rows, database_size):
    """Maiores tabelas na ordem fixa das cores; o resto do banco vira "Outras"."""
    segments = []
    for index, (name, size_bytes, rows_estimate) in enumerate(rows[:TOP_TABLES]):
        segments.append({
            'label': name,
            'value': int(size_bytes),
            'color': f'var(--series-{index + 1})',
            'rows': charts.format_count_br(rows_estimate) if rows_estimate and rows_estimate > 0 else '',
        })
    rest = database_size - sum(s['value'] for s in segments)
    if rest > 0:
        segments.append({'label': 'Outras tabelas e catálogo', 'value': rest,
                         'color': charts.OTHER_COLOR, 'rows': '', 'other': True})
    return segments


def _storage_context(snapshot, dias):
    now = timezone.now()
    total = snapshot.disk_total_bytes
    used = snapshot.disk_used_bytes
    free = max(total - used, 0)
    db_size = snapshot.database_size_bytes
    percent = _percent(used, total)
    status_code, status_label = utils.get_storage_status(percent)

    period_snapshots = utils.get_snapshots_since(dias, snapshot.hostname)
    daily = utils.get_daily_snapshots(dias, period_snapshots)
    day = lambda s: timezone.localtime(s.captured_at).date()

    disk_chart = charts.build_time_chart(
        [(day(s), _percent(s.disk_used_bytes, s.disk_total_bytes)) for s in daily],
        kind='percent', chart_id='chart-disco',
        thresholds=[(70, 'warning'), (90, 'critical')],
    )
    db_chart = charts.build_time_chart(
        [(day(s), s.database_size_bytes) for s in daily], kind='bytes', chart_id='chart-banco',
    )

    # O banco pode morar noutro volume; nunca deixa a fatia passar do usado.
    db_on_disk = min(db_size, used)
    disk_donut = charts.build_donut([
        {'label': 'Banco de dados', 'value': db_on_disk, 'color': 'var(--series-1)'},
        {'label': 'Outros arquivos', 'value': used - db_on_disk, 'color': 'var(--series-2)'},
        {'label': 'Livre', 'value': free, 'color': 'var(--free)'},
    ])

    composition = utils.get_database_composition()
    composition_donut = charts.build_donut([
        {'label': 'Dados das tabelas', 'value': composition['data'], 'color': 'var(--series-1)',
         'hint': 'Linhas guardadas nas tabelas'},
        {'label': 'Índices', 'value': composition['indexes'], 'color': 'var(--series-3)',
         'hint': 'Atalhos que aceleram as buscas espaciais'},
        {'label': 'TOAST', 'value': composition['toast'], 'color': 'var(--series-7)',
         'hint': 'Valores grandes guardados à parte, como geometrias extensas'},
    ])

    tables_donut = charts.build_donut(_table_segments(utils.get_top_tables(TOP_TABLES), db_size),
                                      size=260, thickness=40)

    db_growth = None
    if len(daily) >= 2:
        delta = daily[-1].database_size_bytes - daily[0].database_size_bytes
        db_growth = {
            'value': ('+' if delta >= 0 else '−') + charts.format_bytes_br(abs(delta)),
            'percent': charts.format_percent_br(_percent(abs(delta), daily[0].database_size_bytes)),
            'up': delta > 0,
        }

    forecast = charts.forecast_full(
        [(s.captured_at, s.disk_used_bytes) for s in period_snapshots], free, now,
    )

    return {
        'dias': dias,
        'periodos': list(PERIODOS.values()),
        'database_size': charts.format_bytes_br(db_size),
        'database_share': charts.format_percent_br(_percent(db_size, total)),
        'disk_used': charts.format_bytes_br(used),
        'disk_total': charts.format_bytes_br(total),
        'disk_free': charts.format_bytes_br(free),
        'free_percent': charts.format_percent_br(100 - percent),
        'hostname': snapshot.hostname,
        'percent': charts.format_percent_br(percent),
        'status_code': status_code,
        'status_label': status_label,
        'last_updated': snapshot.captured_at,
        'gauge': charts.build_gauge(percent),
        'disk_chart': disk_chart,
        'db_chart': db_chart,
        'disk_donut': disk_donut,
        'composition': composition,
        'composition_donut': composition_donut,
        'tables_donut': tables_donut,
        'db_growth': db_growth,
        'forecast': forecast,
        'spark_db': charts.build_sparkline([s.database_size_bytes for s in daily]),
        'spark_free': charts.build_sparkline([s.disk_total_bytes - s.disk_used_bytes for s in daily]),
        'spark_disk': charts.build_sparkline([_percent(s.disk_used_bytes, s.disk_total_bytes) for s in daily]),
        'snapshot_count': len(period_snapshots),
    }


def dashboard_home_view(request):
    return redirect(reverse('control_panel:armazenamento'))


@_horario_de_brasilia
def armazenamento_view(request):
    snapshot = utils.get_or_refresh_latest_snapshot()
    dias = PERIODOS.get(request.GET.get('periodo', ''), 30)
    context = _storage_context(snapshot, dias)
    context['active_nav'] = 'armazenamento'
    return render(request, 'control_panel/armazenamento.html', context)


@require_POST
def armazenamento_refresh_view(request):
    utils.capture_storage_snapshot()
    messages.success(request, "Métricas de armazenamento atualizadas.")
    url = reverse('control_panel:armazenamento')
    periodo = request.POST.get('periodo', '')
    if periodo in PERIODOS:
        url += f'?periodo={periodo}'
    return redirect(url)


@_horario_de_brasilia
def usuarios_view(request):
    now = timezone.now()
    usuarios_qs, filtros = user_stats.filter_users(request.GET)
    paginator = Paginator(usuarios_qs, 25)
    page_obj = paginator.get_page(request.GET.get('page'))
    for usuario in page_obj:
        user_stats.decorate_user(usuario, now)

    params = request.GET.copy()
    params.pop('page', None)
    context = {
        'grupos_acesso': (Group.objects.filter(permissions__isnull=True).distinct()
                          .annotate(membros=Count('user', distinct=True)).order_by('name')),
        'active_nav': 'usuarios',
        'usuarios': page_obj,
        'page_obj': page_obj,
        'total_filtrado': paginator.count,
        'filtros': filtros,
        'status_opcoes': [(k, v[0]) for k, v in user_stats.STATUS_FILTROS.items()],
        'ordem_opcoes': [(k, v[0]) for k, v in user_stats.ORDENS.items()],
        'querystring': params.urlencode(),
        'stats': user_stats.build_users_dashboard(now),
    }
    return render(request, 'control_panel/usuarios.html', context)


@_horario_de_brasilia
def buscas_view(request):
    now = timezone.now()
    periodo, dias, inicio = search_stats.period_from(request.GET, now)
    buscas_qs, filtros = search_stats.filter_searches(request.GET, inicio)
    paginator = Paginator(buscas_qs, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    periodo_qs = SearchHistory.objects.filter(created_at__gte=inicio) if inicio else SearchHistory.objects.all()
    stats = search_stats.build_searches_dashboard(periodo_qs, dias, inicio, now)
    uso = usage_stats.build_usage_dashboard(dias, inicio, now)
    page_facts, _ = search_stats.get_facts([b.pk for b in page_obj if b.sucesso])
    search_stats.decorate_rows(page_obj, page_facts, now)

    params = request.GET.copy()
    params.pop('page', None)
    params.pop('erros', None)
    context = {
        'active_nav': 'buscas',
        'page_obj': page_obj,
        'total_filtrado': paginator.count,
        'stats': stats,
        'uso': uso,
        'filtros': filtros,
        'periodo': periodo,
        'periodo_label': search_stats.PERIODOS[periodo][0],
        'periodos': [(k, v[0]) for k, v in search_stats.PERIODOS.items()],
        'search_types': SearchHistory.SearchType.choices,
        'resultado_opcoes': [(k, v[0]) for k, v in search_stats.RESULTADOS.items()],
        'querystring': params.urlencode(),
    }
    return render(request, 'control_panel/buscas.html', context)


def busca_detalhe_view(request, pk):
    historico = get_object_or_404(SearchHistory.objects.select_related('user'), pk=pk)

    data = dict(historico.result_data or {})
    data['imagery'] = imagery_config()
    data = format_data_map(data)
    data['is_historico'] = True
    data['historico'] = historico
    data['historico_back_url'] = reverse('control_panel:buscas')
    data['historico_back_label'] = 'Voltar para Buscas'
    data['historico_eyebrow'] = 'Histórico de busca — painel administrativo'

    return render(request, 'analysis/results.html', data)


def _get_base_cfg(modelo):
    base_cfg = next((b for b in BASES_CONFIG if b['modelo'] == modelo), None)
    if base_cfg is None or modelo not in LAYER_REGISTRY:
        raise Http404(f"Base '{modelo}' não encontrada.")
    return base_cfg


def _file_info(file_mgmt, field_name):
    # Bases só de API (ex.: as do MPTO) não têm campo de arquivo.
    file_field = getattr(file_mgmt, field_name, None) if file_mgmt and field_name else None
    if not file_field:
        return None, None
    try:
        return file_field.name.rsplit('/', 1)[-1], utils.format_bytes(file_field.size)
    except (FileNotFoundError, OSError, ValueError):
        return file_field.name.rsplit('/', 1)[-1], None


@_horario_de_brasilia
def bases_dados_view(request):
    from .models import LayerAccessPolicy
    policies = {p.modelo: p for p in LayerAccessPolicy.objects.prefetch_related('grupos')}
    groups = Group.objects.filter(permissions__isnull=True).distinct().order_by('name')
    bases = get_bases_config()
    file_mgmt = utils.get_file_management()
    for base in bases:
        policy = policies.get(base['modelo'])
        base['restrita'] = policy.restrita if policy else False
        base['access_group_ids'] = {g.pk for g in policy.grupos.all()} if policy else set()
        base['total_registros'] = cached_model_count(LAYER_REGISTRY[base['modelo']]['model'])
        base['arquivo_nome'], base['arquivo_tamanho'] = _file_info(file_mgmt, base['arquivo_upload'])

        if base['total_registros'] > 0:
            base['status_code'] = 'ok'
            base['status_label'] = f"{base['total_registros']:,} registros importados".replace(',', '.')
        elif base.get('fonte_api'):
            base['status_code'] = 'pendente'
            base['status_label'] = "Sem dados — clique em Processar para buscar na API"
        elif base['arquivo_nome']:
            base['status_code'] = 'pendente'
            base['status_label'] = "Arquivo enviado, aguardando processamento"
        else:
            base['status_code'] = 'vazio'
            base['status_label'] = "Sem arquivo e sem dados"

        campos_saida = [c['saida'] for c in base['colunas_extraidas'] if c.get('saida')]
        estado = get_active_map_for_layer(base['modelo'], campos_saida)
        # Novas dicts (não mutar os itens de BASES_CONFIG, que são compartilhados
        # entre requisições) só para anotar o estado ligado/desligado de cada coluna.
        base['colunas_extraidas'] = [
            {**coluna, 'ativo': estado.get(coluna['saida']) if coluna.get('saida') else None}
            for coluna in base['colunas_extraidas']
        ]
        base['tem_colunas_togglable'] = len(campos_saida) > 0
        base['nome_curto'] = search_stats.short_base(base['nome_base'])
        base['grupos_nomes'] = [g.name for g in groups if g.pk in base['access_group_ids']]

    buscas_consideradas = base_stats.enrich(bases, timezone.now())
    context = {
        'grupos_acesso': groups,
        'active_nav': 'bases_dados',
        'bases': bases,
        'total_bases': len(bases),
        'total_colunas': sum(b['total_colunas'] for b in bases),
        'stats': base_stats.dashboard(bases, buscas_consideradas),
    }
    return render(request, 'control_panel/bases_dados.html', context)


def _voltar_para_base(modelo):
    """Volta para Bases de Dados com a base `modelo` aberta (ver bases.js)."""
    return redirect(reverse('control_panel:bases_dados') + f'#base-{modelo}')


@require_POST
def base_upload_view(request, modelo):
    base_cfg = _get_base_cfg(modelo)

    if not base_cfg.get('arquivo_upload'):
        messages.error(request, "Esta base vem de API e não recebe arquivo.")
        return _voltar_para_base(modelo)

    arquivo = request.FILES.get('arquivo')
    if not arquivo:
        messages.error(request, "Nenhum arquivo selecionado.")
        return _voltar_para_base(modelo)
    if not arquivo.name.lower().endswith(('.zip', '.gpkg')):
        messages.error(request, "O arquivo precisa ser um .zip contendo o shapefile (.shp, .dbf, .shx, ...) ou um GeoPackage (.gpkg).")
        return _voltar_para_base(modelo)

    file_mgmt = utils.get_file_management()
    if file_mgmt is None:
        messages.error(request, "Nenhum registro de Gerenciamento de Arquivos existe ainda. Crie um em /admin/ primeiro.")
        return _voltar_para_base(modelo)

    setattr(file_mgmt, base_cfg['arquivo_upload'], arquivo)
    file_mgmt.save()
    messages.success(
        request,
        f"Arquivo enviado para \"{base_cfg['nome_base']}\". Clique em \"Processar\" para importar os dados."
    )
    return _voltar_para_base(modelo)


@require_POST
def base_processar_view(request, modelo):
    base_cfg = _get_base_cfg(modelo)

    process_layer_task.delay(modelo, request.user.id if request.user.is_authenticated else None)
    messages.success(
        request,
        f"Processamento de \"{base_cfg['nome_base']}\" iniciado em segundo plano. "
        "Atualize esta página em alguns instantes para ver o resultado."
    )

    return _voltar_para_base(modelo)


@require_POST
def base_toggle_fields_view(request, modelo):
    base_cfg = _get_base_cfg(modelo)
    togglable = get_toggleable_fields(modelo)

    for campo_cfg in togglable:
        campo = campo_cfg['saida']
        ativo = bool(request.POST.get(f'campo_{campo}'))
        set_field_active(modelo, campo, ativo)

    messages.success(request, f"Colunas do resultado da análise atualizadas para \"{base_cfg['nome_base']}\".")
    return _voltar_para_base(modelo)


@require_POST
def base_excluir_view(request, modelo):
    base_cfg = _get_base_cfg(modelo)
    model_cls = LAYER_REGISTRY[modelo]['model']

    reset_db(model_cls)

    file_mgmt = utils.get_file_management()
    if file_mgmt and base_cfg.get('arquivo_upload') and getattr(file_mgmt, base_cfg['arquivo_upload']):
        setattr(file_mgmt, base_cfg['arquivo_upload'], None)
        file_mgmt.save()

    messages.success(
        request,
        f"\"{base_cfg['nome_base']}\" excluída: arquivo removido e todos os registros apagados da tabela."
    )
    return _voltar_para_base(modelo)


@require_POST
@transaction.atomic
def base_acesso_view(request, modelo):
    _get_base_cfg(modelo)
    from .models import LayerAccessPolicy
    try:
        group_ids = [int(value) for value in request.POST.getlist('grupos')]
    except ValueError:
        return HttpResponseBadRequest('Grupo inválido.')
    groups = Group.objects.filter(pk__in=group_ids, permissions__isnull=True).distinct()
    if len(group_ids) != groups.count():
        return HttpResponseBadRequest('Grupo inválido.')
    policy, _ = LayerAccessPolicy.objects.get_or_create(modelo=modelo)
    policy.restrita = request.POST.get('restrita') == '1'
    policy.save()
    policy.grupos.set(groups)
    messages.success(request, 'Acesso à base atualizado. Base restrita sem grupos fica disponível somente aos administradores.')
    return _voltar_para_base(modelo)


@require_POST
@transaction.atomic
def usuario_grupos_view(request, pk):
    user = get_object_or_404(User, pk=pk)
    available = Group.objects.filter(permissions__isnull=True).distinct()
    try:
        ids = [int(value) for value in request.POST.getlist('grupos')]
    except ValueError:
        return HttpResponseBadRequest('Grupo inválido.')
    selected = available.filter(pk__in=ids)
    if len(ids) != selected.count():
        return HttpResponseBadRequest('Grupo inválido.')
    user.groups.remove(*available)
    user.groups.add(*selected)
    messages.success(request, f'Grupos de acesso de {user.username} atualizados.')
    voltar = request.POST.get('voltar', '')
    if voltar.startswith(reverse('control_panel:usuarios')) and url_has_allowed_host_and_scheme(voltar, None):
        return redirect(voltar)
    return redirect('control_panel:usuarios')


@require_POST
def grupo_criar_view(request):
    name = request.POST.get('nome', '').strip()
    if not name or len(name) > 150:
        return HttpResponseBadRequest('Informe um nome de grupo com até 150 caracteres.')
    Group.objects.get_or_create(name=name)
    messages.success(request, 'Grupo de acesso disponível para atribuição aos usuários e às bases.')
    return redirect('control_panel:usuarios')
