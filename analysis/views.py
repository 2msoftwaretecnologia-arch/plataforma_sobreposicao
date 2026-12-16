# Standard library
import io
import json
import logging
import re
import os
import tempfile
import zipfile
from dataclasses import asdict
from types import SimpleNamespace

# Django
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View
from django.templatetags.static import static

from control_panel.access_service import denied_layers, require_layer, filter_result, filter_batch_item

logger = logging.getLogger(__name__)

# Local apps – analysis
from analysis.models import CrossBatch, CrossBatchItem, SearchHistory
from analysis.services.analyze_coordinates.search_all import SearchAll
from analysis.services.analyze_coordinates.search_for_car import SearchForCar
from analysis.services.analyze_coordinates.search_for_sigef import SearchForSigef
from analysis.services.view_services import entorno_service, timeline_service
from analysis.services.view_services.report_service import _geojson as report_geojson, build_report_context
from analysis.services.view_services.imagery_service import (
    OGC_PROVIDERS,
    ImageryError,
    google_tile,
    imagery_config,
    landsat_legacy_scenes,
    landsat_legacy_tile,
    landsat_valid_year,
    landsat_year_scenes,
    provider_layers,
    provider_source_url,
    provider_tile,
    sentinel2_scenes,
    sentinel2_tile,
    sentinel2_valid_month,
    wayback_releases,
)
from analysis.services.view_services.raster_tiles import cbers_scenes, cbers_tile, mapbiomas_tile
from analysis.services.view_services.cbers2b_service import (
    HRC_SCENE_RE,
    hrc_client_info,
    hrc_prepare,
    hrc_progress,
    hrc_scenes,
    hrc_tile,
)
from analysis.services.view_services.result_map_formatter import format_data_map
from analysis.services.view_services.bases_3d import (
    MAX_TILE_ZOOM,
    MUNICIPIOS_JSON,
    bases_summary,
    cities_summary,
    cars_at_point,
    property_outline,
    render_tile,
)
from analysis.services.view_services.base_export_service import (
    BaseExportError,
    base_geodataframe,
    export_filename,
    find_base,
    property_geodataframe,
    to_kml,
    to_shapefile_zip,
)
from analysis.services.view_services.zip_upload_service import ZipUploadService
from analysis.services.view_services.kml_upload_service import KmlUploadError, KmlUploadService
from analysis.services.view_services.download_area_service import DownloadAreaError, read_download_area
from analysis.services.view_services.coordinates_input_service import (
    CoordinatesInputError,
    build_polygon,
    parse_vertices,
)
from analysis.services.view_services.analysis_progress import (
    AnalysisCancelled,
    AnalysisProgress,
    cancel_progress,
    read_progress,
)
from analysis.services.view_services import cross_batch_service
from analysis.services.view_services.kmz_points_service import (
    KmzPointsError,
    car_details,
    car_perimeters,
    locate_cars,
    locate_municipalities,
    locate_sigef,
    parse_location_points,
    sigef_perimeters,
    summarize_cars,
    summarize_parcels,
)
from analysis.validators import validate_car_number

# Local apps – car_system / kernel
from car_system.services import sicar_wfs, sicar_wms
from car_system.utils import get_sicar_record
from kernel.utils import extract_geometry, locate_city_state

# Local apps – doc_extractor
from doc_extractor.services.parsers.constants import TypeDocument
from doc_extractor.services.parsers.context.extract_data_context import DocumentDataContext
from doc_extractor.services.parsers.factory.documents_parser_factory import DocumentsParserFactory
from doc_extractor.services.parsers.implement.extract_text.extract_pdf_plumber import (
    ExtractDocumentPdfPlumber,
)

def _save_search_history(request, data, search_type):
    """Persiste um registro em `SearchHistory` para cada busca executada,
    para que o painel administrativo possa listar o que os usuários
    pesquisaram. Não deve nunca quebrar o fluxo de busca do usuário."""
    try:
        # `historico_id` vai junto para a sessão: o relatório é aberto por este
        # id, e não pela "última análise", para não trocar de análise se houver
        # duas abas abertas.
        SearchHistory.record(request.user, data, search_type)
    except Exception:
        pass


def _historico_data(request, pk):
    """Resultado salvo de uma busca, já filtrado pelas permissões atuais.
    Usuário comum só abre as próprias buscas; staff abre a de qualquer um,
    porque o painel (`control_panel:busca_detalhe`) leva ao relatório e aos
    downloads por este mesmo id."""
    qs = SearchHistory.objects.all()
    if not (request.user.is_active and request.user.is_staff):
        qs = qs.filter(user=request.user)
    historico = get_object_or_404(qs, pk=pk)
    stored = dict(historico.result_data or {})
    if historico.search_type == SearchHistory.SearchType.SIGEF:
        stored['source_model'] = 'Sigef'
    return historico, filter_result(stored, request.user)


class HomePageView(View):
    template_name = 'analysis/home.html'

    def get(self, request):
        return render(request, self.template_name)

class ResultsPageView(View):
    template_name = 'analysis/results.html'

    def get(self, request):
        data = filter_result(request.session.get('last_analysis') or {}, request.user)
        data['imagery'] = imagery_config()
        data = format_data_map(data)
        return render(request, self.template_name, data)

    def post(self, request):
        coordenadas_input = extract_geometry()
        car_input = request.POST.get('car_input', '').strip()
        if not coordenadas_input or not str(coordenadas_input).strip():
            return self._render_error(request, 'Por favor, insira coordenadas válidas.', car_input)
        return self._process_coordinates(request, coordenadas_input, car_input)

    # =====================================================================
    # Métodos auxiliares (Clean Code)
    # =====================================================================

    def _process_coordinates(self, request, coordenadas_input, car_input):
        """Executa a pesquisa nas bases, persiste na sessão e redireciona para GET."""
        try:
            resultado = SearchAll(user=request.user).execute(coordenadas_input)

            municipio, uf = None, None
            try:
                require_layer('MunicipalBoundaries', request.user)
                municipio, uf = locate_city_state(coordenadas_input)
            except Exception:
                pass

            data = {
                'resultado': resultado,
                'coordenadas_recebidas': str(coordenadas_input),
                'car_input': car_input,
                'municipio': municipio,
                'uf': uf,
                'sucesso': True
            }
            _save_search_history(request, data, SearchHistory.SearchType.COORDENADAS)
            request.session['last_analysis'] = data
            return redirect('results')

        except Exception as e:
            data = {
                'erro': f'Erro ao processar coordenadas: {str(e)}',
                'coordenadas_recebidas': str(coordenadas_input),
                'car_input': car_input,
                'sucesso': False
            }
            _save_search_history(request, data, SearchHistory.SearchType.COORDENADAS)
            request.session['last_analysis'] = data
            return redirect('results')

    def _render_error(self, request, message, car_input=None):
        return render(request, self.template_name, {
            'erro': message,
            'car_input': car_input,
            'sucesso': False,
            'imagery': imagery_config()
        })

class HistoricoView(View):
    """Lista as buscas que o próprio usuário logado já realizou."""
    template_name = 'analysis/historico.html'

    def get(self, request):
        denied = denied_layers(request.user)
        historico_qs = SearchHistory.objects.filter(user=request.user)
        if 'Sigef' in denied:
            historico_qs = historico_qs.exclude(search_type=SearchHistory.SearchType.SIGEF)
        if 'SicarRecord' in denied:
            historico_qs = historico_qs.exclude(search_type__in=[SearchHistory.SearchType.CAR, SearchHistory.SearchType.DEMONSTRATIVO, SearchHistory.SearchType.RECIBO])
        total_buscas = historico_qs.count()

        filtro_tipo = request.GET.get('tipo', '').strip()
        if filtro_tipo:
            historico_qs = historico_qs.filter(search_type=filtro_tipo)

        busca_texto = request.GET.get('q', '').strip()
        if busca_texto:
            historico_qs = historico_qs.filter(
                Q(car_input__icontains=busca_texto) | Q(municipio__icontains=busca_texto)
            )

        paginator = Paginator(historico_qs, 10)
        page_obj = paginator.get_page(request.GET.get('page'))
        for history in page_obj:
            if 'MunicipalBoundaries' in denied:
                history.municipio = ''
            if denied:
                data = dict(history.result_data or {})
                data['source_model'] = 'Sigef' if history.search_type == SearchHistory.SearchType.SIGEF else ''
                # A lista não inclui os resultados de bases revogadas.
                data['car_input'] = ''
                history.conflitos_count = (filter_result(data, denied=denied).get('resultado') or {}).get('total_areas_com_sobreposicao', 0)

        context = {
            'page_obj': page_obj,
            'total_buscas': total_buscas,
            'search_types': SearchHistory.SearchType.choices,
            'filtro_tipo': filtro_tipo,
            'busca_texto': busca_texto,
        }
        return render(request, self.template_name, context)


class HistoricoDetalheView(View):
    """Reabre o resultado de uma busca do próprio usuário logado."""

    def get(self, request, pk):
        historico, data = _historico_data(request, pk)
        data['imagery'] = imagery_config()
        data = format_data_map(data)
        data['is_historico'] = True
        data['historico'] = historico
        data['historico_back_url'] = reverse('historico')
        data['historico_back_label'] = 'Voltar para Meu Histórico'
        data['historico_eyebrow'] = 'Histórico de busca'

        return render(request, 'analysis/results.html', data)


class ReportPrintView(View):
    template_name = 'analysis/report_print.html'

    def get(self, request):
        pk = request.GET.get('historico', '')
        if pk:
            if not pk.isdigit():
                raise Http404
            _, data = _historico_data(request, int(pk))
        else:
            # Links antigos (sem id) continuam abrindo a última análise da sessão.
            data = filter_result(request.session.get('last_analysis') or {}, request.user)
        data = build_report_context(data)
        if data.get('mapa_propriedade'):
            data['linha_tempo'] = {
                'url': reverse('report_timeline') + (f'?historico={pk}&' if pk else '?'),
                'anos_sugeridos': timeline_service.anos_sugeridos(),
                'ano_minimo': timeline_service.ANO_MINIMO,
                'ano_maximo': timeline_service.ano_corrente(),
                'max_anos': timeline_service.MAX_ANOS,
            }
        return render(request, self.template_name, data)


def _compositor_meta(data):
    """Textos iniciais da folha do "Compor mapa" (a pessoa edita na tela)."""
    resultado = data.get('resultado') or {}
    car = (data.get('car_input') or '').strip()
    if car:
        imovel = f"Parcela SIGEF {car}" if data.get('source_model') == 'Sigef' else f"CAR {car}"
    else:
        imovel = ''
    municipio = data.get('municipio') or ''
    uf = data.get('uf') or ''
    local = f"{municipio}/{uf}" if municipio and uf else (municipio or uf)
    area = ''
    try:
        hectares = float(resultado.get('tamanho_area'))
        # Vírgula decimal e ponto de milhar, como no resto da plataforma.
        area = f"{hectares:,.4f}".replace(',', '_').replace('.', ',').replace('_', '.') + ' ha'
    except (TypeError, ValueError):
        pass
    titulo = 'Mapa de sobreposições' if resultado.get('alvo_geojson') else 'Mapa de localização'
    return {
        'titulo': titulo,
        'subtitulo': ' · '.join(x for x in (imovel, local) if x),
        'imovel': imovel,
        'municipio': local,
        'area': area,
        'ufs_url': static('analysis/data/brasil_ufs.geojson'),
        'imagery': {'google_tile_url': imagery_config().get('google_tile_url', '')},
    }


class MapComposerView(View):
    """Compor mapa: a folha de mapa (escala, grade, legenda, estilos) que a
    pessoa monta e baixa em PDF/PNG/JPG. O desenho e a exportação são feitos
    no navegador (map_composer.js), a partir dos mesmos polígonos do mapa do
    resultado (?historico=, ou a última análise da sessão)."""
    template_name = 'analysis/compor_mapa.html'

    def get(self, request):
        pk = request.GET.get('historico', '')
        if pk:
            if not pk.isdigit():
                raise Http404
            _, data = _historico_data(request, int(pk))
            voltar = reverse('historico_detalhe', args=[int(pk)])
        else:
            data = filter_result(request.session.get('last_analysis') or {}, request.user)
            voltar = reverse('results')
        data = format_data_map(data)
        return render(request, self.template_name, {
            'map_items': data.get('map_items') or [],
            'compositor': _compositor_meta(data),
            'voltar_url': voltar,
        })


class ReportTimelineView(View):
    """Foto de satélite de um ano (?ano=) da propriedade do relatório
    (?historico=, ou a última análise da sessão), para a linha do tempo."""

    def get(self, request):
        ano = request.GET.get('ano', '')
        if not ano.isdigit() or not timeline_service.ano_valido(int(ano)):
            return JsonResponse({'erro': 'Ano inválido.'}, status=400)
        pk = request.GET.get('historico', '')
        if pk:
            if not pk.isdigit():
                raise Http404
            _, data = _historico_data(request, int(pk))
        else:
            data = filter_result(request.session.get('last_analysis') or {}, request.user)
        resultado = data.get('resultado') or {}
        propriedade = report_geojson(resultado.get('alvo_geojson'))
        if not propriedade:
            return JsonResponse({'erro': 'A análise não tem o desenho da propriedade.'}, status=404)
        try:
            tamanho = float(resultado.get('tamanho_area') or 0)
        except (TypeError, ValueError):
            tamanho = 0
        try:
            return JsonResponse(timeline_service.foto_do_ano(propriedade, tamanho, int(ano)))
        except ImageryError as e:
            return JsonResponse({'ano': int(ano), 'erro': f'{e} Tente de novo em alguns minutos.'}, status=502)


class DownloadPropertyShapefileView(View):
    def get(self, request):
        data = filter_result(request.session.get('last_analysis') or {}, request.user)
        resultado = data.get('resultado') or {}
        car_value = data.get('car_input') or ''

        demonstrativo = data.get('demonstrativo') or {}
        status_car = demonstrativo.get('registration_status') or ''

        if not status_car and car_value and resultado.get('alvo_wkt'):
            require_layer('SicarRecord', request.user)
            qs = get_sicar_record(car_number__iexact=car_value)
            if qs.exists():
                status_car = getattr(qs.first(), 'status', '') or ''

        try:
            gdf = property_geodataframe(resultado.get('alvo_wkt'), car_value, status_car)
        except BaseExportError as e:
            return HttpResponse(str(e), status=400)

        with tempfile.TemporaryDirectory() as tmpdir:
            shp_path = os.path.join(tmpdir, 'propriedade.shp')
            gdf.to_file(shp_path, driver='ESRI Shapefile', index=False)

            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
                for root, dirs, files in os.walk(tmpdir):
                    for filename in files:
                        filepath = os.path.join(root, filename)
                        arcname = os.path.basename(filepath)
                        zf.write(filepath, arcname)

        buffer.seek(0)

        filename = 'propriedade.shp.zip'
        if car_value:
            filename = f'propriedade_{car_value}.zip'

        response = HttpResponse(buffer.getvalue(), content_type='application/zip')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response


class DownloadPropertyKmlView(View):
    def get(self, request):
        data = filter_result(request.session.get('last_analysis') or {}, request.user)
        resultado = data.get('resultado') or {}
        car_value = data.get('car_input') or ''

        demonstrativo = data.get('demonstrativo') or {}
        status_car = demonstrativo.get('registration_status') or ''

        if not status_car and car_value and resultado.get('alvo_wkt'):
            require_layer('SicarRecord', request.user)
            qs = get_sicar_record(car_number__iexact=car_value)
            if qs.exists():
                status_car = getattr(qs.first(), 'status', '') or ''

        try:
            gdf = property_geodataframe(resultado.get('alvo_wkt'), car_value, status_car)
        except BaseExportError as e:
            return HttpResponse(str(e), status=400)

        with tempfile.TemporaryDirectory() as tmpdir:
            kml_path = os.path.join(tmpdir, 'propriedade.kml')
            gdf.to_file(kml_path, driver='KML')

            with open(kml_path, 'rb') as f:
                content = f.read()

        filename = 'propriedade.kml'
        if car_value:
            filename = f'propriedade_{car_value}.kml'

        response = HttpResponse(content, content_type='application/vnd.google-earth.kml+xml')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response

class DownloadBaseView(View):
    """Uma base do resultado (só os recortes dentro da propriedade) em SHP ou KML.
    `?historico=` aponta a análise; sem ele, vale a última da sessão."""

    def get(self, request):
        pk = request.GET.get('historico', '')
        if pk:
            if not pk.isdigit():
                raise Http404
            _, data = _historico_data(request, int(pk))
        else:
            data = filter_result(request.session.get('last_analysis') or {}, request.user)

        nome_base = request.GET.get('base', '')
        fmt = request.GET.get('fmt', 'shp')
        base = find_base(data.get('resultado'), nome_base)
        if base is None or fmt not in ('shp', 'kml'):
            raise Http404
        try:
            gdf = base_geodataframe(base)
        except BaseExportError as e:
            return HttpResponse(str(e), status=400)

        name = export_filename(nome_base, data.get('car_input') or '')
        if fmt == 'kml':
            response = HttpResponse(to_kml(gdf, name), content_type='application/vnd.google-earth.kml+xml')
            response['Content-Disposition'] = f'attachment; filename="{name}.kml"'
        else:
            response = HttpResponse(to_shapefile_zip(gdf, name), content_type='application/zip')
            response['Content-Disposition'] = f'attachment; filename="{name}.zip"'
        return response


class EntornoView(View):
    """O que uma base tem num raio em volta da área analisada (aba "Entorno"
    da tela de resultados). Não é sobreposição: só mapa e lista.
    `?historico=` aponta a análise; sem ele, vale a última da sessão."""

    def get(self, request):
        pk = request.GET.get('historico', '')
        if pk:
            if not pk.isdigit():
                raise Http404
            _, data = _historico_data(request, int(pk))
        else:
            data = filter_result(request.session.get('last_analysis') or {}, request.user)

        denied = denied_layers(request.user)
        modelo = request.GET.get('base') or entorno_service.BASE_PADRAO
        if modelo in denied:
            return JsonResponse({'erro': 'Você não tem acesso a esta base de dados.'}, status=403)
        try:
            raio = entorno_service.parse_raio(request.GET.get('raio', entorno_service.RAIO_PADRAO_KM))
            # O CAR analisado não é vizinho dele mesmo.
            car = (data.get('car_input') or '') if data.get('source_model') != 'Sigef' else ''
            payload = entorno_service.entorno((data.get('resultado') or {}).get('alvo_wkt'), modelo, raio, car)
        except entorno_service.EntornoError as e:
            return JsonResponse({'erro': str(e)}, status=400)
        if request.GET.get('opcoes'):
            payload = dict(payload, bases=entorno_service.bases_entorno(denied),
                           raios=list(entorno_service.RAIOS_KM))
        return JsonResponse(payload)


def _bases_3d_config(request):
    """Configuração do mapa 3D (camadas, tiles e cidades do tour)."""
    # MapLibre exige URL absoluta; os placeholders {z}/{x}/{y} e {base}
    # não passam pelo `reverse`, então trocamos um tile fictício por eles.
    sample = request.build_absolute_uri(reverse('base_tiles', args=('BASE', 0, 0, 0)))
    return {
        'tilesUrl': sample.replace('/BASE/0/0/0.pbf', '/{base}/{z}/{x}/{y}.pbf'),
        'maxTileZoom': MAX_TILE_ZOOM,
        'bases': [b for b in bases_summary() if b['modelo'] not in denied_layers(request.user)],
        'cities': cities_summary() if 'SicarRecord' not in denied_layers(request.user) else [],
        'propertyUrl': reverse('base_property_outline'),
        # CAR de fora da base local (MA, PI, BA...) em imagem do WMS do SICAR.
        'carWmsUrl': (reverse('car_wms_tile', args=(0, 0, 0)).replace('/0/0/0.png', '/{z}/{x}/{y}.png')
                      if sicar_wms.wms_ufs() else ''),
        'carWmsUfs': sicar_wms.wms_ufs(),
        'carWmsBoxes': [b for b in map(sicar_wfs.uf_extent, sicar_wms.wms_ufs()) if b],
        # Divisas dos estados (malha do IBGE), desenhadas no mapa.
        'ufsUrl': static('analysis/data/brasil_ufs.geojson'),
        'ufsDetailUrl': static('analysis/data/brasil_ufs_detalhe.geojson'),
        # Municípios do Brasil (IBGE) para o "Ir para"; o limite vem da API de Malhas.
        'municipiosUrl': static('analysis/data/brasil_municipios.json'),
        # Região de atuação opcional (SICAR_FOCUS_UFS): estados em destaque e
        # enquadramento inicial; sem ela, Brasil todo.
        'focusUfs': sicar_wfs.focus_ufs(),
        'focusBounds': sicar_wfs.focus_bounds(),
        # `{job}` é trocado pelo id da análise gerado no navegador.
        'progressUrl': reverse('analysis_progress', args=('JOB',)).replace('JOB', '{job}'),
        'cancelUrl': reverse('analysis_cancel', args=('JOB',)).replace('JOB', '{job}'),
    }


def _recent_searches(user, limit=5):
    """Últimos CARs analisados pelo usuário (sem repetir), para o atalho
    "Buscas recentes" no painel da página inicial."""
    denied = denied_layers(user)
    if 'SicarRecord' in denied:
        return []
    qs = (
        SearchHistory.objects
        .filter(user=user, sucesso=True, search_type__in=[
            SearchHistory.SearchType.CAR,
            SearchHistory.SearchType.DEMONSTRATIVO,
            SearchHistory.SearchType.RECIBO,
        ])
        .exclude(car_input='')
        # `result_data` chega a vários MB: só as colunas da lista.
        .only('pk', 'car_input', 'municipio', 'area_ha', 'created_at')[:40]
    )
    recent, seen = [], set()
    for history in qs:
        car = history.car_input.strip().upper()
        if car in seen:
            continue
        seen.add(car)
        if 'MunicipalBoundaries' in denied:
            history.municipio = ''
        recent.append(history)
        if len(recent) == limit:
            break
    return recent


class AnalysisProgressView(View):
    """Andamento da análise em curso (ver `analysis_progress`)."""

    def get(self, request, job_id):
        return JsonResponse(read_progress(request.user, job_id) or {})


class AnalysisCancelView(View):
    """Botão "Cancelar análise" da tela do mapa 3D."""

    def post(self, request, job_id):
        cancel_progress(request.user, job_id)
        return HttpResponse(status=204)


# Interfaces da página inicial: a navegação livre (padrão; mapa com as
# imagens de satélite e os desenhos, a análise é opcional), o mapa 3D com o
# tour do SICAR ou a interface simples, um mapa 2D do CAR. A escolha fica num
# cookie e vale até ser trocada. (O cookie antigo, `interface`, é ignorado:
# quem tinha escolhido o 3D ou o simples também passa a entrar pela livre.)
INTERFACE_COOKIE = 'interface_v2'
INTERFACE_DEFAULT = 'livre'
INTERFACE_TEMPLATES = {
    'livre': 'analysis/explorar.html',
    '3d': 'analysis/bases_3d.html',
    'simples': 'analysis/interface_simples.html',
}


def _interface_of(request):
    choice = request.COOKIES.get(INTERFACE_COOKIE)
    return choice if choice in INTERFACE_TEMPLATES else INTERFACE_DEFAULT


class UploadZipCarView(View):
    """Página inicial depois do login: o mapa na interface escolhida pelo
    usuário (`?interface=livre|3d|simples`), com o formulário de análise."""
    template_index = 'analysis/results.html'
    # Trocado em `post` pelo andamento da análise pedida; este é no-op.
    progress = AnalysisProgress()

    def get(self, request):
        choice = request.GET.get('interface')
        if choice in INTERFACE_TEMPLATES:
            response = redirect('upload_zip_car')
            response.set_cookie(INTERFACE_COOKIE, choice, max_age=60 * 60 * 24 * 365, samesite='Lax')
            return response
        return self._render_form(request, {})

    def _render_form(self, request, context):
        config = _bases_3d_config(request)
        # Voltou com erro: o mapa fica no imóvel buscado em vez de recomeçar o tour.
        config['searchError'] = bool(context.get('erro'))
        context['bases_3d_config'] = config
        context['recent_searches'] = _recent_searches(request.user)
        interface = _interface_of(request)
        if interface == 'livre':
            # As mesmas fontes de imagem do mapa de resultados (maps.js).
            context['imagery'] = imagery_config()
            # Os desenhos ficam no navegador, separados por usuário.
            config['userKey'] = str(request.user.pk)
        return render(request, INTERFACE_TEMPLATES[interface], context)

    def post(self, request):
        # Andamento para a tela (ver `analysis_progress`): a página consulta
        # `AnalysisProgressView` enquanto espera esta resposta.
        self.progress = AnalysisProgress.from_request(request)
        try:
            response = self._post(request)
        except AnalysisCancelled:
            # A página já desistiu da resposta; 204 não troca de página.
            return HttpResponse(status=204)
        if response.status_code == 302:
            self.progress.finish()
        return response

    def _post(self, request):
        zip_file = request.FILES.get('zip_file')
        car_input = request.POST.get('car_input', '').strip()
        mode = request.POST.get('mode', '').strip()

        context = {'car_input': car_input}

        if mode == 'demostrativo':
            return self._handle_document_upload(
                request,
                request.FILES.get('demo_file'),
                TypeDocument.STATEMENT,
                'demonstrativo',
                car_input,
                'Por favor, envie um arquivo PDF do demonstrativo.',
                'Erro ao processar o demonstrativo',
                context
            )

        elif mode == 'recibo':
            return self._handle_document_upload(
                request,
                request.FILES.get('recibo_file'),
                TypeDocument.RECEIPT,
                'recibo',
                car_input,
                'Por favor, envie um arquivo PDF do recibo.',
                'Erro ao processar o recibo',
                context
            )

        if mode == 'kml':
            return self._handle_kml_upload(request, request.FILES.get('kml_file'), car_input, context)

        if mode == 'coord':
            return self._handle_coordinates_input(request, request.POST.get('coord_input', ''), car_input, context,
                                                  request.POST.get('coord_format', ''), request.POST.get('coord_zone', ''))

        # --------------------------------------
        # 1) Busca pelo número do CAR (sem ZIP): o número é obrigatório e
        #    precisa seguir o formato oficial do CAR (ver `analysis/validators.py`).
        # --------------------------------------
        if mode == 'car' or (not zip_file and car_input):
            try:
                car_input = validate_car_number(car_input)
            except ValidationError as e:
                context['erro'] = e.message
                context['car_input'] = car_input
                return self._render_form(request, context)

            context['car_input'] = car_input
            return self._handle_only_car(request, car_input, context)

        # --------------------------------------
        # 2) Nenhum arquivo enviado
        # --------------------------------------
        if not zip_file:
            context['erro'] = 'Por favor, envie um arquivo ZIP ou informe o número do CAR.'
            return self._render_form(request, context)

        # --------------------------------------
        # 3) Caso ZIP enviado
        # --------------------------------------
        try:
            self.progress.stage('Lendo o shapefile')
            zip_dataframe = ZipUploadService().extract_geodataframe(zip_file)

            if zip_dataframe is None or zip_dataframe.empty:
                context['erro'] = 'O arquivo ZIP não contém dados geográficos válidos.'
                return self._render_form(request, context)

            coordenadas_input = extract_geometry(zip_dataframe)

            if not coordenadas_input or not str(coordenadas_input).strip():
                context['erro'] = 'Não foi possível extrair coordenadas do shapefile enviado.'
                return self._render_form(request, context)

            return self._process_coordinates(request, coordenadas_input, car_input)

        except zipfile.BadZipFile:
            context['erro'] = 'Arquivo ZIP inválido ou corrompido.'
            return self._render_form(request, context)

        except AnalysisCancelled:
            raise

        except Exception as e:
            context['erro'] = f'Erro ao processar o arquivo: {str(e)}'
            return self._render_form(request, context)

    # =====================================================================
    # Métodos auxiliares
    # =====================================================================

    def _get_car_data(self, car_number, user=None):
        """Busca dados do CAR e localidade."""
        resultado = {}
        municipio, state = None, None
        
        if car_number:
            try:
                self.progress.stage('Localizando o imóvel', car=car_number)
                resultado = SearchForCar().execute(car_number, user=user, progress=self.progress) or {}
                qs = get_sicar_record(car_number__iexact=car_number)
                if qs.exists():
                    geometry = qs.first().geometry
                    require_layer('MunicipalBoundaries', user)
                    self.progress.stage('Identificando o município')
                    municipio, state = locate_city_state(geometry)
            except AnalysisCancelled:
                raise
            except Exception:
                pass
        return resultado, municipio, state

    _DOC_SEARCH_TYPE = {
        'demonstrativo': SearchHistory.SearchType.DEMONSTRATIVO,
        'recibo': SearchHistory.SearchType.RECIBO,
    }

    def _handle_document_upload(self, request, file_obj, doc_type, result_key, car_input, missing_msg, error_prefix, context):
        """Processa upload de documentos (Recibo ou Demonstrativo)."""
        if not file_obj:
            context['erro'] = missing_msg
            return self._render_form(request, context)

        try:
            self.progress.stage('Lendo o documento')
            parser = DocumentsParserFactory.create_parser(doc_type)
            extractor = ExtractDocumentPdfPlumber()
            ctx = DocumentDataContext(extractor, parser)
            info = ctx.extract_data(file_obj)
            
            car_extraido = (info.car or car_input or '').strip()

            resultado, municipio, state = self._get_car_data(car_extraido, request.user)

            #esultado, municipio, state = {}, "Palmas", "TO"
            data = {
                'resultado': resultado,
                result_key: asdict(info),
                'car_input': car_extraido,
                'municipio': municipio,
                'uf': state,
                'sucesso': True
            }

            _save_search_history(
                request, data, self._DOC_SEARCH_TYPE.get(result_key, SearchHistory.SearchType.DEMONSTRATIVO)
            )
            request.session['last_analysis'] = data
            return redirect('results')

        except AnalysisCancelled:
            raise
        except Exception as e:
            context['erro'] = f'{error_prefix}: {str(e)}'
            return self._render_form(request, context)

    def _handle_only_car(self, request, car_input, context, search_type=SearchHistory.SearchType.CAR, aviso=None):
        """Processa requisição apenas com o CAR (sem ZIP); `aviso` aparece no topo do resultado."""
        try:
            resultado, municipality, state = self._get_car_data(car_input, request.user)

            data = {
                'resultado': resultado,
                'car_input': car_input,
                'municipio': municipality,
                'uf': state,
                'sucesso': True
            }
            if aviso:
                data['aviso'] = aviso
            _save_search_history(request, data, search_type)
            request.session['last_analysis'] = data
            return redirect('results')

        except AnalysisCancelled:
            raise
        except Exception as e:
            context['erro'] = f'Erro ao analisar pelo CAR: {str(e)}'
            return self._render_form(request, context)

    def _handle_kml_upload(self, request, kml_file, car_input, context):
        """Área do imóvel desenhada num KML/KMZ: segue o mesmo cruzamento do shapefile."""
        if not kml_file:
            context['erro'] = 'Por favor, envie um arquivo KML ou KMZ.'
            return self._render_form(request, context)
        if not kml_file.name.lower().endswith(('.kml', '.kmz')):
            context['erro'] = 'Só são aceitos arquivos .kml ou .kmz.'
            return self._render_form(request, context)

        try:
            self.progress.stage('Lendo o KML')
            kml_dataframe = KmlUploadService().extract_geodataframe(kml_file)
        except KmlUploadError as e:
            context['erro'] = str(e)
            return self._render_form(request, context)

        coordenadas_input = extract_geometry(kml_dataframe)
        if not coordenadas_input:
            context['erro'] = 'O arquivo não tem nenhum polígono: desenhe a área do imóvel (não só pontos ou linhas).'
            return self._render_form(request, context)

        return self._process_coordinates(request, coordenadas_input, car_input, SearchHistory.SearchType.KML)

    def _handle_coordinates_input(self, request, text, car_input, context, coord_format='', coord_zone=''):
        """Coordenadas digitadas (uma por linha): um ponto leva ao imóvel do
        SICAR que o contém; três ou mais vértices viram o polígono da análise.
        Em UTM (`coord_format` 'utm') o fuso vem em `coord_zone`."""
        utm = coord_format == 'utm'
        context['coord_input'] = text
        context['coord_format'] = coord_format if coord_format in ('decimal', 'gms', 'utm') else 'decimal'
        context['coord_zone'] = coord_zone
        if not text.strip():
            context['erro'] = 'Por favor, informe as coordenadas.'
            return self._render_form(request, context)
        try:
            vertices = parse_vertices(text, utm_zone=coord_zone if utm else None)
            if len(vertices) == 1:
                return self._handle_point(request, vertices[0], context)
            coordenadas_input = build_polygon(vertices)
        except CoordinatesInputError as e:
            context['erro'] = str(e)
            return self._render_form(request, context)
        return self._process_coordinates(request, coordenadas_input, car_input, SearchHistory.SearchType.COORDENADAS)

    def _handle_point(self, request, point, context):
        """Analisa o imóvel do SICAR onde o ponto cai, como na busca pelo CAR."""
        require_layer('SicarRecord', request.user)
        lon, lat = point
        self.progress.stage('Localizando o imóvel do ponto')
        cars = cars_at_point(lon, lat)
        if not cars:
            return self._point_only_map(request, lon, lat)
        aviso = None
        if len(cars) > 1:
            aviso = (f'O ponto cai em {len(cars)} imóveis do SICAR (declarações sobrepostas); '
                     f'foi analisado o maior. Os outros: {", ".join(cars[1:])}.')
        context['car_input'] = cars[0]
        return self._handle_only_car(request, cars[0], context, SearchHistory.SearchType.COORDENADAS, aviso)

    def _point_only_map(self, request, lon, lat):
        """Ponto fora de qualquer imóvel do SICAR: não há o que cruzar, mas o
        resultado abre só com o mapa no ponto, para ver as imagens de satélite."""
        municipio, uf = None, None
        try:
            require_layer('MunicipalBoundaries', request.user)
            self.progress.stage('Identificando o município')
            point = SimpleNamespace(index=0, lon=lon, lat=lat, municipality=None)
            locate_municipalities([point])
            municipio = point.municipality
            uf = 'TO' if municipio else None
        except AnalysisCancelled:
            raise
        except Exception:
            pass

        coords = f'({lat:.6f}, {lon:.6f})'
        if municipio:
            aviso = (f'O ponto {coords} fica em {municipio}/TO, mas não cai em nenhum imóvel do SICAR. '
                     'Para analisar a área, informe os vértices. O mapa abaixo mostra o local com as imagens de satélite.')
        else:
            aviso = (f'O ponto {coords} não cai em nenhum imóvel do SICAR (fora do Tocantins só o CAR é consultado). '
                     'O mapa abaixo mostra o local com as imagens de satélite.')

        request.session['last_analysis'] = {
            'ponto_mapa': {'lon': lon, 'lat': lat},
            'municipio': municipio,
            'uf': uf,
            'aviso': aviso,
            'sucesso': True,
        }
        return redirect('results')

    def _process_coordinates(self, request, coordenadas_input, car_input, search_type=SearchHistory.SearchType.SHAPEFILE):
        """Processa os dados extraídos do shapefile (ou do KML)."""
        try:
            resultado = SearchAll(user=request.user, progress=self.progress).execute(coordenadas_input)
            municipio, uf = None, None
            try:
                require_layer('MunicipalBoundaries', request.user)
                self.progress.stage('Identificando o município')
                municipio, uf = locate_city_state(coordenadas_input)
            except Exception:
                pass
            data = {
                'resultado': resultado,
                'coordenadas_recebidas': str(coordenadas_input),
                'car_input': car_input,
                'municipio': municipio,
                'uf': uf,
                'sucesso': True
            }
            _save_search_history(request, data, search_type)
            request.session['last_analysis'] = data
            return redirect('results')
        except AnalysisCancelled:
            raise
        except Exception as e:
            data = {
                'erro': f'Erro ao processar coordenadas: {str(e)}',
                'coordenadas_recebidas': str(coordenadas_input),
                'car_input': car_input,
                'sucesso': False
            }
            _save_search_history(request, data, search_type)
            request.session['last_analysis'] = data
            return redirect('results')

def _municipios_por_codigo() -> dict:
    """Nome dos municípios do Tocantins pelo código IBGE."""
    try:
        return {m['codigo']: m['nome'] for m in json.loads(MUNICIPIOS_JSON.read_text(encoding='utf-8'))}
    except (OSError, ValueError):
        return {}


def _data_br(value) -> str:
    return value.strftime('%d/%m/%Y') if value else ''


class LocalizacoesKmzView(View):
    """Recebe um ou mais KMZ/KML de localizações (um Placemark por ponto) e
    mostra em qual imóvel do SICAR cai o ponto central de cada uma. O
    cruzamento do CAR inteiro com as demais bases é feito sob demanda, pelo
    fluxo de busca por CAR que já existe (`UploadZipCarView`, modo `car`)."""
    template_name = 'analysis/localizacoes.html'

    def get(self, request):
        return render(request, self.template_name, {})

    def post(self, request):
        files = request.FILES.getlist('kmz_files')
        if not files:
            return render(request, self.template_name, {'erro': 'Envie ao menos um arquivo KMZ ou KML.'})
        invalid = [f.name for f in files if not f.name.lower().endswith(('.kmz', '.kml'))]
        if invalid:
            return render(request, self.template_name, {
                'erro': f'Só são aceitos arquivos .kmz ou .kml: {", ".join(invalid)}.'
            })

        points, skipped = [], []
        try:
            for f in files:
                file_points, file_skipped = parse_location_points(f, first_index=len(points) + 1, source=f.name)
                points += file_points
                skipped += [f'{name} ({f.name})' for name in file_skipped]
            denied = denied_layers(request.user)
            if 'SicarRecord' not in denied:
                locate_cars(points)
            if 'Sigef' not in denied:
                locate_sigef(points)
        except KmzPointsError as e:
            return render(request, self.template_name, {'erro': str(e)})
        except Exception as e:
            return render(request, self.template_name, {'erro': f'Erro ao processar os arquivos: {e}'})

        try:
            require_layer('MunicipalBoundaries', request.user)
            locate_municipalities(points)
            municipios_ok = True
        except Exception:
            # Sem os limites municipais a tela só não separa quem está fora do TO.
            municipios_ok = False

        cars = summarize_cars(points)
        car_numbers = [c['car_number'] for c in cars]
        try:
            perimeters = car_perimeters(car_numbers)
        except Exception:
            # Sem o perímetro a tela continua útil (pontos e tabelas).
            perimeters = {}
        try:
            details = car_details(car_numbers)
            if 'DeclaredHydrography' in denied_layers(request.user):
                for detail in details.values():
                    detail['hydrography'] = []
        except Exception:
            details = {}
        municipios = _municipios_por_codigo() if 'MunicipalBoundaries' not in denied_layers(request.user) else {}

        parcels = summarize_parcels(points)
        try:
            parcel_perimeters = sigef_perimeters([p['code'] for p in parcels])
        except Exception:
            parcel_perimeters = {}
        parcel_position = {p['code']: i for i, p in enumerate(parcels)}
        with_parcel = sum(1 for p in points if p.parcels)

        sources = [f.name for f in files]
        car_position = {c['car_number']: i for i, c in enumerate(cars)}
        with_car = sum(1 for p in points if p.cars)
        outside_to = sum(1 for p in points if p.municipality is None) if municipios_ok else None
        context = {
            'arquivos': sources,
            'points': points,
            'cars': cars,
            'skipped': skipped,
            'total_points': len(points),
            'distinct_positions': len({(round(p.lon, 5), round(p.lat, 5)) for p in points}),
            'with_car': with_car,
            'without_car': len(points) - with_car,
            'outside_to': outside_to,
            'without_car_in_to': len(points) - with_car - (outside_to or 0),
            'from_plus_code': sum(1 for p in points if p.from_plus_code),
            'divergent': sum(1 for p in points if p.is_divergent),
            'lote_minutos': cross_batch_service.estimate_minutes(len(cars)),
            'parcels': parcels,
            'with_parcel': with_parcel,
            'without_parcel_in_to': len(points) - with_parcel - (outside_to or 0),
            'lote_minutos_sigef': cross_batch_service.estimate_minutes(len(parcels)),
            # Dados compactos para o mapa e para as tabelas, que são montadas no
            # navegador (com vários arquivos são milhares de localizações).
            'map_points': [
                {
                    'i': p.index,
                    'n': p.name,
                    'f': sources.index(p.source),
                    'lat': round(p.lat, 6),
                    'lon': round(p.lon, 6),
                    'plus': p.from_plus_code,
                    'div': round(p.divergence_m) if p.is_divergent else None,
                    'mun': p.municipality or '',
                    'fora': municipios_ok and p.municipality is None,
                    # Posições dos CARs em `map_cars` e das parcelas em `map_parcels`.
                    'cars': [car_position[c['car_number']] for c in p.cars],
                    'parc': [parcel_position[c['code']] for c in p.parcels],
                }
                for p in points
            ],
            'map_sources': sources,
            'map_parcels': [
                {
                    'code': c['code'],
                    'imovel': c['property_code'],
                    'nome': c['name'],
                    'status': c['status'],
                    'area_ha': round(c['area_ha'], 2) if c['area_ha'] is not None else None,
                    'mun': c['municipality'],
                    'pontos': [p.index for p in c['points']],
                    'geom': parcel_perimeters.get(c['code']),
                }
                for c in parcels
            ],
            'map_cars': [
                {
                    'car': c['car_number'],
                    'status': c['status'],
                    'area_ha': round(c['area_ha'], 2) if c['area_ha'] is not None else None,
                    'pontos': [p.index for p in c['points']],
                    'geom': perimeters.get(c['car_number']),
                    # O código IBGE do município está no número do CAR (UF-<7 dígitos>-<hash>).
                    'mun': municipios.get(c['car_number'][3:10], ''),
                    'upd': _data_br(details.get(c['car_number'], {}).get('last_update')),
                    'hidro': [
                        {
                            'tema': h['theme'],
                            'n': h['count'],
                            'ha': round(h['area_ha'], 2) if h['area_ha'] is not None else None,
                        }
                        for h in details.get(c['car_number'], {}).get('hydrography', [])
                    ],
                }
                for c in cars
            ],
        }
        return render(request, self.template_name, context)


class AnaliseParcelaSigefView(View):
    """Cruza uma parcela do SIGEF inteira com as bases e abre a mesma página
    de resultados da busca por CAR (botão "Cruzar com as bases" da ficha da
    parcela na tela de Localizações e do relatório do lote)."""

    def post(self, request):
        code = request.POST.get('parcela', '').strip()
        data = {'car_input': code, 'source_model': 'Sigef', 'sucesso': True}
        try:
            resultado = SearchForSigef().execute(code, user=request.user)
            if not resultado:
                raise ValueError('Parcela não encontrada no SIGEF.')
            data.update({'resultado': resultado, 'municipio': _municipio_da_parcela(code) if 'MunicipalBoundaries' not in denied_layers(request.user) else '', 'uf': 'TO'})
        except Exception as e:
            data.update({'sucesso': False, 'erro': f'Erro ao analisar a parcela do SIGEF: {e}'})
        _save_search_history(request, data, SearchHistory.SearchType.SIGEF)
        request.session['last_analysis'] = data
        return redirect('results')


def _municipio_da_parcela(code: str) -> str:
    """Município do Tocantins onde fica (o interior de) uma parcela do SIGEF."""
    from django.db import connection
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT m."NOME" FROM tb_area_sigef s
            JOIN tb_area_municipios m ON ST_Intersects(m.geometria_util, ST_PointOnSurface(s.geometria_util))
            WHERE s.codigo_imo = %s LIMIT 1
        """, [code])
        row = cursor.fetchone()
    return row[0] if row else ''


# =====================================================================
# Cruzamento em lote dos CARs encontrados em Localizações
# =====================================================================

def _get_batch_for(request, pk):
    """O lote, se for do usuário logado (equipe vê todos)."""
    qs = CrossBatch.objects.all() if request.user.is_staff else CrossBatch.objects.filter(user=request.user)
    batch = get_object_or_404(qs, pk=pk)
    require_layer('Sigef' if batch.kind == CrossBatch.Kind.SIGEF else 'SicarRecord', request.user)
    return batch


def _batch_item_row(item) -> dict:
    """Linha compacta de um CAR do lote para o relatório (JSON no navegador)."""
    return {
        'id': item.pk,
        'car': item.car_number,
        'mun': item.municipio,
        'st': item.car_status,
        'area': round(item.area_ha, 2) if item.area_ha is not None else None,
        'pontos': item.points,
        'extra': item.extra,
        'status': item.status,
        'err': item.error,
        'crit': item.critical_count,
        'warn': item.warning_count,
        'ov': item.overlap_count,
        'fim': item.finished_at.isoformat() if item.finished_at else None,
        's': item.summary,
    }


# Como chamar os itens de cada tipo de lote nas telas.
_BATCH_LABELS = {
    CrossBatch.Kind.CAR: {
        'kind': 'car', 'base': 'SICAR', 'noun': 'CAR', 'noun_pl': 'CARs', 'o': 'o', 'os': 'os',
        'item_title': 'Imóvel do CAR',
    },
    CrossBatch.Kind.SIGEF: {
        'kind': 'sigef', 'base': 'SIGEF', 'noun': 'parcela', 'noun_pl': 'parcelas', 'o': 'a', 'os': 'as',
        'item_title': 'Parcela do SIGEF',
    },
}


def _batch_labels(batch) -> dict:
    return _BATCH_LABELS.get(batch.kind, _BATCH_LABELS[CrossBatch.Kind.CAR])


def _batch_progress(batch) -> dict:
    return {
        'status': batch.status,
        'status_label': batch.get_status_display(),
        'processed': batch.processed,
        'total': batch.total,
        'percent': batch.percent,
        'error': batch.error,
    }


class LoteCruzamentoCreateView(View):
    """Cria o lote com os CARs enviados pela tela de Localizações e dispara o
    processamento em segundo plano."""

    def post(self, request):
        try:
            cars = json.loads(request.POST.get('cars') or '[]')
        except ValueError:
            cars = []
        if not isinstance(cars, list) or not cars:
            return redirect('localizacoes_kmz')
        kind = CrossBatch.Kind.SIGEF if request.POST.get('base') == 'sigef' else CrossBatch.Kind.CAR
        batch = cross_batch_service.create_batch(request.user, request.POST.get('titulo', '').strip(), cars, kind)
        if not batch.total:
            batch.delete()
            return redirect('localizacoes_kmz')
        cross_batch_service.start_batch(batch)
        return redirect('lote_cruzamento', pk=batch.pk)


def _nome_arquivo_curto(nome: str) -> str:
    """'Trajetos_Florestal_Agosto_2022.xlsx (1).kmz' -> 'Trajetos Florestal Agosto 2022'."""
    nome = re.sub(r'\.(kmz|kml)$', '', nome.strip(), flags=re.I)
    nome = re.sub(r'\s*\(\d+\)$', '', nome)            # cópia baixada de novo: "(1)"
    nome = re.sub(r'\.(xlsx?|csv)$', '', nome, flags=re.I)  # planilha de origem
    nome = re.sub(r'\s*\(\d+\)$', '', nome)
    return re.sub(r'[_]+', ' ', nome).strip() or nome


class LotesCruzamentoListView(View):
    template_name = 'analysis/lotes_cruzamento.html'

    def get(self, request):
        denied = denied_layers(request.user)
        batches = CrossBatch.objects.filter(user=request.user)
        if 'SicarRecord' in denied:
            batches = batches.exclude(kind=CrossBatch.Kind.CAR)
        if 'Sigef' in denied:
            batches = batches.exclude(kind=CrossBatch.Kind.SIGEF)
        page_obj = Paginator(batches, 15).get_page(request.GET.get('page'))
        for lote in page_obj:
            if cross_batch_service.resume_if_stale(lote):
                lote.refresh_from_db()
            lote.labels = _batch_labels(lote)
            # O título é a lista de arquivos enviados ("a.kmz, b.kmz"); vira etiquetas na tela.
            lote.arquivos = [
                {'nome': _nome_arquivo_curto(a), 'completo': a.strip()}
                for a in (lote.title or '').split(', ') if a.strip()
            ]
        algum_processando = any(
            lote.status in (CrossBatch.Status.PENDING, CrossBatch.Status.RUNNING) for lote in page_obj
        )
        return render(request, self.template_name, {'page_obj': page_obj, 'algum_processando': algum_processando})


class LoteCruzamentoDetailView(View):
    template_name = 'analysis/lote_cruzamento.html'

    def get(self, request, pk):
        batch = _get_batch_for(request, pk)
        cross_batch_service.resume_if_stale(batch)
        batch.refresh_from_db()
        denied = denied_layers(request.user)
        return render(request, self.template_name, {
            'batch': batch,
            'labels': _batch_labels(batch),
            'progress': _batch_progress(batch),
            'items': [_batch_item_row(filter_batch_item(item, denied=denied)) for item in batch.items.all()],
        })


class LoteCruzamentoStatusView(View):
    """Progresso do lote + CARs concluídos depois de `desde` (ISO), para a
    página do relatório ir se atualizando sem recarregar."""

    def get(self, request, pk):
        batch = _get_batch_for(request, pk)
        cross_batch_service.resume_if_stale(batch)
        batch.refresh_from_db()
        denied = denied_layers(request.user)
        items = batch.items.exclude(status=CrossBatchItem.Status.PENDING)
        desde = request.GET.get('desde')
        if desde:
            try:
                from django.utils.dateparse import parse_datetime
                desde_dt = parse_datetime(desde)
                if desde_dt:
                    items = items.filter(finished_at__gt=desde_dt)
            except ValueError:
                pass
        return JsonResponse({
            'progress': _batch_progress(batch),
            'items': [_batch_item_row(filter_batch_item(item, denied=denied)) for item in items],
        })


class LoteCruzamentoPrintView(View):
    """Relatório para imprimir/salvar em PDF: um CAR por página."""
    template_name = 'analysis/lote_cruzamento_print.html'

    def get(self, request, pk):
        batch = _get_batch_for(request, pk)
        denied = denied_layers(request.user)
        items = batch.items.filter(status=CrossBatchItem.Status.DONE)
        car = request.GET.get('car', '').strip()
        nivel = request.GET.get('nivel', '').strip()
        if car:
            items = items.filter(car_number__iexact=car)
        if not items.exists() and car:
            raise Http404('CAR não encontrado neste lote.')
        cars = [self._print_car(filter_batch_item(item, denied=denied)) for item in items.order_by('-critical_count', '-warning_count', 'car_number')]
        if nivel == 'critical':
            cars = [c for c in cars if c['item'].critical_count]
        elif nivel == 'alertas':
            cars = [c for c in cars if c['item'].critical_count or c['item'].warning_count]
        cars.sort(key=lambda c: (-c['item'].critical_count, -c['item'].warning_count, c['item'].car_number))
        return render(request, self.template_name, {
            'batch': batch,
            'labels': _batch_labels(batch),
            'cars': cars,
            'nivel': nivel,
            'um_car': bool(car),
            'totais': {
                'cars': len(cars),
                'criticos': sum(1 for c in cars if c['item'].critical_count),
                'atencao': sum(1 for c in cars if not c['item'].critical_count and c['item'].warning_count),
            },
        })

    _SEV_ORDER = {'critical': 0, 'warning': 1, 'info': 2}
    _SEV_LABEL = {'critical': 'Crítico', 'warning': 'Atenção', 'info': 'Informativa'}

    def _print_car(self, item) -> dict:
        summary = item.summary or {}
        area_car = summary.get('tamanho_area') or item.area_ha or 0
        bases = sorted(summary.get('bases') or [],
                       key=lambda b: (self._SEV_ORDER.get(b.get('severity'), 3), -(b.get('total_area') or 0)))
        com = []
        for b in bases:
            if not (b.get('count') or b.get('neutral_count')):
                continue
            sev = b['severity'] if b.get('count') else 'info'
            com.append({
                **b,
                'nome_curto': _base_name_short(b.get('nome', '')),
                'sev': sev,
                'sev_label': self._SEV_LABEL[sev] if b.get('count') else 'Sem restrição',
                'pct': round(b['total_area'] * 100 / area_car, 1) if b.get('count') and area_car else None,
            })
        return {
            'item': item,
            'area_car': area_car,
            'status_label': {
                'AT': 'Ativo', 'PE': 'Pendente', 'SU': 'Suspenso', 'CA': 'Cancelado',
                'CERTIFICADA': 'Certificada', 'REGISTRADA': 'Registrada',
            }.get((item.car_status or '').upper(), item.car_status or '—'),
            'bases': com,
            'sem': [_base_name_short(b.get('nome', '')) for b in bases if not (b.get('count') or b.get('neutral_count'))],
        }


def _base_name_short(nome: str) -> str:
    """'Base de Dados de Unidades de Conservação' -> 'Unidades de Conservação'."""
    return re.sub(r'^Base de( Dados)?( de)?\s*', '', nome or '', flags=re.I) or nome


def termos(request):
    return render(request, 'analysis/termos_de_uso.html')


def politica_privacidade(request):
    """Pública: o link vai na tela de consentimento do "Entrar com o Google"."""
    return render(request, 'analysis/politica_privacidade.html')


def landing(request):
    """Apresentação pública da plataforma: o que ela faz, sem precisar entrar."""
    return render(request, 'analysis/landing.html')


_workspace = login_required(UploadZipCarView.as_view())


def home(request):
    """`/`: quem não entrou vê a apresentação; quem entrou, a plataforma.

    Sem login, o formulário de análise (POST) e os links `?interface=` seguem
    para o login como antes e voltam para cá depois dele."""
    if (not request.user.is_authenticated
            and request.method in ('GET', 'HEAD')
            and 'interface' not in request.GET):
        return landing(request)
    return _workspace(request)


class BaseTileView(View):
    """Vector tile (MVT) de uma base, recortado pelo Tocantins."""

    def get(self, request, modelo, z, x, y):
        require_layer(modelo, request.user)
        tile = render_tile(modelo, z, x, y)
        if not tile:
            return HttpResponse(status=204)
        response = HttpResponse(tile, content_type='application/vnd.mapbox-vector-tile')
        response['Cache-Control'] = 'private, max-age=3600'
        return response


class PropertyOutlineView(View):
    """Perímetro do imóvel buscado pelo CAR (ou pelo ponto `lon`/`lat`), para
    a animação de busca no mapa 3D enquanto a análise roda no servidor."""

    def get(self, request):
        require_layer('SicarRecord', request.user)
        car = request.GET.get('car', '').strip()
        cars = []
        if not car and 'lon' in request.GET:
            try:
                cars = cars_at_point(float(request.GET['lon']), float(request.GET.get('lat', '')))
            except ValueError:
                return JsonResponse({}, status=400)
            car = cars[0] if cars else ''
        outline = property_outline(car) if car else None
        if not outline and car and not cars and sicar_wfs.sync_car_number(car):
            # CAR de fora da base local (MA, PI, BA...): veio agora do WFS do SICAR.
            outline = property_outline(car)
        if not outline:
            return JsonResponse({}, status=404)
        if cars:
            outline.update(car=car, cars=len(cars))
        return JsonResponse(outline)


class CarWmsTileView(View):
    """Imóveis do CAR de MA, PI, BA... (fora da base local) no mapa, pelo WMS
    do SICAR recolorido no servidor (ver `car_system/services/sicar_wms.py`)."""

    def get(self, request, z, x, y):
        require_layer('SicarRecord', request.user)
        try:
            tile = sicar_wms.car_wms_tile(z, x, y)
        except sicar_wms.CarWmsError:
            return HttpResponse(status=502)
        if not tile:
            return HttpResponse(status=204)
        response = HttpResponse(tile, content_type='image/png')
        response['Cache-Control'] = 'private, max-age=86400'
        return response


def _image_tile_response(fetch):
    """Resposta de um tile de imagem de satélite vindo por proxy: 204 sem
    imagem naquele ponto, 502 quando o provedor falha."""
    try:
        tile = fetch()
    except ImageryError:
        return HttpResponse(status=502)
    if tile is None:
        return HttpResponse(status=204)
    content, content_type = tile
    response = HttpResponse(content, content_type=content_type)
    response['Cache-Control'] = 'private, max-age=86400'
    return response


def _require_provider(provider):
    if provider not in OGC_PROVIDERS or not provider_source_url(provider):
        raise Http404


class ProviderLayersView(View):
    """Camadas/mosaicos de um provedor OGC (Planet, Copernicus) para o
    seletor do mapa."""

    def get(self, request, provider):
        _require_provider(provider)
        try:
            return JsonResponse({'layers': provider_layers(provider)})
        except ImageryError as e:
            return JsonResponse({'erro': str(e), 'layers': []}, status=502)


class ProviderTileView(View):
    def get(self, request, provider, layer, z, x, y):
        _require_provider(provider)
        return _image_tile_response(lambda: provider_tile(provider, layer, z, x, y))


class GoogleTileView(View):
    def get(self, request, z, x, y):
        return _image_tile_response(lambda: google_tile(z, x, y))


class MapbiomasTileView(View):
    """Uso do solo ou área queimada do MapBiomas, gerado a partir do GeoTIFF."""

    def get(self, request, product, year, z, x, y):
        return _image_tile_response(lambda: mapbiomas_tile(product, year, z, x, y))


def _enhance(request):
    """"Melhorar imagem" ligado no painel do mapa (?realce=1)."""
    return request.GET.get('realce') == '1'


def _scenes_response(request, scenes):
    """Lista de cenas que cobrem o ponto ?lat=&lon=, de `scenes(lon, lat)`
    (a lista, ou o dicionário da resposta já com ela em 'scenes')."""
    try:
        lat = float(request.GET.get('lat', ''))
        lon = float(request.GET.get('lon', ''))
    except ValueError:
        return JsonResponse({'erro': 'Informe lat e lon.', 'scenes': []}, status=400)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return JsonResponse({'erro': 'Coordenadas inválidas.', 'scenes': []}, status=400)
    try:
        found = scenes(lon, lat)
        return JsonResponse(found if isinstance(found, dict) else {'scenes': found})
    except ImageryError as e:
        return JsonResponse({'erro': str(e), 'scenes': []}, status=502)
    except Exception as e:  # noqa: BLE001 - o painel mostra o motivo em vez de uma página de erro
        logger.exception('Falha ao listar cenas em %s, %s', lat, lon)
        return JsonResponse({'erro': f'Erro no servidor ao listar as cenas ({type(e).__name__}).', 'scenes': []}, status=500)


class CbersScenesView(View):
    """Cenas CBERS-4A de 2 m que cobrem o ponto (?lat=&lon=)."""

    def get(self, request):
        return _scenes_response(request, cbers_scenes)


class CbersTileView(View):
    def get(self, request, scene, z, x, y):
        return _image_tile_response(lambda: cbers_tile(scene, z, x, y, _enhance(request)))


class Cbers2bScenesView(View):
    """Cenas CBERS-2B HRC (2,7 m, 2007–2010) que cobrem o ponto (?lat=&lon=)."""

    def get(self, request):
        return _scenes_response(request, hrc_scenes)


class Cbers2bPrepareView(View):
    """Baixa a cena e corrige a posição (~30 s na 1ª vez; depois, na hora).
    POST porque grava a cena no disco do servidor."""

    def post(self, request, scene):
        if not HRC_SCENE_RE.match(scene):
            raise Http404
        try:
            return JsonResponse(hrc_client_info(hrc_prepare(scene)))
        except ImageryError as e:
            return JsonResponse({'erro': str(e)}, status=502)
        except Exception as e:  # noqa: BLE001 - idem _scenes_response
            logger.exception('Falha ao preparar a cena %s', scene)
            return JsonResponse({'erro': f'Erro no servidor ao preparar a cena ({type(e).__name__}).'}, status=500)


class Cbers2bProgressView(View):
    """Etapa da preparação em andamento (o painel consulta enquanto espera)."""

    def get(self, request, scene):
        if not HRC_SCENE_RE.match(scene):
            raise Http404
        return JsonResponse({'etapa': hrc_progress(scene)})


class Cbers2bTileView(View):
    def get(self, request, scene, comp, z, x, y):
        return _image_tile_response(lambda: hrc_tile(scene, comp, z, x, y, _enhance(request)))


class ImageDownloadAreaView(View):
    """Converte o arquivo enviado na aba Imagem (shapefile ZIP, KML/KMZ ou
    GeoJSON) no polígono, em lon/lat, que recorta o download da imagem."""

    def post(self, request):
        uploaded = request.FILES.get('arquivo')
        if not uploaded:
            return JsonResponse({'erro': 'Nenhum arquivo enviado.'}, status=400)
        try:
            return JsonResponse(read_download_area(uploaded))
        except DownloadAreaError as e:
            return JsonResponse({'erro': str(e)}, status=400)
        except Exception as e:  # noqa: BLE001 - o painel mostra a mensagem em vez de travar
            logger.exception('Falha ao ler a área de download %s', uploaded.name)
            return JsonResponse({'erro': f'Não foi possível ler o arquivo ({type(e).__name__}).'}, status=400)


class LandsatLegacyScenesView(View):
    """Cenas Landsat que cobrem o ponto (?lat=&lon=). Com ?ano=AAAA, todas as
    passagens do ano (Landsat 4 a 9, a resposta diz o ano em 'year'; vazio = o
    mais recente com cena); sem `ano`, as melhores de cada ano de 1984–2012."""

    def get(self, request):
        if 'ano' in request.GET:
            year = request.GET.get('ano', '')
            if year and not landsat_valid_year(year):
                return JsonResponse({'erro': 'Ano inválido.', 'scenes': []}, status=400)
            return _scenes_response(request, lambda lon, lat: landsat_year_scenes(lon, lat, int(year) if year else None))
        return _scenes_response(request, landsat_legacy_scenes)


class LandsatLegacyTileView(View):
    def get(self, request, scene, comp, z, x, y):
        return _image_tile_response(lambda: landsat_legacy_tile(scene, comp, z, x, y, _enhance(request)))


class Sentinel2ScenesView(View):
    """Cenas Sentinel-2 de um mês (?mes=AAAA-MM) que cobrem o ponto
    (?lat=&lon=). Sem `mes`, o mês mais recente com cena; a resposta diz qual
    em 'month'."""

    def get(self, request):
        month = request.GET.get('mes', '')
        if month and not sentinel2_valid_month(month):
            return JsonResponse({'erro': 'Mês inválido.', 'scenes': []}, status=400)
        return _scenes_response(request, lambda lon, lat: sentinel2_scenes(lon, lat, month or None))


class Sentinel2TileView(View):
    def get(self, request, scene, comp, z, x, y):
        return _image_tile_response(lambda: sentinel2_tile(scene, comp, z, x, y))


class WaybackReleasesView(View):
    """Datas da imagem histórica da Esri (Wayback)."""

    def get(self, request):
        try:
            return JsonResponse({'releases': wayback_releases()})
        except ImageryError as e:
            return JsonResponse({'erro': str(e), 'releases': []}, status=502)
