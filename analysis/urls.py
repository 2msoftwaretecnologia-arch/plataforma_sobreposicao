from django.contrib.auth.decorators import login_required
from django.urls import path

from control_panel.usage import registrar_uso_view

from . import views

urlpatterns = [
    # Página inicial: sem login, a apresentação pública da plataforma; com
    # login, o mapa com o formulário de análise (ver `views.home`).
    path('', views.home, name='upload_zip_car'),
    path('conheca/', views.landing, name='landing'),
    # O que o navegador registra do uso (troca de satélite etc.), para o painel.
    path('uso/', login_required(registrar_uso_view), name='registrar_uso'),
    path('report/print/', login_required(views.ReportPrintView.as_view()), name='report_print'),
    path('mapa/compor/', login_required(views.MapComposerView.as_view()), name='compor_mapa'),
    path('report/linha-do-tempo/',login_required(views.ReportTimelineView.as_view()), name='report_timeline'),
    path('results/', login_required(views.ResultsPageView.as_view()), name='results'),
    path('localizacoes/', login_required(views.LocalizacoesKmzView.as_view()), name='localizacoes_kmz'),
    path('localizacoes/sigef/analisar/', login_required(views.AnaliseParcelaSigefView.as_view()), name='analisar_parcela_sigef'),
    path('localizacoes/lotes/', login_required(views.LotesCruzamentoListView.as_view()), name='lotes_cruzamento'),
    path('localizacoes/lotes/novo/', login_required(views.LoteCruzamentoCreateView.as_view()), name='lote_cruzamento_novo'),
    path('localizacoes/lotes/<int:pk>/', login_required(views.LoteCruzamentoDetailView.as_view()), name='lote_cruzamento'),
    path('localizacoes/lotes/<int:pk>/status/', login_required(views.LoteCruzamentoStatusView.as_view()), name='lote_cruzamento_status'),
    path('localizacoes/lotes/<int:pk>/imprimir/', login_required(views.LoteCruzamentoPrintView.as_view()), name='lote_cruzamento_imprimir'),
    path('historico/', login_required(views.HistoricoView.as_view()), name='historico'),
    path('historico/<int:pk>/', login_required(views.HistoricoDetalheView.as_view()), name='historico_detalhe'),
    path('download/property-kml/', login_required(views.DownloadPropertyKmlView.as_view()), name='download_property_kml'),
    path('download/property-shp/', login_required(views.DownloadPropertyShapefileView.as_view()), name='download_property_shp'),
    path('download/base/', login_required(views.DownloadBaseView.as_view()), name='download_base'),
    path('bases-3d/tiles/<str:modelo>/<int:z>/<int:x>/<int:y>.pbf', login_required(views.BaseTileView.as_view()), name='base_tiles'),
    path('bases-3d/car-wms/<int:z>/<int:x>/<int:y>.png', login_required(views.CarWmsTileView.as_view()), name='car_wms_tile'),
    path('bases-3d/imovel/', login_required(views.PropertyOutlineView.as_view()), name='base_property_outline'),
    # Entorno da área analisada (aba "Entorno" dos resultados): não é sobreposição.
    path('analise/entorno/', login_required(views.EntornoView.as_view()), name='analysis_entorno'),
    path('analise/<str:job_id>/progresso/', login_required(views.AnalysisProgressView.as_view()), name='analysis_progress'),
    path('analise/<str:job_id>/cancelar/', login_required(views.AnalysisCancelView.as_view()), name='analysis_cancel'),
    # Imagens de satélite do mapa de resultados (proxy para não expor as chaves).
    path('imagens/google/<int:z>/<int:x>/<int:y>', login_required(views.GoogleTileView.as_view()), name='imagery_google_tile'),
    path('imagens/wayback/datas/', login_required(views.WaybackReleasesView.as_view()), name='imagery_wayback_releases'),
    # Polígono (shapefile/KML/GeoJSON) que recorta o download da imagem.
    path('imagens/area-download/', login_required(views.ImageDownloadAreaView.as_view()), name='imagery_download_area'),
    # Gerados no servidor a partir de GeoTIFFs públicos (raster_tiles.py).
    path('imagens/mapbiomas/<str:product>/<int:year>/<int:z>/<int:x>/<int:y>.png', login_required(views.MapbiomasTileView.as_view()), name='imagery_mapbiomas_tile'),
    path('imagens/cbers/cenas/', login_required(views.CbersScenesView.as_view()), name='imagery_cbers_scenes'),
    path('imagens/cbers/<str:scene>/<int:z>/<int:x>/<int:y>.webp', login_required(views.CbersTileView.as_view()), name='imagery_cbers_tile'),
    # CBERS-2B HRC de 2007–2010: baixado e corrigido no servidor (cbers2b_service.py).
    path('imagens/cbers2b/cenas/', login_required(views.Cbers2bScenesView.as_view()), name='imagery_cbers2b_scenes'),
    path('imagens/cbers2b/<str:scene>/preparar/', login_required(views.Cbers2bPrepareView.as_view()), name='imagery_cbers2b_prepare'),
    path('imagens/cbers2b/<str:scene>/progresso/', login_required(views.Cbers2bProgressView.as_view()), name='imagery_cbers2b_progress'),
    path('imagens/cbers2b/<str:scene>/<str:comp>/<int:z>/<int:x>/<int:y>.webp', login_required(views.Cbers2bTileView.as_view()), name='imagery_cbers2b_tile'),
    # Landsat 4/5/7 de 1984–2012 (Microsoft Planetary Computer, sem chave).
    path('imagens/landsat-antigo/cenas/', login_required(views.LandsatLegacyScenesView.as_view()), name='imagery_landsat_legacy_scenes'),
    path('imagens/landsat-antigo/<str:scene>/<str:comp>/<int:z>/<int:x>/<int:y>.png', login_required(views.LandsatLegacyTileView.as_view()), name='imagery_landsat_legacy_tile'),
    # Sentinel-2 (Copernicus) mês a mês, cena a cena (Microsoft Planetary Computer, sem chave).
    path('imagens/sentinel2/cenas/', login_required(views.Sentinel2ScenesView.as_view()), name='imagery_sentinel2_scenes'),
    path('imagens/sentinel2/<str:scene>/<str:comp>/<int:z>/<int:x>/<int:y>.webp', login_required(views.Sentinel2TileView.as_view()), name='imagery_sentinel2_tile'),
    # Provedores OGC (planet, copernicus): ver OGC_PROVIDERS em imagery_service.py.
    path('imagens/<str:provider>/camadas/', login_required(views.ProviderLayersView.as_view()), name='imagery_provider_layers'),
    path('imagens/<str:provider>/<str:layer>/<int:z>/<int:x>/<int:y>', login_required(views.ProviderTileView.as_view()), name='imagery_provider_tile'),
    path('termos/', views.termos, name='termos_de_uso'),
    path('privacidade/', views.politica_privacidade, name='politica_privacidade'),
]
