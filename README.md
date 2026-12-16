# Plataforma de Sobreposição Ambiental

Aplicação Django para análise geoespacial de imóveis rurais. Ela recebe uma área de interesse por número do CAR, arquivo ZIP com shapefile ou PDFs do CAR, cruza essa geometria com várias bases ambientais/fundiárias e apresenta os resultados em tela, mapa, relatório e arquivos para download.

## O que a aplicação faz

- Consulta registros do SICAR/CAR cadastrados no banco.
- Recebe shapefile compactado em ZIP e extrai a geometria da propriedade.
- Lê PDFs de Recibo e Demonstrativo do CAR usando `pdfplumber`.
- Calcula sobreposição entre a área analisada e bases como zoneamento, fitoecologia, APAs, terras indígenas, quilombolas, veredas, unidades de conservação, municípios, SIGEF, assentamentos, SNIC, MapBiomas, embargos IBAMA, PRODES, IPUCA, rodovias, bases estaduais (embargos, autorizações de supressão, UCs e alertas de desmatamento dos órgãos de outros estados) e bases federais do Brasil todo (embargos do ICMBio, UCs do CNUC, florestas públicas do CNFP, processos minerários da ANM e cavernas do CANIE).
- Calcula áreas em hectares usando geometrias convertidas para SIRGAS 2000 / UTM 22S (`EPSG:31982`).
- Exibe resultados por base, polígonos no mapa, tabelas, relatório para impressão e downloads em KML/SHP.
- Importa bases geográficas a partir de arquivos ZIP cadastrados no painel administrativo.
- Executa importações também por Celery/RabbitMQ.
- Conector MCP para o Claude e o ChatGPT: análises, relatórios, mapa e downloads pela conversa (ver `mcp_connector/README.md`).

## Stack principal

- Python 3.11
- Django 5.2
- GeoDjango/PostGIS
- GeoPandas, Shapely, PyProj, GDAL/GEOS
- Celery com RabbitMQ
- django-celery-results e django-celery-beat
- django-leaflet para visualização geográfica no admin
- pdfplumber para extração de texto de PDFs
- uWSGI e Nginx para execução em Docker

## Fluxo resumido

1. O usuário acessa a tela inicial em `/`: a navegação livre ("Explorar"), um mapa com as imagens de satélite, a visão 3D e ferramentas de desenho (polígono, linha, ponto), sem análise nenhuma. O tour 3D do SICAR e o mapa 2D do CAR continuam no menu (`/?interface=livre|3d|simples`).
2. A análise é opcional: em "Analisar propriedade", informa um CAR, envia um ZIP com shapefile, um KML ou um PDF de recibo/demonstrativo, ou clica em "Analisar esta área" num polígono desenhado.
3. A aplicação obtém uma geometria válida (`GEOSGeometry`, SRID 4674).
4. `SearchAll` cria um alvo geográfico e executa `OverlapPipeline`.
5. `OverlapService` consulta cada camada geográfica e calcula as interseções.
6. Os formatadores transformam cada interseção em dados amigáveis para a interface.
7. `FinalResultBuilder` monta o resultado final para tela, mapa, relatório e sessão.
8. O usuário visualiza os resultados em `/results/`, imprime relatório em `/report/print/` ou baixa KML/SHP.

## Como rodar com Docker

Copie `.env.example` para `.env`, preencha os valores e execute:

```bash
docker compose up --build
```

Serviços criados:

- `db`: PostgreSQL 16 + PostGIS, dados no volume `overlay-db-data`, publicado em `127.0.0.1:5433`.
- `rabbitmq`: broker Celery, com painel em `http://localhost:15673` (só no próprio servidor).
- `redis`: cache, publicado em `127.0.0.1:6380`.
- `app`: Django rodando via uWSGI, publicado em `http://127.0.0.1:8001` (só no próprio servidor).
- `worker`: worker Celery.
- `beat`: agendador Celery Beat.
- `nginx`: proxy público na porta `8020`, servindo estáticos e mídia.

As portas do host podem ser trocadas no `.env`:

| Variável | Padrão | Serviço |
|---|---|---|
| `OVERLAY_HTTP_PORT` | `8020` | nginx (porta pública) |
| `OVERLAY_APP_PORT` | `8001` | Django/uWSGI (127.0.0.1) |
| `OVERLAY_DB_PORT` | `5433` | PostgreSQL/PostGIS (127.0.0.1) |
| `OVERLAY_REDIS_PORT` | `6380` | Redis (127.0.0.1) |
| `OVERLAY_RABBITMQ_PORT` | `5673` | RabbitMQ AMQP (127.0.0.1) |
| `OVERLAY_RABBITMQ_ADMIN_PORT` | `15673` | Painel do RabbitMQ (127.0.0.1) |

Dentro da rede Docker os serviços continuam se falando pelas portas padrão (`app:8000`, `redis:6379`, `rabbitmq:5672`).

## Como rodar localmente

### Windows nesta máquina

O ambiente configurado é `.venv` (Python com as bibliotecas GIS). Para iniciar:

```powershell
.\runserver.cmd
```

Esse comando usa `.venv\Scripts\python.exe` e, quando a porta local `5433`
está fechada, abre um túnel SSH para o PostGIS em `root@82.25.66.238`.
É necessário acesso ao servidor com a chave SSH já configurada. O banco utilizado
é o banco existente no servidor. Acesse `http://127.0.0.1:8000/` e use `Ctrl+C`
para encerrar o servidor e o túnel criado pelo comando.

Para escolher outra porta: `.\runserver.cmd -Address 127.0.0.1:8001`.
Com o túnel já aberto, também é possível executar diretamente
`.\.venv\Scripts\python.exe manage.py runserver`.

### Instalação em um novo ambiente

```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --no-input
python manage.py runserver
```

Para tarefas assíncronas, rode também RabbitMQ e:

```bash
celery -A kernel worker -l info
celery -A kernel beat -l info --scheduler django_celery_beat.schedulers:DatabaseScheduler
```

## Variáveis de ambiente

O projeto lê configurações pelo `python-decouple`. O `.env` não deve ser versionado.

Variáveis esperadas:

- `SECRET_KEY`: chave secreta do Django.
- `DEBUG`: controla modo de desenvolvimento/produção.
- `DB_ENGINE`: engine do banco, normalmente PostGIS.
- `DB_NAME`: nome do banco.
- `DB_USER`: usuário do banco.
- `DB_PASSWORD`: senha do banco.
- `HOST_BD`: host do banco.
- `PORT_BD`: porta do banco.
- `GDAL_LIBRARY_PATH`: caminho da biblioteca GDAL.
- `GEOS_LIBRARY_PATH`: caminho da biblioteca GEOS.
- `CELERY_BROKER_URL`: URL do RabbitMQ.
- `CELERY_RESULT_BACKEND`: backend de resultado Celery.
- `PLANET_WMS_URL`: link WMS/WMTS opcional da Planet (com a chave), como o usado no QGIS.
- `PLANET_API_KEY`: alternativa ao link; usa os mosaicos de basemap da conta Planet.
- `COPERNICUS_WMS_URL`: link WMS opcional do Copernicus Data Space (conta gratuita), com Sentinel-1/2.

Imagens do mapa de resultados geradas no próprio servidor
(`analysis/services/view_services/raster_tiles.py`): o uso do solo e a área
queimada do MapBiomas e as cenas CBERS-4A (2 m) do INPE são lidos por HTTP,
direto dos GeoTIFFs públicos, só no trecho de cada tile. Cada tile novo custa
de 0,3 a 3 s; depois fica no cache do Django (Redis) por 7 dias. Os GeoTIFFs
do MapBiomas não têm pirâmide de zoom, por isso só aparecem a partir do zoom
10 (CBERS, do zoom 12).

CBERS-2B HRC (2,7 m, set/2007–mar/2010; `cbers2b_service.py`): o nível 2 do
INPE chega a ter quilômetros de erro de posição e os GeoTIFFs não têm
pirâmide. O painel mostra a miniatura do INPE de cada cena (para ver nuvem
antes de baixar) e, no botão "Baixar e corrigir esta cena", o servidor baixa
o HRC (~55 MB) e só as linhas do CCD sobre ele, corrige a posição pelo
Landsat 5/7 da data (correlação de fase, ajuste afim; erro restante de
10–16 m nos testes), alinha o CCD da mesma passagem para a fusão colorida e
guarda tudo em `IMAGERY_CACHE_DIR` (~20–30 s, metade no download; o painel
mostra a etapa). As seguintes abrem na hora.

Sentinel-2 mês a mês (10 m, de 2015 até a passagem mais recente; sem chave):
no painel Imagem o usuário escolhe o mês (lista ou setas ‹ ›), depois a cena
daquele mês que cobre o centro do mapa (uma por passagem do satélite, com a
data e a nuvem; abre na de menos nuvem) e a composição (cor natural, falsa
cor, agricultura, SWIR ou NDVI). O catálogo e os tiles vêm do acervo
Copernicus Sentinel-2 L2A no Microsoft Planetary Computer, o mesmo serviço do
Landsat 5/7: as cenas são as do Copernicus Data Space, mas lá os pixels
exigem conta e têm cota mensal. A lista do mês corrente é renovada a cada
30 min; os tiles ficam 7 dias no cache (`sentinel2_scenes` e `sentinel2_tile`
em `imagery_service.py`).

"Melhorar imagem" (painel Imagem; Landsat 5/7, CBERS-4A, CBERS-2B): contraste
da cena, interpolação bicúbica e nitidez na escala do pixel do sensor
(`image_enhance.py`). Não é super-resolução: não cria detalhe.
- `GOOGLE_MAPS_API_KEY`: chave opcional do Google com a Map Tiles API ativada (imagem de satélite do Google).
- `IMAGERY_CACHE_DIR`: pasta das cenas CBERS-2B baixadas (padrão `.cache/imagens`, fora de `media/`).
- `IMAGERY_CACHE_MAX_MB`: limite dessa pasta (padrão 6000); acima dele saem as cenas usadas há mais tempo.
- `STATIC_VERSION`: versão/cache-busting de arquivos estáticos.

## Comandos úteis de importação

Os comandos importam dados dos ZIPs cadastrados no painel `FileManagement`.

```bash
python manage.py import_sicar_area
python manage.py import_zoning_area
python manage.py import_phyto_ecology_area   # sem ZIP: baixa do WFS do IBGE (BDIA)
python manage.py import_protection_area
python manage.py import_indigenous_area
python manage.py import_quilobolas_area
python manage.py import_paths_areas
python manage.py import_coservations_unit_area
python manage.py import_municial_boundaries
python manage.py import_sigef_area
python manage.py import_ruralsettlement_area
python manage.py import_snic_total_Area
python manage.py deforestation_import
python manage.py embargoe_import
python manage.py prodes_import
python manage.py Highways_area
python manage.py ipuca_area
```

Também existe:

```bash
python manage.py truncate_reset <tabela>
python clean_pycache.py
```

## Estrutura do projeto

### Raiz

- `.gitignore`: define arquivos ignorados pelo Git, como `.env`, `venv/`, caches, banco local, mídia, `staticfiles/` e logs gerados.
- `.env`: arquivo local de configuração e segredos. Não deve ir para o Git.
- `.DS_Store`: metadado gerado pelo macOS. Não faz parte da aplicação.
- `README.md`: documentação do projeto.
- `manage.py`: CLI padrão do Django.
- `requirements.txt`: dependências Python.
- `Dockerfile`: imagem da aplicação com Python, GDAL, GEOS, PROJ, dependências e uWSGI.
- `docker-compose.yml`: orquestra app, RabbitMQ, worker, beat e Nginx.
- `nginx/`: configuração do proxy Nginx (`default.conf`) e página "Sistema atualizando" mostrada durante o deploy.
- `uwsgi.ini`: configuração do uWSGI.
- `clean_pycache.py`: script para remover `__pycache__`, `.pyc` e `.pyo`.
- `car_data.json`: arquivo gerado em runtime com dados de análise extraídos de PDF/CAR.
- `final_output.json`: arquivo gerado em runtime com o último resultado completo da análise.
- `performance_log.json`: arquivo gerado em runtime com tempos da análise.
- `venv/`: ambiente virtual local.
- `staticfiles/`: saída do `collectstatic`.
- `tests/`: arquivos HTML/CSS usados como referência/teste visual de relatório.

### `kernel/`

Projeto Django principal.

- `settings.py`: configura apps, banco, arquivos estáticos, mídia, Celery, GDAL/GEOS, autenticação e variáveis de ambiente.
- `urls.py`: registra as rotas principais: admin, autenticação e análise.
- `wsgi.py` e `asgi.py`: pontos de entrada para servidores WSGI/ASGI.
- `celery.py`: inicializa o Celery e descobre tarefas dos apps.
- `models.py`: define `GeoBaseModel`, classe abstrata usada por quase todas as bases geográficas.
- `utils.py`: funções auxiliares para área, extração de geometria, localização de cidade/UF, parsing decimal e reset de tabelas.
- `context_processors.py`: injeta `STATIC_VERSION` nos templates.
- `apps.py`: configuração do app `kernel`.
- `service/geometry_processing_service.py`: converte WKT em `GeometryField`, corrige SRID e calcula área em m²/ha.
- `service/database_maintenance_service.py`: executa `TRUNCATE` e reinicia sequência de IDs.
- `service/city_state_locator_service.py`: usa Nominatim/OpenStreetMap para localizar município e UF a partir de uma geometria.
- `service/abstract/base_formatter.py`: contrato base para formatadores de resultados.
- `management/commands/truncate_reset.py`: comando administrativo para limpar tabela e reiniciar sequência.

### `analysis/`

App da experiência principal de análise.

- `urls.py`: rotas de upload, resultados, relatório, downloads e termos.
- `views.py`: controla upload de ZIP/PDF, busca por CAR, análise de coordenadas, resultados, relatório e exportação KML/SHP.
- `services/view_services/zip_upload_service.py`: lê o ZIP enviado e retorna um `GeoDataFrame`.
- `services/analyze_coordinates/search_for_car.py`: localiza um registro SICAR e executa análise pela geometria dele.
- `services/analyze_coordinates/search_all.py`: serviço de alto nível que executa toda a análise de sobreposição.
- `services/analyze_coordinates/overlap/geometry_target.py`: representa a geometria alvo e calcula sua área.
- `services/analyze_coordinates/overlap/overlap_service.py`: calcula interseções espaciais entre o alvo e uma camada.
- `services/analyze_coordinates/overlap/pipeline.py`: percorre todas as camadas registradas e aplica formatadores.
- `services/analyze_coordinates/overlap/formatter_register.py`: registra todos os modelos analisados e seus formatadores.
- `services/analyze_coordinates/overlap/final_result_builder.py`: monta a resposta final consumida pela interface.
- `templates/analysis/*.html`: páginas de upload, resultados, relatório, loader, termos e landing page.
- `templates/analysis/components/`: componentes reutilizados nos resultados.
- `templates/analysis/components/tables/`: tabelas específicas por base.
- `templates/analysis/components/base/`: componentes específicos para tipos de resultado.
- `static/analysis/css/*.css`: estilos das telas, relatório e termos.
- `static/analysis/js/maps.js`: lógica do mapa.
- `static/analysis/js/upload.js`: interações da tela de upload.
- `static/analysis/images/terraview_logo.png` / `terraview_logo_dark.png`: logo (fundo claro / fundo escuro); `favicon.png` e `terraview_icon_180.png`: ícone da aba e do celular.
- `admin.py`, `apps.py`, `__init__.py`: arquivos padrão do app Django.

### `control_panel/`

Painel administrativo para cadastrar os arquivos ZIP usados nas importações.

- `models.py`: modelo `FileManagement`, com um campo de arquivo para cada base.
- `admin.py`: registra `FileManagement` no admin e limita a criação a um único registro.
- `signals.py`: remove arquivos antigos quando um ZIP é substituído.
- `utils.py`: obtém o registro de gerenciamento de arquivos.
- `migrations/`: histórico das alterações de schema do painel.
- `apps.py`, `__init__.py`: configuração padrão do app.

### `car_system/`

Base SICAR/CAR.

- `models.py`: modelo `SicarRecord`, com número CAR, status, data de atualização e dados geográficos herdados.
- `utils.py`: helper para consultar registros SICAR.
- `admin.py`: registro no admin com visualização Leaflet.
- `tasks/sicar_importer.py`: importador da base SICAR a partir do ZIP cadastrado.
- `tasks/celery_tasks.py`: task Celery para importar SICAR.
- `management/commands/import_sicar_area.py`: comando Django para importação manual.
- `services/formatter/sicar_formatter.py`: formata interseções SICAR para a tela.
- `migrations/`: evolução do schema da base SICAR.

### `environmental_layers/`

Bases ambientais gerais.

- `models.py`: modelos `ZoningArea`, `PhytoecologyArea`, `EnvironmentalProtectionArea` e `IndigenousArea`.
- `constants.py`: constantes usadas pelo domínio ambiental.
- `admin.py`: registros no admin com mapa Leaflet.
- `tasks/*_importer.py`: importadores de zoneamento, fitoecologia, proteção ambiental e terras indígenas.
- `tasks/celery_tasks.py`: tasks Celery dessas importações.
- `management/commands/import_*.py`: comandos Django para importação manual.
- `services/formatter/*.py`: formatadores dessas camadas para a análise.
- `migrations/`: histórico das tabelas ambientais.

### `naturatins/`

Bases relacionadas a Naturatins/territórios locais.

- `models.py`: modelos `Quilombolas`, `Paths`, `ConservationUnits` e `MunicipalBoundaries`.
- `admin.py`: registros no admin com Leaflet.
- `tasks/*_importer.py`: importadores de quilombolas, veredas, unidades de conservação e municípios.
- `tasks/celery_tasks.py`: tasks Celery dessas importações.
- `management/commands/import_*.py`: comandos manuais.
- `services/formatter/*.py`: formatadores das camadas.
- `migrations/`: histórico do schema.

### `gov/`

Bases fundiárias/governamentais.

- `models.py`: modelos `Sigef`, `Ruralsettlement` e `SnicTotal`.
- `admin.py`: registros no admin.
- `tasks/*_importer.py`: importadores das três bases.
- `tasks/celery_tasks.py`: tasks Celery.
- `management/commands/import_*.py`: comandos manuais.
- `services/formatter/*.py`: formatadores para resultados.
- `migrations/`: histórico do schema.

### `deforestation_fires/`

Bases de desmatamento, embargos, PRODES e as do Painel de Monitoramento do Desmatamento no Tocantins do MPTO (https://storymaps.arcgis.com/stories/ca3768747cdc4274bade5ed9179bed0d).

- `models.py`: modelos `DeforestationMapbiomas`, `Embargoes`, `Prodes` e os do MPTO: `MptoAuthorizedDeforestation` (AEF do Naturatins), `MptoRealTimeAlert` (alertas em tempo real), `MptoDeforestationClassification` (desmatamento legal/ilegal por imóvel) e `MptoPropertyAlertHistory` (alertas por imóvel desde 2019).
- `tasks/mpto_importers.py`: importadores das bases do MPTO, direto da API pública do ArcGIS Online (`kernel/service/arcgis.py`); reprocessados toda terça pelo Celery Beat (migração `0013`).
- `constants.py`: constantes do domínio.
- `utils.py`: monta URL relacionada ao MapBiomas.
- `admin.py`: registros no admin.
- `tasks/*_importer.py`: importadores de MapBiomas, embargos e PRODES.
- `tasks/celery_tasks.py`: tasks Celery.
- `management/commands/deforestation_import.py`: importa desmatamento MapBiomas.
- `management/commands/embargoe_import.py`: importa embargos.
- `management/commands/prodes_import.py`: importa PRODES.
- `management/commands/convert.py`: comando auxiliar de conversão.
- `services/formatter/*.py`: formatadores das bases.
- `migrations/`: histórico do schema.

Fora do Tocantins, PRODES, MapBiomas, SIGEF e processos minerários (SIGMINE) não são importados inteiros (o PRODES do Brasil passa de 3 milhões de polígonos; SIGEF e SIGMINE, de centenas de milhares): na análise de uma área em outro estado, `analysis/services/analyze_coordinates/overlap/live_layers.py` busca na API só o retângulo da área e grava no banco como cache (upsert por `hash_id`), como o SICAR. Se a API cair, a análise usa o que já está gravado e mostra um aviso.

### `state_layers/`

Bases públicas dos órgãos ambientais dos outros estados e de órgãos federais, lidas direto das APIs (GeoServer/WFS e ArcGIS REST), uma tabela por tema com a UF e o órgão de cada feição. Dados pessoais (nome de pessoa, CPF/CNPJ, telefone, e-mail, titular de processo minerário) não são gravados.

- `models.py`: `StateEmbargo` (embargos de GO, MS, MG, SC, ES, RO, MT e CE), `StateSuppressionAuthorization` (ASV, autorizações de desmate e exploração florestal de GO, MS, MG, SP, BA, MT, RO e PR), `StateConservationUnit` (UCs estaduais de GO, DF, MS, MG, SP, PR, PA, MT, RO, AM, BA, PB, ES e RJ) e `StateDeforestationAlert` (Harpia da BA, alertas do IBRAM-DF e Lista de Desmatamento Ilegal do PA). Federais, do Brasil todo: `IcmbioEmbargo` (embargos do ICMBio), `NationalConservationUnit` (CNUC/MMA: UCs federais e municipais, e estaduais dos estados sem API própria; as só do TO ficam de fora), `PublicForest` (CNFP/SFB, sem terras indígenas e UCs), `MiningProcess` (SIGMINE/ANM: TO importado, resto ao vivo) e `Cave` (CANIE, cada caverna com o raio de 250 m da CONAMA 347/2004).
- `sources.py`: catálogo das camadas (endereço, filtro e mapeamento de campos). A SEMA-MT exige a `authkey` pública que ela divulga no site (`SEMA_MT_AUTHKEY` no settings).
- `national_sources.py`: catálogo das camadas federais (INDE, SFB, ANM). Os nomes das camadas do CNUC, CNFP e CANIE carregam a data da versão e mudam a cada atualização do órgão.
- `tasks/importers.py`: atualiza camada por camada; a que falhar mantém os dados antigos. Reprocessados toda quarta pelo Celery Beat (migrações `0002` e `0004`; a `0004` também agenda o SIGEF do TO, que passou a vir do geoportal do INCRA).
- `services/formatters.py`: formatadores das bases.

### `seplan/`

Bases IPUCA e rodovias.

- `models.py`: modelos `Highways` e `Ipuca`.
- `admin.py`: registros no admin.
- `views.py`: arquivo de views padrão, sem fluxo principal implementado.
- `tests.py`: teste simples de modelo.
- `tasks/Highways_importer.py` e `tasks/ipuca_importer.py`: importadores.
- `tasks/celery_tasks.py`: tasks Celery.
- `management/commands/Highways_area.py` e `ipuca_area.py`: comandos de importação.
- `services/formatter/Highways.py` e `ipuca.py`: formatadores.
- `migrations/`: histórico do schema.

### `doc_extractor/`

Extração e parsing de PDFs do CAR.

- `services/pdf_engine.py`: funções diretas para extrair texto de PDFs com `pdfplumber`.
- `services/parsers/constants.py`: enum dos tipos de documento.
- `services/parsers/context/extract_data_context.py`: coordena extrator e parser.
- `services/parsers/contract/*.py`: contratos abstratos para extratores e parsers.
- `services/parsers/factory/documents_parser_factory.py`: cria parser de Recibo ou Demonstrativo.
- `services/parsers/implement/extract_text/extract_pdf_plumber.py`: implementação de extração com `pdfplumber`.
- `services/parsers/implement/parcer_document/receipt_parser.py`: parser orientado a objeto para Recibo.
- `services/parsers/implement/parcer_document/statement_parser.py`: parser orientado a objeto para Demonstrativo.
- `services/parsers/database/receipt_info.py`: dataclass com campos extraídos do Recibo.
- `services/parsers/database/statement_info.py`: dataclass com campos extraídos do Demonstrativo.
- `services/parsers/recibo.py` e `demonstrativo.py`: funções antigas/auxiliares de parsing.
- `views.py`, `models.py`, `admin.py`, `tests.py`, `migrations/`: estrutura padrão do app.

## Padrões importantes do código

- Todos os modelos geográficos relevantes herdam de `GeoBaseModel`.
- O campo `geometry` guarda WKT textual.
- O campo `usable_geometry` guarda a geometria espacial usada nas consultas PostGIS.
- `area_m2` e `area_ha` são pré-calculados para acelerar a análise.
- Cada base tem um `Importer` para ler ZIP/shapefile, criar registros e processar geometria.
- Cada base tem um `Formatter` para transformar interseções em dados prontos para UI.
- `FormatterRegister` define quais bases entram na análise.
- `OverlapService` usa `usable_geometry__intersects` e `Intersection` para calcular sobreposições.
- `FinalResultBuilder` consolida resultados por base e prepara polígonos para o mapa.

## Arquivos gerados em execução

- `final_output.json`: última saída estruturada da análise.
- `performance_log.json`: tempos de processamento.
- `car_data.json`: dados extraídos/processados durante análise por documento.
- `media/`: uploads feitos pelo admin.
- `staticfiles/`: arquivos estáticos coletados.

Esses arquivos normalmente não devem ser usados como fonte permanente de dados; o banco é a fonte principal.
