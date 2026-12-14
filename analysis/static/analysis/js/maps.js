(function (global) {
    'use strict';

    // Estado do último mapa inicializado nesta página, usado por focusMapLayer
    // para permitir que os cards de resultado apontem/centralizem o mapa.
    var mapState = null;

    // Fonte que representa o contorno da propriedade — única camada que
    // começa marcada por padrão no mapa interativo.
    var PROPERTY_FONTE = 'Área da Propriedade';
    // Ponto sem imóvel do SICAR: o mapa mostra só o local (ver result_map_formatter).
    var POINT_FONTE = 'Ponto informado';

    // Tile vazio usado pelas fontes com seletor (Planet, Wayback) enquanto a
    // lista de mosaicos/datas não chega, para não pedir tiles sem a opção.
    var BLANK_TILE = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7';

    // "Melhorar imagem" (painel Imagem): as fontes com `enhance` no picker
    // pedem os tiles com ?realce=1 (contraste, interpolação e nitidez no
    // servidor; ver image_enhance.py).
    var ENHANCE_QUERY = '?realce={realce}';
    var ENHANCE_HINT = 'Contraste ajustado à cena, interpolação suave e nitidez. ' +
        'Deixa mais legível o que o satélite registrou; não cria detalhes.';

    function csrfToken() {
        var el = document.querySelector('input[name="csrfmiddlewaretoken"]');
        if (el) return el.value;
        // Nome em CSRF_COOKIE_NAME (kernel/settings.py).
        var match = document.cookie.match(/(?:^|;\s*)terraview_csrftoken=([^;]+)/);
        return match ? decodeURIComponent(match[1]) : '';
    }

    /**
     * Conta para o painel (Buscas → "O que as pessoas fazem") uma ação feita
     * no navegador: `acao` é uma das `ACOES_DO_NAVEGADOR` de
     * control_panel/usage.py. Nunca atrapalha a tela: falhas são ignoradas.
     */
    global.registrarUso = function (acao, detalhe) {
        try {
            fetch(global.USO_URL || '/uso/', {
                method: 'POST', credentials: 'same-origin', keepalive: true,
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
                body: JSON.stringify({ acao: acao, detalhe: detalhe || '' })
            }).catch(function () {});
        } catch (e) { /* sem fetch: não conta */ }
    };

    // Landsat (USGS/NASA) no Living Atlas da Esri: Landsat 8/9 de 2013 em
    // diante (antes disso, só as épocas do Global Land Survey, que o seletor
    // esconde: 1984–2012 vem completo do Planetary Computer). Os anos do
    // seletor vêm do catálogo no centro do mapa. `res`: resolução das bandas.
    var LANDSAT_URL = 'https://landsat2.arcgis.com/arcgis/rest/services/Landsat/MS/ImageServer';
    var LANDSAT_THERMAL = 'Band 10 Surface Temperature in Celsius';
    var LANDSAT_RENDERINGS = [
        { value: 'Natural Color with DRA', text: 'Cor natural', res: 30 },
        { value: 'Color Infrared with DRA', text: 'Infravermelho falsa-cor (vegetação em vermelho)', res: 30 },
        { value: 'NDVI Colorized', text: 'NDVI (vigor da vegetação)', res: 30 },
        { value: 'Agriculture with DRA', text: 'Agricultura (SWIR · NIR · azul)', res: 30 },
        { value: 'Short-wave Infrared with DRA', text: 'Infravermelho de ondas curtas (SWIR)', res: 30 },
        // Banda térmica só existe no Landsat 8/9; o sensor tem 100 m.
        { value: LANDSAT_THERMAL, text: 'Temperatura da superfície em °C (2013+)', res: 100 }
    ];

    // A banda térmica vem em °C brutos (≈ 20–50), que viram quase preto numa
    // imagem 0–255: estica 20–50 °C e pinta de azul (frio) a vermelho (quente).
    var THERMAL_MIN = 20, THERMAL_MAX = 50;

    function thermalRampSegment(from, to) {
        return { type: 'algorithmic', fromColor: from.concat(255), toColor: to.concat(255), algorithm: 'esriCIELabAlgorithm' };
    }

    function landsatRenderingRule(value) {
        if (value !== LANDSAT_THERMAL) return { rasterFunction: value };
        var stops = [[49, 54, 149], [116, 173, 209], [255, 255, 191], [244, 109, 67], [165, 0, 38]];
        return {
            rasterFunction: 'Colormap',
            rasterFunctionArguments: {
                Colorramp: {
                    type: 'multipart',
                    colorRamps: stops.slice(1).map(function (to, i) { return thermalRampSegment(stops[i], to); })
                },
                Raster: {
                    rasterFunction: 'Stretch',
                    rasterFunctionArguments: {
                        StretchType: 5,
                        Statistics: [[THERMAL_MIN, THERMAL_MAX, (THERMAL_MIN + THERMAL_MAX) / 2, 5]],
                        Raster: { rasterFunction: LANDSAT_THERMAL }
                    }
                }
            }
        };
    }

    // Os mesmos serviços e composições na visão 3D (map_3d_view.js).
    global.IMAGERY_DEFS = {
        LANDSAT_URL: LANDSAT_URL,
        LANDSAT_RENDERINGS: LANDSAT_RENDERINGS,
        landsatRenderingRule: landsatRenderingRule,
        monthOptions: monthOptions
    };

    /**
     * Parâmetros de consulta por ponto nos serviços ArcGIS. A geometria vai
     * em JSON com o sistema de coordenadas: no formato curto "x,y" alguns
     * serviços (ex.: Landsat) ignoram o filtro e devolvem cenas de qualquer
     * lugar do mundo.
     */
    function pointQuery(latlng, extra) {
        var params = {
            f: 'json',
            geometry: JSON.stringify({ x: latlng.lng, y: latlng.lat, spatialReference: { wkid: 4326 } }),
            geometryType: 'esriGeometryPoint',
            spatialRel: 'esriSpatialRelIntersects',
            returnGeometry: 'false'
        };
        Object.keys(extra).forEach(function (k) { params[k] = extra[k]; });
        return new URLSearchParams(params);
    }

    // ImageServer da Esri que gera a imagem na hora (~3 s por pedido): em vez
    // de tiles, o esri-leaflet pede uma imagem do tamanho da tela a cada
    // movimento.
    function imageServerLayer(url, rasterFunction, attribution, pane) {
        return L.esri.imageMapLayer({
            url: url,
            renderingRule: { rasterFunction: rasterFunction },
            format: 'jpgpng',
            f: 'image',
            pane: pane || 'tilePane',
            attribution: attribution
        });
    }

    /**
     * Camada de tiles que não pede nada abaixo de `minDataZoom` (tiles
     * gerados no servidor a partir de GeoTIFF: afastado demais seria lento).
     * O `minZoom` do Leaflet não serve: ele limita o zoom do mapa inteiro
     * quando a camada é o mapa base.
     */
    var MinZoomTileLayer = L.TileLayer.extend({
        getTileUrl: function (coords) {
            if (coords.z < this.options.minDataZoom) return BLANK_TILE;
            return L.TileLayer.prototype.getTileUrl.call(this, coords);
        }
    });
    global.MinZoomTileLayer = MinZoomTileLayer;

    function formatDateBR(isoDate) {
        var p = (isoDate || '').split('-');
        return p.length === 3 ? p[2] + '/' + p[1] + '/' + p[0] : isoDate;
    }

    var MONTH_NAMES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho',
        'julho', 'agosto', 'setembro', 'outubro', 'novembro', 'dezembro'];

    /** Anos de `last` a `first`, como opções do seletor de período. */
    function yearOptions(first, last) {
        var options = [];
        for (var y = +last; y >= +first; y--) options.push({ value: String(y), text: String(y) });
        return options;
    }

    /**
     * Meses de `first` a `last` ('AAAA-MM'), do mais recente ao mais antigo,
     * como opções de seletor agrupadas por ano (`group`).
     */
    function monthOptions(first, last) {
        var options = [];
        var year = +last.slice(0, 4), month = +last.slice(5, 7);
        var firstYear = +first.slice(0, 4), firstMonth = +first.slice(5, 7);
        while (year > firstYear || (year === firstYear && month >= firstMonth)) {
            options.push({
                value: year + '-' + (month < 10 ? '0' : '') + month,
                text: MONTH_NAMES[month - 1] + ' de ' + year,
                group: String(year)
            });
            if (--month === 0) { month = 12; year--; }
        }
        return options;
    }

    /**
     * Creates and returns the base layers for the map.
     * @param {object} imagery URLs de `imagery_config()` (imagery_service.py)
     * @param {object} opts `pane` (lado direito da comparação usa o seu),
     *   `noBackdrop` (sem a Esri por baixo da Wayback) e `withMapbiomas`
     *   (inclui o uso do solo do MapBiomas como opção de mapa base).
     * @returns {object} { layers: object, defaultLayer: L.layer, pickers: array }
     */
    function getBaseLayers(imagery, opts) {
        imagery = imagery || {};
        opts = opts || {};
        var pane = opts.pane || 'tilePane';
        var esriSatUrl = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}';
        var baseOSM = L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, pane: pane });
        var baseEsriSat = L.tileLayer(esriSatUrl, { maxZoom: 16, pane: pane });
        var baseCartoLight = L.tileLayer('https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png', { maxZoom: 20, pane: pane });
        var baseTopo = L.tileLayer('https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png', { maxZoom: 17, pane: pane });

        // `imageryInfo` diz ao painel de setupImageryPanel de onde vem a
        // resolução de cada imagem de satélite (camadas sem ele não têm painel).
        baseEsriSat.imageryInfo = { kind: 'esri', name: 'Satélite (Esri)' };
        var layers = { 'Satélite (Esri)': baseEsriSat };
        // Fontes cuja imagem depende de uma escolha (mosaico/data), feita no
        // mesmo painel.
        var pickers = [];

        if (imagery.google_tile_url) {
            var baseGoogle = L.tileLayer(imagery.google_tile_url, {
                maxZoom: 20,
                pane: pane,
                attribution: 'Imagens &copy; Google'
            });
            baseGoogle.imageryInfo = { kind: 'google', text: 'Resolução não informada pelo Google.' };
            layers['Satélite (Google)'] = baseGoogle;
        }

        // Provedores com link WMS/WMTS configurado no servidor (Planet,
        // Copernicus): tiles pelo proxy de `imagery_service.py`.
        (imagery.providers || []).forEach(function (provider) {
            var baseProvider = L.tileLayer(BLANK_TILE, { maxZoom: 19, layer: '', pane: pane, attribution: provider.attribution });
            baseProvider.imageryInfo = { kind: 'provider', resolutionHint: provider.resolution_hint };
            layers[provider.base_name] = baseProvider;
            pickers.push({
                layer: baseProvider,
                template: provider.tile_url,
                param: 'layer',
                label: provider.label,
                listUrl: provider.layers_url,
                parse: function (json) {
                    return (json.layers || []).map(function (l) {
                        return { value: encodeURIComponent(l.id), text: l.title, maxZoom: l.max_zoom };
                    });
                }
            });
        });

        if (imagery.wayback_tile_url && imagery.wayback_releases_url) {
            var baseWayback = L.tileLayer(BLANK_TILE, { maxZoom: 19, release: '', pane: pane, attribution: 'Imagens &copy; Esri (World Imagery Wayback)' });
            baseWayback.imageryInfo = { kind: 'esri' };
            layers['Histórico (Esri Wayback)'] = baseWayback;
            var waybackPicker = {
                layer: baseWayback,
                template: imagery.wayback_tile_url,
                param: 'release',
                // A data da lista é a da versão publicada pela Esri, não a da
                // foto: a lista passa a mostrar só as versões com foto nova no
                // centro do mapa, com a data da foto na frente (ver
                // localizeWayback em setupImageryPanel).
                label: 'Versão do mosaico',
                listUrl: imagery.wayback_releases_url,
                // Os tiles da Wayback demoram ~1 s cada (redirecionamento +
                // servidor lento): a lista de datas é buscada já ao abrir o
                // mapa, e a Esri atual fica por baixo enquanto eles chegam.
                // Só na Wayback: é a mesma imagem da Esri, então o fundo não
                // se confunde com a imagem escolhida.
                prefetch: true,
                backdrop: opts.noBackdrop ? null : L.tileLayer(esriSatUrl, { maxZoom: 19, maxNativeZoom: 16, zIndex: 0, pane: pane }),
                parse: function (json) {
                    // Todas as versões; a lista do ponto sai delas.
                    waybackPicker.releases = (json.releases || []).map(function (r) {
                        return { value: String(r.id), text: 'Versão de ' + formatDateBR(r.date), date: r.date, metadataUrl: r.metadata_url };
                    });
                    waybackPicker.groups = null;
                    waybackPicker.localKey = null;
                    return waybackPicker.releases;
                }
            };
            pickers.push(waybackPicker);
        }

        // Landsat 8/9 (2013 em diante) gerado na hora pela Esri. O Sentinel-2
        // do mesmo servidor saiu: o Sentinel-2 mês a mês (abaixo) tem as
        // mesmas composições, de 2015 até hoje, com a cena escolhida.
        if (global.L.esri && L.esri.imageMapLayer) {
            var baseLandsat = imageServerLayer(LANDSAT_URL, LANDSAT_RENDERINGS[0].value, 'Landsat (USGS/NASA) &copy; Esri', pane);
            baseLandsat.imageryInfo = { kind: 'landsat' };
            layers['Landsat 8/9 (2013–hoje)'] = baseLandsat;
            pickers.push({
                layer: baseLandsat,
                label: 'Composição',
                options: LANDSAT_RENDERINGS,
                selected: LANDSAT_RENDERINGS[0].value,
                // Imagem lenta: o painel mostra "Carregando imagem…".
                slow: true,
                onSelect: function (value) {
                    baseLandsat.setRenderingRule(landsatRenderingRule(value));
                },
                // Ano da imagem; as opções vêm do catálogo no centro do mapa
                // (renderInfo, tipo 'landsat'). Sem ano: a melhor cena recente.
                secondary: {
                    label: 'Ano',
                    options: [{ value: '', text: 'Melhor cena recente' }],
                    // Antes de 2013 o serviço só tem as épocas do Global Land
                    // Survey: o acervo completo de 1984–2012 é a outra versão.
                    minYear: 2013,
                    selected: '',
                    onSelect: function (year) {
                        if (year) {
                            baseLandsat.setTimeRange(new Date(Date.UTC(+year, 0, 1)), new Date(Date.UTC(+year + 1, 0, 1)));
                        } else {
                            baseLandsat.setTimeRange(null, null);
                        }
                    }
                }
            });
        }

        // Sentinel-2 (Copernicus) mês a mês, 10 m: o usuário escolhe o mês e,
        // dentro dele, a cena (uma por passagem do satélite no centro do
        // mapa). Acervo de 2015 até a passagem mais recente, pelo
        // Planetary Computer (imagery_service.py).
        if (imagery.sentinel2) {
            var s2 = imagery.sentinel2;
            var baseSentinel2 = L.tileLayer(BLANK_TILE, {
                maxZoom: 19, maxNativeZoom: s2.max_native_zoom, scene: '', comp: s2.compositions[0].value, pane: pane,
                attribution: 'Contém dados Copernicus Sentinel modificados, via Microsoft Planetary Computer'
            });
            baseSentinel2.imageryInfo = { kind: 'sentinel2_scenes' };
            layers['Sentinel-2 mês a mês (10 m)'] = baseSentinel2;
            var s2Picker = {
                layer: baseSentinel2,
                template: s2.tile_url,
                param: 'scene',
                label: 'Cena',
                emptyText: 'Nenhuma cena Sentinel-2 deste mês cobre este ponto.',
                followsCenter: true,
                gallery: true,
                // Sem mês escolhido, o servidor devolve o mais recente com cena.
                period: { label: 'Mês', options: monthOptions(s2.first_month, s2.last_month), selected: '' },
                listUrl: function (center) {
                    var month = s2Picker.period.selected;
                    return s2.scenes_url + '?lat=' + center.lat.toFixed(3) + '&lon=' + center.lng.toFixed(3) +
                        (month ? '&mes=' + month : '');
                },
                parse: function (json) {
                    var period = s2Picker.period;
                    if (json.month) {
                        // Página aberta desde o mês passado: a lista ganha o mês novo.
                        if (json.month > period.options[0].value) period.options = monthOptions(s2.first_month, json.month);
                        period.selected = json.month;
                    }
                    return (json.scenes || []).map(function (s) {
                        return {
                            value: s.id,
                            date: s.date,
                            cloud: s.cloud,
                            nodata: s.nodata,
                            tile: s.tile,
                            // "S2B" na lista (o nome inteiro não cabe no seletor); por extenso nos detalhes.
                            text: formatDateBR(s.date) + ' · ' + s.platform.replace('Sentinel-', 'S') + ' · ' + s.cloud + '% nuvens',
                            sceneText: formatDateBR(s.date) + ' · ' + s.platform,
                            short: formatDateBR(s.date).slice(0, 5) + ' · ' + s.platform.replace('Sentinel-', 'S'),
                            preview: s.preview,
                            maxZoom: s2.max_native_zoom
                        };
                    });
                },
                // Mapa arrastado para o quadro vizinho: a cena do mesmo dia.
                // Mês novo: a de menos nuvem (a lista segue por data).
                initial: function (options) {
                    var day = /_MSIL2A_(\d{4})(\d{2})(\d{2})T/.exec(s2Picker.selected || '');
                    var sameDay = day && options.find(function (o) { return o.date === day.slice(1).join('-'); });
                    if (sameDay) return sameDay.value;
                    return options.reduce(function (best, o) { return o.cloud < best.cloud ? o : best; }).value;
                },
                secondary: {
                    label: 'Composição',
                    options: s2.compositions,
                    selected: s2.compositions[0].value,
                    onSelect: function (comp) {
                        baseSentinel2.options.comp = comp;
                        baseSentinel2.redraw();
                    }
                }
            };
            pickers.push(s2Picker);
        }

        // CBERS-4A (INPE), 2 m: tiles gerados no servidor a partir da cena
        // escolhida; a lista de cenas depende do centro do mapa.
        if (imagery.cbers) {
            var baseCbers = new MinZoomTileLayer(BLANK_TILE, {
                maxZoom: 19, minDataZoom: imagery.cbers.min_zoom, scene: '', realce: '0', pane: pane,
                attribution: 'CBERS-4A &copy; INPE (Brazil Data Cube)'
            });
            baseCbers.imageryInfo = { kind: 'cbers', minZoom: imagery.cbers.min_zoom };
            layers['CBERS-4A (2 m, INPE)'] = baseCbers;
            pickers.push({
                layer: baseCbers,
                template: imagery.cbers.tile_url + ENHANCE_QUERY,
                param: 'scene',
                label: 'Cena',
                followsCenter: true,
                gallery: true,
                enhance: {},
                listUrl: function (center) {
                    return imagery.cbers.scenes_url + '?lat=' + center.lat.toFixed(3) + '&lon=' + center.lng.toFixed(3);
                },
                parse: function (json) {
                    return (json.scenes || []).map(function (s) {
                        return {
                            value: s.id, text: formatDateBR(s.date), short: formatDateBR(s.date),
                            thumbnail: s.thumbnail, bbox: s.bbox
                        };
                    });
                }
            });
        }

        // CBERS-2B HRC (INPE), 2,7 m de set/2007 a mar/2010: na 1ª vez o
        // servidor baixa a cena e corrige a posição dela pelo Landsat
        // (cbers2b_service.py), daí o `prepare` antes de pedir os tiles.
        if (imagery.cbers2b) {
            var c2 = imagery.cbers2b;
            var baseCbers2b = new MinZoomTileLayer(BLANK_TILE, {
                maxZoom: 19, minDataZoom: c2.min_zoom, scene: '', comp: 'pan', realce: '0', pane: pane,
                attribution: 'CBERS-2B &copy; INPE (Brazil Data Cube), posição corrigida pelo Landsat (USGS/NASA)'
            });
            baseCbers2b.imageryInfo = { kind: 'cbers2b', minZoom: c2.min_zoom, years: c2.years };
            layers['CBERS-2B (2,7 m, ' + c2.years[0] + '–' + c2.years[1] + ')'] = baseCbers2b;
            var c2Picker = {
                layer: baseCbers2b,
                template: c2.tile_url + ENHANCE_QUERY,
                param: 'scene',
                label: 'Cena (câmera HRC)',
                emptyText: 'Nenhuma cena CBERS-2B HRC (' + c2.years[0] + '–' + c2.years[1] + ') cobre este ponto.',
                followsCenter: true,
                gallery: true,
                enhance: {},
                listUrl: function (center) {
                    return c2.scenes_url + '?lat=' + center.lat.toFixed(3) + '&lon=' + center.lng.toFixed(3);
                },
                parse: function (json) {
                    return (json.scenes || []).map(function (s) {
                        return {
                            value: s.id,
                            date: s.date,
                            ready: s.ready,
                            thumbnail: s.thumbnail,
                            bbox: s.bbox,
                            short: formatDateBR(s.date),
                            sceneText: formatDateBR(s.date) + ' · cena ' + s.name.replace(/_/g, '-'),
                            text: formatDateBR(s.date) + ' · cena ' + s.name.replace(/_/g, '-') + (s.ready ? ' · já baixada' : '')
                        };
                    });
                },
                // A mais perto do marco de 22/07/2008, entre as já baixadas
                // se houver (abrem na hora; as outras esperam o botão).
                initial: function (options) {
                    var ready = options.filter(function (o) { return o.ready; });
                    var pool = ready.length ? ready : options;
                    var target = Date.UTC(2008, 6, 22);
                    function gap(o) { return Math.abs(Date.parse(o.date) - target); }
                    return pool.reduce(function (best, o) { return gap(o) < gap(best) ? o : best; }).value;
                },
                // Cena ainda não baixada só prepara no botão: trocar de cena no
                // seletor (vendo a miniatura) não dispara downloads à toa.
                prepareOnDemand: true,
                prepareLabel: 'Baixar e corrigir esta cena',
                prepareHint: 'Só na primeira vez: ~20 s (download do INPE e correção da posição pelo Landsat).',
                previewCaption: 'Prévia do INPE (antes da correção de posição)',
                preparingText: 'Preparando a cena…',
                progress: function (scene) {
                    return fetch(c2.progress_url.replace('{scene}', encodeURIComponent(scene)), { credentials: 'same-origin' })
                        .then(function (r) { return r.json(); })
                        .then(function (json) { return json.etapa || ''; });
                },
                prepare: function (scene) {
                    return fetch(c2.prepare_url.replace('{scene}', encodeURIComponent(scene)), {
                        method: 'POST', credentials: 'same-origin', headers: { 'X-CSRFToken': csrfToken() }
                    }).then(function (r) {
                        return r.json().catch(function () { return null; }).then(function (json) {
                            if (r.ok && json) return json;
                            var reason = r.status === 403 ? 'sessão expirada ou página antiga; recarregue a página'
                                : 'erro ' + r.status + ' do servidor';
                            throw new Error((json && json.erro) || 'Não foi possível preparar a cena (' + reason + ').');
                        });
                    }, function () {
                        throw new Error('Não foi possível preparar a cena (sem resposta do servidor). Clique de novo para tentar outra vez.');
                    });
                },
                // Composições que a cena tem (sem CCD do mesmo dia, só a
                // pancromática). Começa na cor natural, até o usuário escolher.
                onPrepared: function (info) {
                    var sec = c2Picker.secondary;
                    sec.options = info.compositions;
                    var has = function (v) { return info.compositions.some(function (c) { return c.value === v; }); };
                    if (!sec.touched || !has(sec.selected)) sec.selected = has('cor') ? 'cor' : 'pan';
                    baseCbers2b.options.comp = sec.selected;
                },
                secondary: {
                    label: 'Composição',
                    options: [{ value: 'pan', text: 'Pancromática (preto e branco)' }],
                    selected: 'pan',
                    onSelect: function (comp) {
                        c2Picker.secondary.touched = true;
                        baseCbers2b.options.comp = comp;
                        baseCbers2b.redraw();
                    }
                }
            };
            pickers.push(c2Picker);
        }

        // Landsat cena a cena (Planetary Computer), 30 m: o usuário escolhe o
        // ano e, dentro dele, a passagem (todas as do ano no centro do mapa,
        // com prévia), de 1984 (Landsat 4/5) até hoje (Landsat 8/9).
        if (imagery.landsat_legacy) {
            var ll = imagery.landsat_legacy;
            var baseLandsatScenes = L.tileLayer(BLANK_TILE, {
                maxZoom: 19, maxNativeZoom: ll.max_native_zoom, scene: '', comp: ll.compositions[0].value, realce: '0', pane: pane,
                attribution: 'Landsat (USGS/NASA) via Microsoft Planetary Computer'
            });
            baseLandsatScenes.imageryInfo = { kind: 'landsat_legacy' };
            layers['Landsat cena a cena'] = baseLandsatScenes;
            var lsPicker = {
                layer: baseLandsatScenes,
                template: ll.tile_url + ENHANCE_QUERY,
                param: 'scene',
                label: 'Cena',
                emptyText: 'Nenhuma cena Landsat deste ano cobre este ponto.',
                followsCenter: true,
                gallery: true,
                // Com realce o servidor interpola até o zoom 17 (sem ele, o
                // navegador amplia o pixel de 30 m a partir do 15).
                enhance: { maxZoom: ll.enhanced_max_zoom },
                // Sem ano escolhido, o servidor devolve o mais recente com cena.
                period: { label: 'Ano', options: yearOptions(ll.first_year, ll.last_year), selected: '' },
                listUrl: function (center) {
                    return ll.scenes_url + '?lat=' + center.lat.toFixed(3) + '&lon=' + center.lng.toFixed(3) +
                        '&ano=' + (lsPicker.period.selected || '');
                },
                parse: function (json) {
                    var period = lsPicker.period;
                    if (json.year) {
                        if (json.year > +period.options[0].value) period.options = yearOptions(ll.first_year, json.year);
                        period.selected = String(json.year);
                    }
                    return (json.scenes || []).map(function (s) {
                        var sat = s.platform.replace('landsat-', 'Landsat ');
                        var stripes = s.platform === 'landsat-7' && +s.date.slice(0, 4) >= 2003 ? ' (com faixas)' : '';
                        return {
                            value: s.id,
                            date: s.date,
                            text: formatDateBR(s.date) + ' · ' + sat + stripes + ' · ' + s.cloud + '% nuvens',
                            sceneText: formatDateBR(s.date) + ' · ' + sat + stripes,
                            short: formatDateBR(s.date).slice(0, 5) + ' · ' + s.platform.replace('landsat-', 'L'),
                            cloud: s.cloud,
                            preview: s.preview,
                            // apply() copia para o maxNativeZoom da camada.
                            maxZoom: ll.max_native_zoom
                        };
                    });
                },
                // Ano novo: a cena de menos nuvem (a lista segue por data).
                initial: function (options) {
                    return options.reduce(function (best, o) { return o.cloud < best.cloud ? o : best; }).value;
                },
                secondary: {
                    label: 'Composição',
                    options: ll.compositions,
                    selected: ll.compositions[0].value,
                    onSelect: function (comp) {
                        baseLandsatScenes.options.comp = comp;
                        baseLandsatScenes.redraw();
                    }
                }
            };
            pickers.push(lsPicker);
        }

        // Uso do solo do MapBiomas como mapa base: só no lado direito da
        // comparação (no mapa principal ele é camada temática, por cima).
        if (opts.withMapbiomas && imagery.mapbiomas) {
            var mb = imagery.mapbiomas;
            var years = mb.products.cobertura.years;
            var baseMapbiomas = new MinZoomTileLayer(BLANK_TILE, {
                maxZoom: 19, maxNativeZoom: 15, minDataZoom: mb.min_zoom, year: '', pane: pane,
                attribution: 'MapBiomas'
            });
            baseMapbiomas.imageryInfo = { kind: 'mapbiomas', minZoom: mb.min_zoom };
            layers['MapBiomas – uso do solo'] = baseMapbiomas;
            pickers.push({
                layer: baseMapbiomas,
                template: mb.tile_url.replace('{product}', 'cobertura'),
                param: 'year',
                label: 'Ano (MapBiomas)',
                options: years.map(function (y) { return { value: String(y), text: String(y) }; })
            });
        }

        layers['OpenStreetMap'] = baseOSM;
        layers['Carto Light'] = baseCartoLight;
        layers['OpenTopoMap'] = baseTopo;

        return {
            layers: layers,
            defaultLayer: baseEsriSat,
            pickers: pickers,
            families: imageryFamilies(layers, imagery),
            references: [
                { layer: layers['MapBiomas – uso do solo'], label: 'Uso do solo', name: 'MapBiomas' },
                { layer: baseOSM, label: 'Ruas', name: 'OpenStreetMap' },
                { layer: baseCartoLight, label: 'Claro', name: 'Carto Light' },
                { layer: baseTopo, label: 'Topográfico', name: 'OpenTopoMap' }
            ].filter(function (r) { return r.layer; })
        };
    }

    /**
     * Imagens de satélite agrupadas por satélite (a "família"): o mesmo
     * satélite vindo de servidores ou épocas diferentes vira uma entrada só,
     * com as versões num seletor dentro dela. A 1ª versão é a mais recente e
     * a que abre ao escolher a família.
     *
     * Cada versão: `layer`, `label` (botão), `sub` (linha miúda do botão),
     * `name` (nome curto: arquivo baixado e detalhes) e `badge` (resolução,
     * quando difere da família).
     */
    function imageryFamilies(layers, imagery) {
        var c2 = imagery.cbers2b, ll = imagery.landsat_legacy;
        var provider = function (key) {
            var p = (imagery.providers || []).find(function (x) { return x.key === key; });
            return p ? layers[p.base_name] : null;
        };
        var families = [
            {
                key: 'google', name: 'Google', meta: 'Alta resolução · atual', badge: 'Alta res.',
                variants: [{ layer: layers['Satélite (Google)'], label: 'Atual', name: 'Google' }]
            },
            {
                key: 'esri', name: 'Esri World Imagery', meta: 'Alta resolução · histórico desde 2014', badge: 'Alta res.',
                variants: [
                    { layer: layers['Satélite (Esri)'], label: 'Atual', sub: 'mosaico mais recente', name: 'Esri' },
                    { layer: layers['Histórico (Esri Wayback)'], label: 'Histórico', sub: 'escolha a data', name: 'Esri Wayback' }
                ]
            },
            {
                key: 'planet', name: 'Planet', meta: 'Mosaicos da conta Planet', badge: '~5 m',
                variants: [{ layer: provider('planet'), label: 'Mosaicos', name: 'Planet' }]
            },
            {
                key: 'sentinel2', name: 'Sentinel-2', meta: 'ESA · mês a mês desde 2015', badge: '10 m',
                variants: [
                    { layer: layers['Sentinel-2 mês a mês (10 m)'], label: 'Mês a mês', sub: 'escolha mês e cena', name: 'Sentinel-2' },
                    { layer: provider('copernicus'), label: 'Copernicus', sub: 'camadas da conta', name: 'Copernicus' }
                ]
            },
            {
                key: 'landsat', name: 'Landsat', meta: 'USGS/NASA · desde 1984', badge: '30 m',
                variants: [
                    { layer: layers['Landsat cena a cena'], label: 'Cena a cena',
                      sub: (ll ? ll.first_year : 1984) + ' – hoje', name: 'Landsat' },
                    { layer: layers['Landsat 8/9 (2013–hoje)'], label: 'Mosaico', sub: 'temperatura · 2013+', name: 'Landsat 8-9 mosaico' }
                ]
            },
            {
                key: 'cbers', name: 'CBERS', meta: 'INPE · sino-brasileiro', badge: '2 m',
                variants: [
                    { layer: layers['CBERS-4A (2 m, INPE)'], label: 'CBERS-4A', sub: '2 m · recente', name: 'CBERS-4A', badge: '2 m' },
                    { layer: c2 && layers['CBERS-2B (2,7 m, ' + c2.years[0] + '–' + c2.years[1] + ')'],
                      label: 'CBERS-2B', sub: c2 ? '2,7 m · ' + c2.years[0] + '–' + c2.years[1] : '', name: 'CBERS-2B', badge: '2,7 m' }
                ]
            }
        ];
        return families.map(function (f) {
            f.variants = f.variants.filter(function (v) { return v.layer; });
            return f;
        }).filter(function (f) { return f.variants.length; });
    }

    // Ícone de satélite (contorno) dos cartões da aba Imagem.
    var SATELLITE_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M13 7 9 3 5 7l4 4"/><path d="m17 11 4 4-4 4-4-4"/>' +
        '<path d="m8 12 4 4 6-6-4-4Z"/><path d="m16 8 3-3"/><path d="M9 21a6 6 0 0 0-6-6"/></svg>';

    // Metros por pixel de um tile Web Mercator de 256 px no zoom e latitude dados.
    function metersPerPixel(zoom, lat) {
        return 156543.03392 * Math.cos(lat * Math.PI / 180) / Math.pow(2, zoom);
    }

    function formatMeters(m) {
        return m.toLocaleString('pt-BR', { maximumFractionDigits: m < 1 ? 2 : 1 }) + ' m';
    }

    function formatDistance(m) {
        return m < 1000 ? formatMeters(m) : (m / 1000).toLocaleString('pt-BR', { maximumFractionDigits: 1 }) + ' km';
    }

    /**
     * Atributos da imagem da Esri no ponto (sensor, data de captura,
     * resolução), do serviço de metadados de cada versão da World Imagery.
     * As camadas do serviço vão de 0 (1,9 cm, zoom 23) a 13 (150 m, zoom ≤ 10);
     * sem imagem naquele nível, tenta os dois mais grosseiros.
     */
    function queryEsriMetadata(metadataUrl, latlng, zoom) {
        var first = Math.max(0, Math.min(13, 23 - Math.round(zoom)));
        function attempt(layerId) {
            if (layerId > Math.min(13, first + 2)) return Promise.resolve(null);
            var params = pointQuery(latlng, { outFields: 'SRC_DATE2,SRC_RES,SRC_ACC,SRC_DESC,NICE_DESC' });
            return fetch(metadataUrl + '/' + layerId + '/query?' + params)
                .then(function (r) { return r.json(); })
                .then(function (json) {
                    var f = json.features && json.features[0];
                    return f ? f.attributes : attempt(layerId + 1);
                });
        }
        return attempt(first);
    }

    // Tilemap da Wayback: diz em que versão entrou o tile de um ponto.
    var WAYBACK_TILEMAP_URL = 'https://wayback.maptiles.arcgis.com/arcgis/rest/services/World_Imagery/MapServer/tilemap/';
    // Zoom em que se compara a foto do ponto. Abaixo de 12 o tile cobre uma
    // região grande e quase toda versão traz alguma foto nova nele; acima de
    // 17 as versões antigas não têm tile (a busca pararia na 1ª).
    var WAYBACK_LOCAL_ZOOM = [12, 17];
    // Limite de pedidos encadeados por ponto (costumam ser 10 a 20).
    var WAYBACK_MAX_STEPS = 60;

    // Tile (no zoom da comparação) que contém o ponto; `key` identifica o
    // ponto no cache da lista.
    function waybackTile(latlng, zoom) {
        var z = Math.max(WAYBACK_LOCAL_ZOOM[0], Math.min(WAYBACK_LOCAL_ZOOM[1], Math.round(zoom)));
        var n = Math.pow(2, z);
        var lat = latlng.lat * Math.PI / 180;
        var x = Math.floor((latlng.lng + 180) / 360 * n);
        var y = Math.floor((1 - Math.log(Math.tan(lat) + 1 / Math.cos(lat)) / Math.PI) / 2 * n);
        return { z: z, x: x, y: y, key: z + '/' + y + '/' + x };
    }

    function formatEpochBR(ms) {
        return new Date(ms).toLocaleDateString('pt-BR', { timeZone: 'UTC' });
    }

    /**
     * Versões da Wayback em que a foto do ponto mudou, como no app Wayback
     * da Esri. Parte da mais recente: o tilemap de uma versão diz em que
     * versão entrou o tile daquele ponto (`select`), e a busca pula direto
     * para a anterior a ela. Depois, a data da foto de cada uma (metadados)
     * junta as vizinhas que só reprocessaram a mesma foto.
     *
     * `releases`: todas as versões, da mais recente à mais antiga.
     * `stale()`: true quando o resultado não interessa mais (o mapa mudou).
     * Resolve em [{ release, from, capture }] (da mais recente à mais antiga):
     * `release` é a versão em que a foto entrou, `from` a data da versão
     * mais antiga do grupo e `capture` a data da foto (null se a Esri não
     * informa); ou null se a busca foi abandonada ou falhou.
     */
    function waybackLocalChanges(releases, latlng, zoom, stale) {
        var tile = waybackTile(latlng, zoom);
        var index = {};
        releases.forEach(function (r, i) { index[r.value] = i; });
        var changes = [], metas = [];

        // A data da foto de cada versão achada é pedida já, junto da busca.
        function capture(r) {
            if (!r.metadataUrl) return Promise.resolve(null);
            return queryEsriMetadata(r.metadataUrl, latlng, tile.z).catch(function () { return null; });
        }

        function step(i) {
            if (i >= releases.length || changes.length >= WAYBACK_MAX_STEPS || stale()) return Promise.resolve();
            return fetch(WAYBACK_TILEMAP_URL + releases[i].value + '/' + tile.z + '/' + tile.y + '/' + tile.x)
                .then(function (r) {
                    if (!r.ok) throw new Error('tilemap ' + r.status);
                    return r.json();
                })
                .then(function (j) {
                    // Sem tile: daqui para trás a Esri não tinha foto do ponto.
                    if (!j.data || !j.data[0]) return;
                    var k = j.select && j.select.length ? index[String(j.select[0])] : i;
                    if (k === undefined || k < i) k = i;
                    changes.push(releases[k]);
                    metas.push(capture(releases[k]));
                    return step(k + 1);
                });
        }

        return step(0).then(function () {
            if (stale() || !changes.length) return null;
            return Promise.all(metas).then(function (metas) {
                if (stale()) return null;
                var groups = [];
                changes.forEach(function (r, i) {
                    var a = metas[i];
                    var capture = a && a.SRC_DATE2 ? formatEpochBR(a.SRC_DATE2) : null;
                    var last = groups[groups.length - 1];
                    if (last && capture && last.capture === capture) {
                        last.from = r.date;
                        return;
                    }
                    groups.push({ release: r, from: r.date, capture: capture });
                });
                return groups;
            });
        }, function (err) {
            if (global.console) console.warn('[imagens] versões da Wayback no ponto', err);
            return null;
        });
    }

    /**
     * Cenas Landsat no ponto (todas as datas; algumas centenas). Servem para
     * os anos do seletor e para achar a cena visível: o mosaico usa a de
     * menor `Best` dentro do ano escolhido (ou de todas, sem ano).
     */
    function queryLandsatScenes(latlng) {
        var params = pointQuery(latlng, {
            where: 'Category = 1',
            outFields: 'AcquisitionDate,CloudCover,SensorName,Best',
            resultRecordCount: '2000'
        });
        return fetch(LANDSAT_URL + '/query?' + params)
            .then(function (r) { return r.json(); })
            .then(function (json) {
                return (json.features || []).map(function (f) { return f.attributes; });
            });
    }

    function sceneYear(scene) {
        return String(new Date(scene.AcquisitionDate).getUTCFullYear());
    }

    // A data da foto vem primeiro e em destaque: é ela que vale para laudo
    // e CAR. A da versão é só quando a Esri publicou o mosaico.
    function esriInfoLines(a, release, latest) {
        var lines = [];
        if (a.SRC_DATE2) lines.push({ text: 'Data da foto: ' + formatEpochBR(a.SRC_DATE2), strong: true });
        if (release) lines.push('Versão do mosaico: ' + formatDateBR(release.date) + (latest ? ' (a mais recente)' : ''));
        if (a.SRC_RES) lines.push('Resolução: ' + formatMeters(a.SRC_RES));
        var fonte = [a.SRC_DESC, a.NICE_DESC].filter(Boolean).join(' · ');
        if (fonte) lines.push('Fonte: ' + fonte);
        if (a.SRC_ACC) lines.push('Precisão posicional: ±' + formatMeters(a.SRC_ACC));
        return lines;
    }

    var LAYERS_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 3.5 8.5 4.5L12 12.5 3.5 8z"/><path d="m3.5 12.5 8.5 4.5 8.5-4.5M3.5 16.5 12 21l8.5-4.5"/></svg>';

    var PANEL_TABS = [
        { key: 'analise', label: 'Análise' },
        { key: 'imagem', label: 'Imagem' },
        { key: 'tematicas', label: 'Temáticas' }
    ];
    // Navegação livre (explorar.js): sem análise, a 1ª aba é a dos desenhos.
    var FREE_PANEL_TABS = [
        { key: 'lugares', label: 'Desenhos' },
        { key: 'imagem', label: 'Imagem' },
        { key: 'tematicas', label: 'Temáticas' }
    ];
    // Tocantins: onde a navegação livre abre na primeira vez.
    var FREE_BOUNDS = [[-13.50, -50.75], [-5.15, -45.65]];

    /**
     * Painel lateral do mapa (canto superior direito) que reúne, em abas, as
     * bases da análise, o mapa base/imagem de satélite e as camadas
     * temáticas. Fica dentro do mapa para continuar visível em tela cheia;
     * em mapas estreitos (celular) começa recolhido.
     *
     * `opts.tabs`/`opts.openLabel` montam outro painel com as mesmas
     * peças (o do lado direito da comparação).
     *
     * Devolve { section(aba), show(aba), open(aba), setOpen(bool),
     * setComparing(bool), setPosition(canto), remove() }.
     */
    function setupMapPanel(map, opts) {
        opts = opts || {};
        var panelTabs = opts.tabs || PANEL_TABS;
        var root, box, body, sections = {}, tabs = {};
        var control = L.control({ position: 'topright' });

        control.onAdd = function () {
            root = L.DomUtil.create('div', 'map-panel');

            var openBtn = L.DomUtil.create('button', 'map-panel-open', root);
            openBtn.type = 'button';
            openBtn.title = opts.openTitle || 'Mostrar bases, imagens e camadas';
            openBtn.innerHTML = LAYERS_ICON + '<span>' + (opts.openLabel || 'Camadas') + '</span>';
            openBtn.addEventListener('click', function () { setOpen(true); });

            box = L.DomUtil.create('div', 'map-panel-box', root);
            var head = L.DomUtil.create('div', 'map-panel-head', box);
            var tablist = L.DomUtil.create('div', 'map-panel-tabs', head);
            tablist.setAttribute('role', 'tablist');
            var closeBtn = L.DomUtil.create('button', 'map-panel-close', head);
            closeBtn.type = 'button';
            closeBtn.title = 'Recolher painel';
            closeBtn.setAttribute('aria-label', 'Recolher painel');
            closeBtn.textContent = '×';
            closeBtn.addEventListener('click', function () { setOpen(false); });

            body = L.DomUtil.create('div', 'map-panel-body', box);
            panelTabs.forEach(function (t) {
                var tab = L.DomUtil.create('button', 'map-panel-tab', tablist);
                tab.type = 'button';
                tab.id = 'map-panel-tab-' + t.key;
                tab.textContent = t.label;
                tab.setAttribute('role', 'tab');
                tab.addEventListener('click', function () { show(t.key); });
                var section = L.DomUtil.create('div', 'map-panel-section', body);
                section.setAttribute('role', 'tabpanel');
                section.setAttribute('aria-labelledby', tab.id);
                tabs[t.key] = tab;
                sections[t.key] = section;
            });

            L.DomEvent.disableClickPropagation(root);
            L.DomEvent.disableScrollPropagation(root);
            return root;
        };
        control.addTo(map);

        function show(key) {
            panelTabs.forEach(function (t) {
                var on = t.key === key;
                tabs[t.key].classList.toggle('is-active', on);
                tabs[t.key].setAttribute('aria-selected', String(on));
                sections[t.key].hidden = !on;
            });
            body.scrollTop = 0;
        }

        function setOpen(open) {
            root.classList.toggle('is-open', open);
        }

        // O painel rola por dentro em vez de passar da altura do mapa
        // (deixa espaço para a atribuição no rodapé). No canto esquerdo ele
        // fica abaixo dos botões de zoom/comparar, por isso conta o topo.
        function fit() {
            var top = root.getBoundingClientRect().top - map.getContainer().getBoundingClientRect().top;
            box.style.maxHeight = Math.max(180, map.getSize().y - Math.max(10, top) - 46) + 'px';
        }

        map.on('resize', fit);
        fit();
        show(panelTabs[0].key);
        setOpen(opts.open !== undefined ? opts.open : map.getSize().x >= 640);

        return {
            section: function (key) { return sections[key]; },
            show: show,
            open: function (key) {
                setOpen(true);
                if (key) show(key);
            },
            setOpen: setOpen,
            setComparing: function (on) { root.classList.toggle('is-comparing', on); },
            // Move o mesmo elemento de canto (control.setPosition rodaria o
            // onAdd de novo e perderia o conteúdo montado nas abas).
            setPosition: function (position) {
                map._controlCorners[position].appendChild(root);
                fit();
            },
            remove: function () {
                map.off('resize', fit);
                control.remove();
            },
            // Margem para o fitBounds não esconder a geometria atrás do painel aberto.
            fitPadding: function (base) {
                var covered = root.classList.contains('is-open') ? root.offsetWidth + 20 : 0;
                return { paddingTopLeft: [base, base], paddingBottomRight: [base + covered, base] };
            }
        };
    }

    /**
     * Escolha do mapa base no painel: um cartão por satélite (ver
     * imageryFamilies) e, embaixo, os mapas de referência em botões.
     * O cartão escolhido abre e mostra as versões daquele satélite (ex.:
     * Landsat 2013–hoje | 1984–2012) e o espaço (`slot`) onde entram os
     * seletores de data/cena e os detalhes da imagem.
     *
     * `onChange(camada, slot, nome)` é chamado com o mapa base inicial e a
     * cada troca. `opts.initial`: camada inicial (padrão: a do mapa);
     * `opts.swap(antiga, nova)`: troca as camadas no mapa (a comparação
     * troca por conta própria); `opts.compareLabel`: sufixo do título que só
     * aparece durante a comparação.
     */
    function setupBaseList(map, baseLayersInfo, mount, onChange, opts) {
        opts = opts || {};
        var swap = opts.swap || function (from, to) {
            if (from) map.removeLayer(from);
            map.addLayer(to);
        };
        var active = opts.initial || baseLayersInfo.defaultLayer;
        var cards = [], chips = [];
        var root = L.DomUtil.create('div', 'imagery-chooser', mount);

        var head = L.DomUtil.create('div', 'map-panel-heading', root);
        head.textContent = 'Imagens de satélite';
        if (opts.compareLabel) {
            L.DomUtil.create('span', 'map-panel-compare-only', head).textContent = ' · ' + opts.compareLabel;
        }

        var list = L.DomUtil.create('div', 'sat-list', root);
        (baseLayersInfo.families || []).forEach(function (fam) {
            fam.current = fam.variants.find(function (v) { return v.layer === active; }) || fam.variants[0];
            var card = L.DomUtil.create('div', 'sat-card sat-card--' + fam.key, list);
            var btn = L.DomUtil.create('button', 'sat-card-head', card);
            btn.type = 'button';
            btn.innerHTML = '<span class="sat-card-icon">' + SATELLITE_ICON + '</span>' +
                '<span class="sat-card-text"><span class="sat-card-name"></span><span class="sat-card-meta"></span></span>' +
                '<span class="sat-card-badge"></span>';
            btn.querySelector('.sat-card-name').textContent = fam.name;
            btn.querySelector('.sat-card-meta').textContent = fam.meta;
            var badge = btn.querySelector('.sat-card-badge');
            btn.addEventListener('click', function () { choose(fam.current.layer); });

            var body = L.DomUtil.create('div', 'sat-card-body', card);
            var variantBtns = [];
            if (fam.variants.length > 1) {
                var group = L.DomUtil.create('div', 'sat-variants', body);
                group.setAttribute('role', 'group');
                group.setAttribute('aria-label', 'Versão da imagem ' + fam.name);
                fam.variants.forEach(function (v) {
                    var vb = L.DomUtil.create('button', 'sat-variant', group);
                    vb.type = 'button';
                    L.DomUtil.create('span', 'sat-variant-label', vb).textContent = v.label;
                    if (v.sub) L.DomUtil.create('span', 'sat-variant-sub', vb).textContent = v.sub;
                    vb.addEventListener('click', function () { choose(v.layer); });
                    variantBtns.push({ el: vb, variant: v });
                });
            }
            var slot = L.DomUtil.create('div', 'sat-card-slot', body);
            cards.push({ family: fam, el: card, btn: btn, badge: badge, variants: variantBtns, slot: slot });
        });

        var refs = baseLayersInfo.references || [];
        var refSlot = null;
        if (refs.length) {
            L.DomUtil.create('div', 'map-panel-heading map-panel-heading--spaced', root).textContent = 'Mapas';
            var chipRow = L.DomUtil.create('div', 'ref-chips', root);
            refs.forEach(function (r) {
                var chip = L.DomUtil.create('button', 'ref-chip', chipRow);
                chip.type = 'button';
                chip.textContent = r.label;
                chip.title = r.name;
                chip.addEventListener('click', function () { choose(r.layer); });
                chips.push({ el: chip, ref: r });
            });
            // Detalhes do MapBiomas (ano), quando é o escolhido.
            refSlot = L.DomUtil.create('div', 'ref-slot', root);
        }

        function choose(layer) {
            if (!layer || layer === active) return;
            var previous = active;
            active = layer;
            swap(previous, layer);
            render();
            registrarEscolha(layer);
        }

        // Satélite (versão) ou mapa de referência escolhido pela pessoa.
        function registrarEscolha(layer) {
            var nome = '';
            cards.forEach(function (c) {
                var v = c.family.variants.find(function (x) { return x.layer === layer; });
                if (v) nome = v.name;
            });
            if (nome) return global.registrarUso('satelite', nome);
            chips.forEach(function (c) { if (c.ref.layer === layer) nome = c.ref.name; });
            if (nome) global.registrarUso('mapa_base', nome);
        }

        function render() {
            var slot = null, name = '';
            cards.forEach(function (c) {
                var v = c.family.variants.find(function (x) { return x.layer === active; });
                if (v) {
                    c.family.current = v;
                    slot = c.slot;
                    name = v.name;
                }
                c.el.classList.toggle('is-active', !!v);
                c.btn.setAttribute('aria-pressed', String(!!v));
                // Fechado, o selo é o do satélite; aberto, o da versão escolhida.
                c.badge.textContent = (v && v.badge) || c.family.badge;
                c.variants.forEach(function (b) {
                    var on = b.variant === c.family.current;
                    b.el.classList.toggle('is-active', on);
                    b.el.setAttribute('aria-pressed', String(on));
                });
            });
            chips.forEach(function (c) {
                var on = c.ref.layer === active;
                c.el.classList.toggle('is-active', on);
                c.el.setAttribute('aria-pressed', String(on));
                if (on) {
                    slot = refSlot;
                    name = c.ref.name;
                }
            });
            onChange(active, slot || refSlot || root, name);
        }

        render();
        return {
            element: root,
            choose: choose
        };
    }

    /**
     * Detalhes da imagem de satélite ativa, montados em `opts.mount` (no
     * painel lateral) e visíveis quando o mapa base tem `imageryInfo`:
     * seletor de mosaico/data (Planet, Wayback, CBERS...) e a resolução da
     * imagem no centro do mapa. A lista do seletor é buscada na primeira
     * ativação (ou ao abrir o mapa, nas fontes com `prefetch`).
     *
     * `opts.idSuffix` deixa os ids únicos quando há dois painéis
     * (comparação). Quem escolhe a imagem é setupBaseList, que põe este
     * painel dentro do cartão do satélite escolhido.
     *
     * Devolve { element, activate(camada), destroy() }: quem troca o mapa
     * base avisa o painel por `activate`.
     */
    function setupImageryPanel(map, baseLayersInfo, opts) {
        opts = opts || {};
        var suffix = opts.idSuffix || '';
        var pickers = baseLayersInfo.pickers;
        var wayback = pickers.find(function (p) { return p.param === 'release'; });
        var activeBase = opts.initial || baseLayersInfo.defaultLayer;
        var infoSeq = 0, infoTimer = null;

        var container, labelEl, selectEl, listHintEl, subLabelEl, subSelectEl, enhanceEl, enhanceInput, statusEl, infoEl;
        var periodLabelEl, periodRowEl, periodSelectEl, periodPrevBtn, periodNextBtn, periodFilled = null;
        var previewEl, previewImg, previewCaption, prepareBtn, prepareHint;
        // Galeria de cenas (ver buildGallery), montada junto com o painel.
        var galleryEl, galleryCount, galleryFilter, galleryGrid, zoomEl, zoomImg, zoomMarker, zoomCaption;
        var galleryKey = null, zoomTimer = null;
        var CLOUD_FILTERS = [{ max: 100, text: 'Todas' }, { max: 50, text: '≤50%' }, { max: 20, text: '≤20%' }];
        var THUMB_SIZE = '240x160', ZOOM_SIZE = '480x320';
        var current = null;

        (function build() {
            container = L.DomUtil.create('div', 'imagery-picker', opts.mount);
            // Período (mês do Sentinel-2), só nas fontes com `period`: vem
            // antes do seletor principal porque trocar refaz a lista dele.
            // As setas passam ao mês vizinho sem abrir a lista.
            periodLabelEl = L.DomUtil.create('label', 'imagery-picker-label', container);
            periodRowEl = L.DomUtil.create('div', 'imagery-picker-period', container);
            periodPrevBtn = L.DomUtil.create('button', 'imagery-picker-step', periodRowEl);
            periodPrevBtn.type = 'button';
            periodPrevBtn.textContent = '‹';
            periodSelectEl = L.DomUtil.create('select', 'imagery-picker-select', periodRowEl);
            periodSelectEl.id = 'imagery-picker-period' + suffix;
            periodLabelEl.setAttribute('for', periodSelectEl.id);
            periodNextBtn = L.DomUtil.create('button', 'imagery-picker-step', periodRowEl);
            periodNextBtn.type = 'button';
            periodNextBtn.textContent = '›';
            periodSelectEl.addEventListener('change', function () {
                if (current) setPeriod(current, periodSelectEl.value);
            });
            // A lista vai do mais recente ao mais antigo: "anterior" é o seguinte nela.
            periodPrevBtn.addEventListener('click', function () { stepPeriod(1); });
            periodNextBtn.addEventListener('click', function () { stepPeriod(-1); });
            labelEl = L.DomUtil.create('label', 'imagery-picker-label', container);
            selectEl = L.DomUtil.create('select', 'imagery-picker-select', container);
            // Nota sob a lista (Wayback: quantas versões têm foto nova no ponto).
            listHintEl = L.DomUtil.create('div', 'imagery-picker-hint', container);
            listHintEl.style.display = 'none';
            buildGallery();
            // Segundo seletor (ex.: ano do Landsat), só nas fontes com `secondary`.
            subLabelEl = L.DomUtil.create('label', 'imagery-picker-label', container);
            subSelectEl = L.DomUtil.create('select', 'imagery-picker-select', container);
            // "Melhorar imagem", só nas fontes com `enhance`.
            enhanceEl = L.DomUtil.create('label', 'imagery-picker-enhance', container);
            enhanceEl.title = ENHANCE_HINT;
            enhanceInput = L.DomUtil.create('input', '', enhanceEl);
            enhanceInput.type = 'checkbox';
            L.DomUtil.create('span', '', enhanceEl).textContent = 'Melhorar imagem';
            // Fontes preparadas no servidor sob demanda (CBERS-2B): miniatura
            // da cena escolhida e o botão que dispara o preparo.
            previewEl = L.DomUtil.create('figure', 'imagery-picker-preview', container);
            previewImg = L.DomUtil.create('img', '', previewEl);
            previewImg.alt = '';
            previewImg.loading = 'lazy';
            previewCaption = L.DomUtil.create('figcaption', '', previewEl);
            prepareBtn = L.DomUtil.create('button', 'imagery-picker-button', container);
            prepareBtn.type = 'button';
            prepareHint = L.DomUtil.create('div', 'imagery-picker-hint', container);
            statusEl = L.DomUtil.create('div', 'imagery-picker-status', container);
            infoEl = L.DomUtil.create('div', 'imagery-picker-info', container);
            selectEl.id = 'imagery-picker-select' + suffix;
            labelEl.setAttribute('for', selectEl.id);
            subSelectEl.id = 'imagery-picker-sub' + suffix;
            subLabelEl.setAttribute('for', subSelectEl.id);
            container.style.display = 'none';
            L.DomEvent.disableClickPropagation(container);
            L.DomEvent.disableScrollPropagation(container);
            selectEl.addEventListener('change', function () {
                if (current) apply(current, selectEl.value);
                markGallery(current, true);
            });
            subSelectEl.addEventListener('change', function () {
                if (!current || !current.secondary) return;
                current.secondary.selected = subSelectEl.value;
                current.secondary.onSelect(subSelectEl.value);
                refreshInfo();
            });
            enhanceInput.addEventListener('change', function () {
                if (current && current.enhance) setEnhanced(current, enhanceInput.checked);
            });
            prepareBtn.addEventListener('click', function () {
                if (!current || !current.prepare || current.preparing) return;
                prepareAndShow(current, current.selected, selectedOption(current) || {});
            });
        })();

        function selectedOption(picker) {
            if (!picker || !picker.options) return null;
            return picker.options.find(function (o) { return o.value === picker.selected; }) || null;
        }

        // ------------------------------------------------------------------
        // Galeria de cenas (fontes com `gallery`): uma miniatura por cena,
        // para ver nuvem e fumaça antes de escolher. Sentinel-2 e Landsat
        // mostram a área do mapa (o navegador pede o recorte direto ao
        // Planetary Computer, ver PC_PREVIEW_URL em imagery_service.py); o
        // CBERS, a miniatura da cena inteira do INPE com o ponto marcado.
        // O seletor fica escondido (só para leitores de tela) e em sincronia.
        // ------------------------------------------------------------------
        function buildGallery() {
            galleryEl = L.DomUtil.create('div', 'scene-gallery', container);
            var head = L.DomUtil.create('div', 'scene-gallery-head', galleryEl);
            galleryCount = L.DomUtil.create('span', 'scene-gallery-count', head);
            galleryFilter = L.DomUtil.create('div', 'scene-filter', head);
            galleryFilter.setAttribute('role', 'group');
            galleryFilter.setAttribute('aria-label', 'Filtrar pelas nuvens na cena');
            L.DomUtil.create('span', 'scene-filter-label', galleryFilter).textContent = 'Nuvens';
            CLOUD_FILTERS.forEach(function (f) {
                var b = L.DomUtil.create('button', 'scene-filter-btn', galleryFilter);
                b.type = 'button';
                b.textContent = f.text;
                b.dataset.max = f.max;
                b.title = f.max >= 100 ? 'Mostrar todas as cenas' : 'Só cenas com até ' + f.max + '% de nuvens';
                b.addEventListener('click', function () {
                    if (!current) return;
                    current.cloudMax = f.max;
                    fillGallery(current);
                });
            });
            galleryGrid = L.DomUtil.create('div', 'scene-grid', galleryEl);
            galleryGrid.addEventListener('scroll', hideZoom, { passive: true });
            galleryEl.style.display = 'none';

            // Prévia ampliada ao passar o mouse, ao lado do painel. Fica no
            // mapa (posição fixa) para continuar visível em tela cheia.
            zoomEl = L.DomUtil.create('figure', 'scene-zoom', map.getContainer());
            var zoomFrame = L.DomUtil.create('div', 'scene-zoom-frame', zoomEl);
            zoomImg = L.DomUtil.create('img', '', zoomFrame);
            zoomImg.alt = '';
            zoomMarker = L.DomUtil.create('span', 'scene-marker', zoomFrame);
            zoomCaption = L.DomUtil.create('figcaption', '', zoomEl);
            zoomEl.hidden = true;
        }

        // Retângulo (lon/lat) das prévias: a largura do mapa na hora da
        // lista (entre 2 e 30 km), na proporção 3:2 das miniaturas.
        function previewBox(center) {
            var b = map.getBounds();
            var widthKm = Math.min(30, Math.max(2, b.getSouthWest().distanceTo(b.getSouthEast()) / 1000));
            var halfLon = widthKm / 2 / (111.32 * Math.cos(center.lat * Math.PI / 180));
            var halfLat = widthKm / 3 / 110.57;
            return [center.lng - halfLon, center.lat - halfLat, center.lng + halfLon, center.lat + halfLat]
                .map(function (v) { return v.toFixed(4); }).join(',');
        }

        function previewSrc(picker, opt, big) {
            if (opt.preview && picker.previewBox) {
                return opt.preview.replace('{bbox}', picker.previewBox).replace('{size}', big ? ZOOM_SIZE : THUMB_SIZE);
            }
            return opt.thumbnail || '';
        }

        // Onde fica o centro do mapa na miniatura (% de largura/altura):
        // no meio do recorte, ou pela extensão da cena inteira (aproximado).
        function markerPos(picker, opt) {
            if (opt.preview) return [50, 50];
            var c = picker.listCenter, b = opt.bbox;
            if (!c || !b || b[2] <= b[0] || b[3] <= b[1]) return null;
            var x = (c.lng - b[0]) / (b[2] - b[0]) * 100, y = (b[3] - c.lat) / (b[3] - b[1]) * 100;
            return [Math.min(100, Math.max(0, x)), Math.min(100, Math.max(0, y))];
        }

        function cloudLevel(cloud) {
            return cloud <= 20 ? 'low' : cloud <= 50 ? 'mid' : 'high';
        }

        function fillGallery(picker) {
            var on = !!(picker && picker.gallery && picker.options && picker.options.length);
            galleryEl.style.display = on ? '' : 'none';
            selectEl.classList.toggle('is-sr-only', on);
            if (!on) { galleryKey = null; hideZoom(); return; }
            var max = picker.cloudMax || 100;
            var key = [picker.options, max, picker.previewBox, picker.optionsVersion || 0];
            var same = galleryKey && galleryKey.length === key.length && galleryKey.every(function (k, i) { return k === key[i]; });
            if (!same) {
                galleryKey = key;
                renderGallery(picker, max);
            }
            markGallery(picker, !same);
        }

        function renderGallery(picker, max) {
            hideZoom();
            galleryGrid.innerHTML = '';
            var whole = !picker.options.some(function (o) { return o.preview; });
            galleryGrid.classList.toggle('scene-grid--whole', whole);
            var withCloud = picker.options.some(function (o) { return typeof o.cloud === 'number'; });
            galleryFilter.style.display = withCloud ? '' : 'none';
            [].forEach.call(galleryFilter.querySelectorAll('.scene-filter-btn'), function (b) {
                var on = +b.dataset.max === max;
                b.classList.toggle('is-active', on);
                b.setAttribute('aria-pressed', String(on));
            });

            var shown = 0;
            picker.options.forEach(function (opt) {
                var hasCloud = typeof opt.cloud === 'number';
                if (hasCloud && opt.cloud > max && opt.value !== picker.selected) return;
                shown++;
                var cell = L.DomUtil.create('button', 'scene-cell', galleryGrid);
                cell.type = 'button';
                cell.dataset.value = opt.value;
                cell.setAttribute('aria-label', (opt.sceneText || opt.text) + (hasCloud ? ' · ' + opt.cloud + '% de nuvens na cena' : ''));
                var frame = L.DomUtil.create('span', 'scene-thumb', cell);
                var src = previewSrc(picker, opt, false);
                if (src) {
                    var img = L.DomUtil.create('img', '', frame);
                    img.alt = '';
                    img.loading = 'lazy';
                    img.decoding = 'async';
                    img.addEventListener('load', function () { frame.classList.add('is-loaded'); });
                    img.addEventListener('error', function () { frame.classList.add('is-error'); });
                    img.src = src;
                } else {
                    frame.classList.add('is-error');
                }
                var pos = markerPos(picker, opt);
                if (pos) {
                    var mk = L.DomUtil.create('span', 'scene-marker', frame);
                    mk.style.left = pos[0] + '%';
                    mk.style.top = pos[1] + '%';
                }
                if (hasCloud) {
                    var cl = L.DomUtil.create('span', 'scene-cloud scene-cloud--' + cloudLevel(opt.cloud), frame);
                    cl.textContent = opt.cloud + '%';
                }
                if (opt.ready) L.DomUtil.create('span', 'scene-ready', frame).textContent = 'baixada';
                L.DomUtil.create('span', 'scene-caption', cell).textContent = opt.short || opt.text;
                // A troca passa pelo seletor (escondido): o mesmo caminho da
                // lista, e o cartão de download ouve o 'change' dele.
                cell.addEventListener('click', function () {
                    if (current !== picker || picker.selected === opt.value) return;
                    hideZoom();
                    selectEl.value = opt.value;
                    selectEl.dispatchEvent(new Event('change', { bubbles: true }));
                });
                cell.addEventListener('mouseenter', function () { showZoom(cell, picker, opt); });
                cell.addEventListener('mouseleave', hideZoom);
                cell.addEventListener('focus', function () { showZoom(cell, picker, opt); });
                cell.addEventListener('blur', hideZoom);
            });
            var total = picker.options.length;
            galleryCount.textContent = (shown === total ? total : shown + ' de ' + total) + (total === 1 ? ' cena' : ' cenas');
        }

        // Destaca a cena escolhida (e a traz para a vista, se `scroll`).
        function markGallery(picker, scroll) {
            if (!picker || !picker.gallery || galleryEl.style.display === 'none') return;
            var active = null;
            [].forEach.call(galleryGrid.children, function (cell) {
                var on = cell.dataset.value === picker.selected;
                cell.classList.toggle('is-active', on);
                cell.setAttribute('aria-pressed', String(on));
                if (on) active = cell;
            });
            if (scroll && active) {
                var top = active.offsetTop - galleryGrid.offsetTop;
                if (top < galleryGrid.scrollTop || top + active.offsetHeight > galleryGrid.scrollTop + galleryGrid.clientHeight) {
                    galleryGrid.scrollTop = Math.max(0, top - 8);
                }
            }
        }

        function showZoom(cell, picker, opt) {
            clearTimeout(zoomTimer);
            // Só com mouse (no toque, o toque já escolhe a cena).
            if (!global.matchMedia || !global.matchMedia('(hover: hover)').matches) return;
            var src = previewSrc(picker, opt, true);
            if (!src) return;
            var whole = !opt.preview;
            var w = 360, h = whole ? 360 : 240;
            var box = (container.closest && container.closest('.map-panel-box')) || container;
            var r = box.getBoundingClientRect(), c = cell.getBoundingClientRect();
            var left = r.left - w - 14;
            if (left < 8) {
                left = r.right + 14;
                if (left + w > global.innerWidth - 8) return;
            }
            var top = Math.min(Math.max(8, c.top + c.height / 2 - h / 2 - 20), global.innerHeight - h - 70);
            zoomEl.classList.toggle('is-whole', whole);
            if (zoomImg.getAttribute('src') !== src) {
                zoomEl.classList.remove('is-loaded');
                zoomImg.onload = function () { zoomEl.classList.add('is-loaded'); };
                zoomImg.src = src;
            }
            var pos = markerPos(picker, opt);
            zoomMarker.style.display = pos ? '' : 'none';
            if (pos) {
                zoomMarker.style.left = pos[0] + '%';
                zoomMarker.style.top = pos[1] + '%';
            }
            var lines = [opt.sceneText || opt.text];
            if (typeof opt.cloud === 'number') lines.push(opt.cloud + '% de nuvens na cena inteira');
            lines.push(whole ? 'Cena inteira · o ponto marca o centro do mapa (posição aproximada)'
                : 'Área do mapa, em cor natural · clique para usar esta cena');
            zoomCaption.innerHTML = '';
            lines.forEach(function (t, i) {
                L.DomUtil.create(i ? 'span' : 'strong', '', zoomCaption).textContent = t;
            });
            zoomEl.style.left = left + 'px';
            zoomEl.style.top = top + 'px';
            zoomEl.style.width = w + 'px';
            zoomEl.hidden = false;
        }

        function hideZoom() {
            clearTimeout(zoomTimer);
            zoomTimer = setTimeout(function () { if (zoomEl) zoomEl.hidden = true; }, 60);
        }

        // Zoom nativo da opção, ou o do realce (Landsat: 17) com ele ligado.
        function nativeZoom(picker, opt) {
            return picker.enhanced && picker.enhance.maxZoom ? picker.enhance.maxZoom : opt.maxZoom;
        }

        function showLayerOption(picker, value, opt) {
            picker.layer.options[picker.param] = value;
            picker.layer.options.maxNativeZoom = nativeZoom(picker, opt);
            // setUrl não redesenha quando a URL-modelo é a mesma; aqui só
            // muda o parâmetro ({layer}/{release}), então o redraw é explícito.
            picker.layer.setUrl(picker.template, true);
            picker.layer.redraw();
        }

        function apply(picker, value) {
            var opt = picker.options.find(function (o) { return o.value === value; }) || {};
            picker.selected = value;
            if (picker.prepare && picker.prepared !== value) {
                if (opt.ready || !picker.prepareOnDemand) {
                    prepareAndShow(picker, value, opt);
                } else {
                    // Espera o botão "Baixar e corrigir": a camada fica vazia e
                    // a miniatura mostra a cena (nuvem?) antes do download.
                    picker.prepareSeq = (picker.prepareSeq || 0) + 1;
                    picker.preparing = false;
                    picker.prepared = null;
                    picker.info = null;
                    picker.status = '';
                    picker.layer.setUrl(BLANK_TILE);
                    if (current === picker) setStatus('');
                }
                if (current === picker) fillPrepare(picker);
            } else if (picker.onSelect) {
                picker.onSelect(value);
            } else {
                showLayerOption(picker, value, opt);
            }
            refreshInfo();
        }

        // Fontes que o servidor precisa preparar antes dos tiles (CBERS-2B):
        // a camada fica vazia até `prepare` responder; numa troca de cena no
        // meio do caminho, só vale a resposta da última.
        function prepareAndShow(picker, value, opt) {
            var seq = picker.prepareSeq = (picker.prepareSeq || 0) + 1;
            picker.preparing = true;
            picker.prepared = null;
            picker.info = null;
            picker.status = picker.preparingText;
            picker.layer.setUrl(BLANK_TILE);
            if (current === picker) {
                setStatus(picker.status);
                fillPrepare(picker);
            }
            // Etapa do servidor ("Baixando… 35 de 56 MB") enquanto espera.
            var poll = picker.progress && setInterval(function () {
                picker.progress(value).then(function (step) {
                    if (seq !== picker.prepareSeq || !picker.preparing || !step) return;
                    picker.status = step;
                    if (current === picker) setStatus(step);
                }, function () {});
            }, 1500);
            function finish() {
                clearInterval(poll);
                picker.preparing = false;
                if (current === picker) fillPrepare(picker);
            }
            picker.prepare(value).then(function (info) {
                if (seq !== picker.prepareSeq) return;
                picker.prepared = value;
                picker.info = info;
                picker.status = '';
                finish();
                // Na próxima vez abre direto (e a lista diz que já está baixada).
                if (!opt.ready && opt.text) {
                    opt.ready = true;
                    opt.text += ' · já baixada';
                    picker.optionsVersion = (picker.optionsVersion || 0) + 1;
                    if (current === picker) {
                        fillSelect(picker);
                        fillGallery(picker);
                    }
                }
                if (picker.onPrepared) picker.onPrepared(info);
                if (current === picker) {
                    setStatus('');
                    fillSecondary(picker);
                }
                showLayerOption(picker, value, opt);
            }, function (err) {
                if (seq !== picker.prepareSeq) return;
                finish();
                picker.status = err.message;
                if (current === picker) setStatus(picker.status);
            }).then(refreshInfo);
        }

        // Miniatura da cena escolhida e o botão de preparo (só nas fontes com
        // `prepareOnDemand`, enquanto a cena não está pronta).
        function fillPrepare(picker) {
            var opt = picker && picker.prepareOnDemand ? selectedOption(picker) : null;
            // Com a galeria, a miniatura já aparece nela.
            var showPreview = !!(opt && opt.thumbnail && !picker.gallery);
            previewEl.style.display = showPreview ? '' : 'none';
            if (showPreview) {
                if (previewImg.src !== opt.thumbnail) previewImg.src = opt.thumbnail;
                previewCaption.textContent = picker.previewCaption;
            }
            var waiting = !!opt && picker.prepared !== picker.selected && !picker.preparing;
            prepareBtn.style.display = waiting ? '' : 'none';
            prepareHint.style.display = waiting ? '' : 'none';
            if (waiting) {
                prepareBtn.textContent = picker.prepareLabel;
                prepareHint.textContent = picker.prepareHint;
            }
        }

        function setEnhanced(picker, on) {
            picker.enhanced = on;
            picker.layer.options.realce = on ? '1' : '0';
            picker.layer.options.maxNativeZoom = nativeZoom(picker, selectedOption(picker) || {});
            picker.layer.redraw();
            refreshInfo();
        }

        function fillEnhance(picker) {
            enhanceEl.style.display = picker && picker.enhance ? '' : 'none';
            enhanceInput.checked = !!(picker && picker.enhanced);
        }

        function setInfo(lines) {
            // Com realce, avisa antes da linha do zoom o que foi feito na imagem.
            if (current && current.enhanced && lines.length) {
                lines = lines.slice(0, -1).concat('Realce ligado: contraste, interpolação e nitidez (sem criar detalhes).', lines.slice(-1));
            }
            infoEl.innerHTML = '';
            // Linha em destaque: { text, strong: true } (data da foto da Esri).
            lines.forEach(function (text, i) {
                var line = document.createElement('div');
                line.textContent = typeof text === 'object' ? text.text : text;
                if (i === lines.length - 1) line.className = 'imagery-picker-zoom';
                else if (text.strong) line.className = 'imagery-picker-highlight';
                infoEl.appendChild(line);
            });
        }

        // Última linha do painel: quanto vale 1 px da tela agora, e se o
        // zoom já passou da resolução da imagem (pixels ampliados).
        function zoomLine(resolution) {
            var px = metersPerPixel(map.getZoom(), map.getCenter().lat);
            var text = 'Zoom atual: 1 px ≈ ' + formatMeters(px);
            if (resolution && px < resolution / 2) text += ' (ampliado além da resolução)';
            return text;
        }

        function refreshInfo() {
            clearTimeout(infoTimer);
            infoTimer = setTimeout(renderInfo, 400);
        }

        // CBERS-2B: resolução conforme a composição e, da cena preparada, o
        // resultado da correção de posição (é o que diz se dá para sobrepor
        // o CAR) e por que não há cor, quando for o caso.
        function cbers2bInfoLines(picker, info) {
            var scene = selectedOption(picker);
            var details = picker.prepared === picker.selected ? picker.info : null;
            var pan = picker.secondary.selected === 'pan';
            var lines = ['Resolução: 2,7 m' + (pan ? ' (pancromática)' : ' (detalhe do HRC; cor do CCD de 20 m da mesma passagem)')];
            if (scene) {
                lines.push('Cena: ' + formatDateBR(scene.date) + ' · CBERS-2B (câmera HRC)');
            } else if (picker.options && !picker.options.length) {
                lines.push('Nenhuma cena CBERS-2B HRC (' + info.years[0] + '–' + info.years[1] + ') cobre este ponto.');
            }
            if (details) {
                var reg = details.registration;
                if (reg.ok) {
                    lines.push('Posição corrigida pelo ' + reg.reference.platform.replace('landsat-', 'Landsat ') + ' de ' +
                        formatDateBR(reg.reference.date) + ': estava ' + formatDistance(reg.shift_m) +
                        ' fora do lugar; erro restante ≈ ' + formatMeters(reg.residual_m) + '.');
                } else {
                    lines.push('⚠ Posição não corrigida: ' + reg.reason + ' A imagem pode estar até ~3 km fora do lugar; não use para sobrepor o CAR.');
                }
                if (!details.fusion) lines.push('Só em preto e branco: ' + details.fusion_note);
            }
            lines.push('Fonte: INPE – Brazil Data Cube (nível 2)');
            if (map.getZoom() < info.minZoom) lines.push('Aproxime o mapa (zoom ' + info.minZoom + '+) para ver a imagem.');
            return lines.concat(zoomLine(2.7));
        }

        function renderInfo() {
            var info = activeBase && activeBase.imageryInfo;
            if (!info) return;
            var seq = ++infoSeq;

            if (info.kind === 'google') {
                setInfo([info.text, zoomLine()]);
                return;
            }

            if (info.kind === 'provider') {
                var mosaic = selectedOption(current);
                if (!mosaic) { setInfo([]); return; }
                if (mosaic.maxZoom === undefined || mosaic.maxZoom === null) {
                    setInfo([info.resolutionHint || 'Resolução não informada pelo serviço.', zoomLine()]);
                    return;
                }
                var res = metersPerPixel(mosaic.maxZoom, map.getCenter().lat);
                setInfo(['Resolução: ~' + formatMeters(res) + ' (pixel do mosaico)', zoomLine(res)]);
                return;
            }

            // Lista de cenas que depende do lugar (CBERS, Landsat 5/7): vale
            // para onde foi pedida; longe dali (o usuário arrastou o mapa),
            // busca de novo.
            if (current && current.followsCenter && current.listCenter && !current.loading &&
                    map.getCenter().distanceTo(current.listCenter) > 20000) {
                current.options = null;
                show(current);
            }

            if (info.kind === 'cbers') {
                var cbers = current;
                var scene = selectedOption(cbers);
                var cbersLines = ['Resolução: 2 m'];
                if (scene) {
                    cbersLines.push('Cena: ' + scene.text);
                } else if (cbers.options && !cbers.options.length) {
                    cbersLines.push('Nenhuma cena CBERS-4A cobre este ponto.');
                }
                cbersLines.push('Satélite: CBERS-4A (câmera WPM)', 'Fonte: INPE – Brazil Data Cube');
                if (map.getZoom() < info.minZoom) cbersLines.push('Aproxime o mapa (zoom ' + info.minZoom + '+) para ver a imagem.');
                setInfo(cbersLines.concat(zoomLine(2)));
                return;
            }

            if (info.kind === 'cbers2b') {
                setInfo(cbers2bInfoLines(current, info));
                return;
            }

            if (info.kind === 'landsat_legacy') {
                var legacy = current;
                var legacyScene = selectedOption(legacy);
                var legacyLines = ['Resolução: 30 m'];
                if (legacyScene) {
                    legacyLines.push('Cena: ' + legacyScene.sceneText, 'Nuvens na cena: ' + legacyScene.cloud + '%');
                    if (/com faixas/.test(legacyScene.sceneText)) legacyLines.push('Landsat 7 após 2003: faixas sem imagem (falha do SLC).');
                } else if (legacy.options && !legacy.options.length) {
                    legacyLines.push('Nenhuma cena Landsat de ' + (legacy.period.selected || 'este ano') + ' neste ponto.');
                }
                legacyLines.push('Fonte: Landsat Collection 2 (USGS/NASA) – Microsoft Planetary Computer');
                setInfo(legacyLines.concat(zoomLine(30)));
                return;
            }

            if (info.kind === 'sentinel2_scenes') {
                var s2Scene = selectedOption(current);
                var s2Comp = current.secondary.options.find(function (o) { return o.value === current.secondary.selected; }) || {};
                var s2Res = s2Comp.res || 10;
                var s2Lines = ['Resolução: ' + formatMeters(s2Res) + (s2Res > 10 ? ' (bandas SWIR)' : '')];
                if (s2Scene) {
                    s2Lines.push('Cena: ' + s2Scene.sceneText + ' · quadro ' + s2Scene.tile, 'Nuvens na cena: ' + s2Scene.cloud + '%');
                    if (s2Scene.nodata >= 5) {
                        s2Lines.push('Cena parcial: ' + s2Scene.nodata + '% do quadro sem imagem (borda da faixa do satélite).');
                    }
                    if (s2Comp.value === 'ndvi') s2Lines.push('Escala: vermelho (sem vegetação) → verde (vegetação densa)');
                }
                s2Lines.push('Fonte: Copernicus Sentinel-2 L2A (ESA) – Microsoft Planetary Computer');
                setInfo(s2Lines.concat(zoomLine(s2Res)));
                return;
            }

            if (info.kind === 'mapbiomas') {
                var mbLines =['Resolução: 30 m', 'Ano: ' + (current && current.selected || ''), 'Fonte: MapBiomas Coleção 11'];
                if (map.getZoom() < info.minZoom) mbLines.push('Aproxime o mapa (zoom ' + info.minZoom + '+) para ver o mapa.');
                mbLines.push('Legenda: em "Camadas temáticas".');
                setInfo(mbLines.concat(zoomLine(30)));
                return;
            }

            if (info.kind === 'landsat') {
                var landsat = current;
                var comp = selectedOption(landsat) || {};
                var year = landsat.secondary.selected;
                var thermal = comp.value === LANDSAT_THERMAL;
                var resText = 'Resolução: ' + formatMeters(comp.res) + (thermal ? ' (banda térmica)' : '');
                setInfo([resText, 'Consultando cena…', zoomLine(comp.res)]);
                queryLandsatScenes(map.getCenter())
                    .then(function (scenes) {
                        if (seq !== infoSeq) return;
                        updateLandsatYears(landsat, scenes);
                        var pool = year ? scenes.filter(function (s) { return sceneYear(s) === year; }) : scenes;
                        var scene = pool.reduce(function (best, s) { return (!best || s.Best < best.Best) ? s : best; }, null);
                        var lines = [resText];
                        if (scene) {
                            var sensor = (scene.SensorName || '').replace(/-/g, ' ');
                            lines.push('Cena: ' + new Date(scene.AcquisitionDate).toLocaleDateString('pt-BR', { timeZone: 'UTC' }));
                            lines.push('Satélite: ' + sensor);
                            // GLS antigo traz -0,01 quando a cobertura não foi medida.
                            if (scene.CloudCover >= 0) lines.push('Nuvens na cena: ' + Math.round(scene.CloudCover * 100) + '%');
                            if (thermal && !/landsat [89]/i.test(sensor)) {
                                lines.push('Temperatura só existe no Landsat 8/9 (2013+).');
                            } else if (thermal) {
                                lines.push('Escala: ' + THERMAL_MIN + ' °C (azul) → ' + THERMAL_MAX + ' °C (vermelho)');
                            }
                        } else {
                            lines.push(year ? 'Sem cena de ' + year + ' neste ponto.' : 'Sem cena para este ponto.');
                        }
                        lines.push('Fonte: Landsat (USGS/NASA)');
                        setInfo(lines.concat(zoomLine(comp.res)));
                    })
                    .catch(function () {
                        if (seq === infoSeq) setInfo([resText, 'Catálogo do Landsat indisponível.', zoomLine(comp.res)]);
                    });
                return;
            }

            // Esri: a imagem atual é a da versão mais recente da Wayback.
            var releases = wayback && wayback.releases;
            // Só duas camadas chegam aqui: a Esri atual (sem seletor) e a Wayback.
            var latest = !wayback || current !== wayback;
            var release = latest ? (releases && releases[0]) : waybackRelease(wayback, wayback.selected);
            if (!latest && releases) localizeWayback(wayback);
            if (!release || !release.metadataUrl) {
                // Lista de datas ainda chegando: load() chama refreshInfo depois.
                setInfo(releases ? ['Resolução não disponível.', zoomLine()] : ['Consultando resolução…', zoomLine()]);
                return;
            }
            setInfo(['Consultando resolução…', zoomLine()]);
            queryEsriMetadata(release.metadataUrl, map.getCenter(), map.getZoom())
                .then(function (a) {
                    if (seq !== infoSeq) return;
                    setInfo(a ? esriInfoLines(a, release, latest || release === releases[0]).concat(zoomLine(a.SRC_RES))
                        : ['Sem metadados para este ponto.', zoomLine()]);
                })
                .catch(function () {
                    if (seq === infoSeq) setInfo(['Metadados da Esri indisponíveis.', zoomLine()]);
                });
        }

        // ------------------------------------------------------------------
        // Wayback: a lista mostra só as versões em que a foto do centro do
        // mapa mudou (waybackLocalChanges), com a data da foto na frente. A
        // versão escolhida não muda quando a lista se refaz: em outro ponto
        // da tela ela pode ter foto diferente da versão que a representa.
        // ------------------------------------------------------------------
        function waybackRelease(picker, value) {
            return (picker.releases || []).find(function (r) { return r.value === value; }) || null;
        }

        function localizeWayback(picker) {
            var tile = waybackTile(map.getCenter(), map.getZoom());
            if (picker.localKey === tile.key) return;
            picker.localKey = tile.key;
            picker.localCache = picker.localCache || {};
            if (tile.key in picker.localCache) {
                setWaybackGroups(picker, picker.localCache[tile.key]);
                return;
            }
            var seq = picker.localSeq = (picker.localSeq || 0) + 1;
            picker.status = 'Buscando as fotos deste ponto…';
            if (current === picker) setStatus(picker.status);
            waybackLocalChanges(picker.releases, map.getCenter(), map.getZoom(), function () {
                return seq !== picker.localSeq || picker.localKey !== tile.key;
            }).then(function (groups) {
                if (seq !== picker.localSeq || picker.localKey !== tile.key) return;
                // Falhou: fica a lista completa (e tenta de novo ao voltar aqui).
                if (groups) picker.localCache[tile.key] = groups;
                picker.status = '';
                setWaybackGroups(picker, groups);
            });
        }

        function setWaybackGroups(picker, groups) {
            picker.groups = groups;
            picker.options = waybackOptions(picker);
            if (current !== picker) return;
            fillSelect(picker);
            fillListHint(picker);
            setStatus(picker.status);
        }

        // Uma opção por foto. A do grupo que contém a versão escolhida leva o
        // valor e a data dela, para o seletor continuar mostrando a escolha.
        function waybackOptions(picker) {
            var groups = picker.groups;
            if (!groups || !groups.length) return picker.releases;
            var chosen = waybackRelease(picker, picker.selected);
            var holder = chosen && groups.find(function (g) { return g.from <= chosen.date; });
            var options = groups.map(function (g) {
                var r = g === holder ? chosen : g.release;
                var version = formatDateBR(r.date);
                return {
                    value: r.value,
                    text: g.capture ? 'Imagem de ' + g.capture + ' (versão de ' + version + ')'
                        : 'Versão de ' + version + ' (data da foto não informada)',
                    date: r.date,
                    metadataUrl: r.metadataUrl
                };
            });
            if (chosen && !holder) {
                options.push({ value: chosen.value, text: 'Versão de ' + formatDateBR(chosen.date) + ' (sem foto deste ponto)',
                    date: chosen.date, metadataUrl: chosen.metadataUrl });
            }
            return options;
        }

        function fillListHint(picker) {
            var groups = picker && picker.groups;
            var on = !!(groups && groups.length && picker.releases);
            listHintEl.style.display = on ? '' : 'none';
            if (!on) return;
            listHintEl.textContent = (groups.length === 1 ? '1 foto' : groups.length + ' fotos diferentes') +
                ' neste ponto, em ' + picker.releases.length + ' versões do mosaico. A lista acompanha o centro do mapa.';
        }

        // Anos com cena no centro do mapa, do mais recente ao mais antigo. O
        // ano escolhido continua na lista mesmo se não houver cena aqui.
        function updateLandsatYears(picker, scenes) {
            var counts = {};
            scenes.forEach(function (s) { var y = sceneYear(s); counts[y] = (counts[y] || 0) + 1; });
            var selected = picker.secondary.selected;
            if (selected && !counts[selected]) counts[selected] = 0;
            var minYear = picker.secondary.minYear || 0;
            picker.secondary.options = [{ value: '', text: 'Melhor cena recente' }].concat(
                Object.keys(counts).filter(function (y) { return +y >= minYear; }).sort().reverse().map(function (y) {
                    return { value: y, text: y + ' (' + counts[y] + (counts[y] === 1 ? ' cena)' : ' cenas)') };
                })
            );
            if (current === picker) fillSecondary(picker);
        }

        function fillPeriod(picker) {
            var period = picker && picker.period;
            periodLabelEl.style.display = period ? '' : 'none';
            periodRowEl.style.display = period ? '' : 'none';
            if (!period) return;
            periodLabelEl.textContent = period.label;
            if (periodFilled !== period.options) {
                // Só quando a lista muda: refazer fecharia a lista aberta.
                periodFilled = period.options;
                periodSelectEl.innerHTML = '';
                var parent = periodSelectEl, groupName = null;
                period.options.forEach(function (opt) {
                    if (opt.group && opt.group !== groupName) {
                        groupName = opt.group;
                        parent = document.createElement('optgroup');
                        parent.label = groupName;
                        periodSelectEl.appendChild(parent);
                    }
                    var o = document.createElement('option');
                    o.value = opt.value;
                    o.textContent = opt.text;
                    parent.appendChild(o);
                });
            }
            // Antes da 1ª resposta ainda não há período escolhido: mostra o mais recente.
            periodSelectEl.value = period.selected || period.options[0].value;
            var index = periodSelectEl.selectedIndex;
            var name = period.label.toLowerCase();
            periodPrevBtn.disabled = index < 0 || index >= period.options.length - 1;
            periodNextBtn.disabled = index <= 0;
            periodPrevBtn.title = period.label + ' anterior';
            periodNextBtn.title = period.label + ' seguinte';
            periodPrevBtn.setAttribute('aria-label', 'Ir para o ' + name + ' anterior');
            periodNextBtn.setAttribute('aria-label', 'Ir para o ' + name + ' seguinte');
        }

        function setPeriod(picker, value) {
            var period = picker.period;
            if (!period || value === period.selected) return;
            if (!period.options.some(function (o) { return o.value === value; })) return;
            period.selected = value;
            reload(picker);
        }

        function stepPeriod(delta) {
            var period = current && current.period;
            if (!period) return;
            var target = period.options[periodSelectEl.selectedIndex + delta];
            if (target) setPeriod(current, target.value);
        }

        // Refaz a lista do seletor principal (mudou o período). A resposta de
        // um pedido ainda em andamento, do período antigo, é descartada.
        function reload(picker) {
            picker.loadSeq = (picker.loadSeq || 0) + 1;
            picker.loading = false;
            picker.options = null;
            if (current === picker) show(picker); else load(picker);
            refreshInfo();
        }

        function fillSecondary(picker) {
            var sec = picker && picker.secondary;
            subLabelEl.style.display = sec ? '' : 'none';
            subSelectEl.style.display = sec ? '' : 'none';
            if (!sec) return;
            subLabelEl.textContent = sec.label;
            subSelectEl.innerHTML = '';
            sec.options.forEach(function (opt) {
                var o = document.createElement('option');
                o.value = opt.value;
                o.textContent = opt.text;
                subSelectEl.appendChild(o);
            });
            subSelectEl.value = sec.selected;
        }

        function showBase(layer) {
            activeBase = layer;
            var picker = pickers.find(function (p) { return p.layer === layer; }) || null;
            current = picker;
            if (!layer.imageryInfo) {
                container.style.display = 'none';
                return;
            }
            container.style.display = '';
            if (picker) {
                show(picker);
            } else {
                labelEl.textContent = 'Detalhes da imagem';
                selectEl.style.display = 'none';
                fillListHint(null);
                fillPeriod(null);
                fillSecondary(null);
                fillEnhance(null);
                fillPrepare(null);
                fillGallery(null);
                setStatus('');
            }
            refreshInfo();
        }

        function fillSelect(picker) {
            selectEl.innerHTML = '';
            picker.options.forEach(function (opt) {
                var o = document.createElement('option');
                o.value = opt.value;
                o.textContent = opt.text;
                selectEl.appendChild(o);
            });
            selectEl.value = picker.selected;
            selectEl.style.display = picker.options.length ? '' : 'none';
        }

        function setStatus(text) {
            statusEl.textContent = text || '';
            statusEl.style.display = text ? '' : 'none';
        }

        function show(picker) {
            current = picker;
            container.style.display = '';
            labelEl.textContent = picker.label;
            fillListHint(picker);
            fillPeriod(picker);
            fillSecondary(picker);
            fillEnhance(picker);

            fillPrepare(picker);
            if (picker.options) {
                fillSelect(picker);
                fillGallery(picker);
                // `status`: preparo da cena no servidor (CBERS-2B) ou o erro dele.
                setStatus(!picker.options.length ? picker.error
                    : (picker.status || (picker.isLoading ? 'Carregando imagem…' : '')));
                return;
            }

            selectEl.style.display = 'none';
            fillGallery(null);
            setStatus('Carregando…');
            load(picker);
        }

        function load(picker) {
            if (picker.loading || picker.options) return;
            picker.loading = true;
            // `reload` avança o número: a resposta deste pedido deixa de valer.
            var seq = picker.loadSeq = (picker.loadSeq || 0) + 1;
            var url = picker.listUrl;
            if (typeof url === 'function') {
                // Lista que depende do lugar (cenas CBERS no centro do mapa).
                picker.listCenter = map.getCenter();
                picker.previewBox = previewBox(picker.listCenter);
                url = url(picker.listCenter);
            }
            picker.failed = false;
            fetch(url, { credentials: 'same-origin' })
                .then(function (r) {
                    // Sessão expirada: o login redireciona para a página de entrada (HTML).
                    if (r.redirected && /\/auth\//.test(r.url)) throw new Error('sua sessão expirou; entre de novo');
                    return r.json().catch(function () { return null; }).then(function (json) {
                        if (!json) throw new Error('o servidor respondeu com erro ' + r.status);
                        return { ok: r.ok, json: json };
                    });
                })
                .then(function (res) {
                    if (seq !== picker.loadSeq) return;
                    picker.options = picker.parse(res.json);
                    picker.error = res.json.erro || picker.emptyText || 'Nenhuma imagem cobre este ponto.';
                    picker.failed = !res.ok;
                })
                .catch(function (err) {
                    if (seq !== picker.loadSeq) return;
                    picker.options = [];
                    picker.failed = true;
                    // Sem resposta nenhuma (TypeError do fetch): servidor fora do ar ou reiniciando.
                    var reason = err instanceof TypeError ? 'sem resposta do servidor' : err.message;
                    picker.error = 'Não foi possível carregar a lista de imagens (' + reason + '). Escolha a camada de novo para tentar outra vez.';
                    if (global.console) console.warn('[imagens] lista', url, err);
                })
                .then(function () {
                    if (seq !== picker.loadSeq) return;
                    picker.loading = false;
                    if (picker.options.length) {
                        // Numa lista recarregada (CBERS), mantém a escolha se ela continua lá.
                        var kept = picker.options.find(function (o) { return o.value === picker.selected; });
                        var initial = !kept && picker.initial ? picker.initial(picker.options) : null;
                        apply(picker, kept ? kept.value : (initial || picker.options[0].value));
                    } else if (picker.period) {
                        // Período sem cena: a do período anterior sairia da
                        // tela com o seletor dizendo outro mês.
                        picker.selected = null;
                        picker.layer.setUrl(BLANK_TILE);
                    } else if (picker.backdrop && map.hasLayer(picker.backdrop)) {
                        // Sem datas, o fundo passaria pela imagem histórica.
                        map.removeLayer(picker.backdrop);
                    }
                    if (current === picker) show(picker);
                    // A resolução da Esri atual vem da lista da Wayback.
                    refreshInfo();
                });
        }

        pickers.forEach(function (p) {
            if (p.prefetch) load(p);
            // Lista fixa com URL-modelo (ano do MapBiomas): já nasce com a 1ª opção.
            if (p.options && p.template && !p.selected) apply(p, p.options[0].value);
            if (p.slow) {
                // O 1º 'loading' dispara ao entrar no mapa, antes do
                // baselayerchange; show() lê `isLoading` para não perdê-lo.
                p.layer.on('loading', function () {
                    p.isLoading = true;
                    if (current === p) setStatus('Carregando imagem…');
                });
                p.layer.on('load error', function () {
                    p.isLoading = false;
                    if (current === p) setStatus('');
                });
            }
        });

        function activate(layer) {
            pickers.forEach(function (p) {
                if (p.backdrop && p.layer !== layer && map.hasLayer(p.backdrop)) map.removeLayer(p.backdrop);
            });
            var picker = pickers.find(function (p) { return p.layer === layer; });
            // Lista que falhou (servidor reiniciando, sessão...): tenta de novo.
            if (picker && picker.failed && !picker.loading) picker.options = null;
            // Com a lista já carregada e vazia (falhou no prefetch), sem fundo.
            var semImagens = picker && picker.options && !picker.options.length;
            if (picker && picker.backdrop && !semImagens) picker.backdrop.addTo(map);
            showBase(layer);
        }

        map.on('moveend', refreshInfo);
        showBase(activeBase);

        return {
            element: container,
            activate: activate,
            destroy: function () {
                clearTimeout(infoTimer);
                infoSeq++;
                map.off('moveend', refreshInfo);
                pickers.forEach(function (p) {
                    if (p.backdrop && map.hasLayer(p.backdrop)) map.removeLayer(p.backdrop);
                });
                L.DomUtil.remove(container);
                L.DomUtil.remove(zoomEl);
            }
        };
    }

    /**
     * Comparação lado a lado: o mapa principal (mapa base + camadas
     * temáticas) fica à esquerda e uma segunda imagem à direita de uma barra
     * arrastável. Durante ela o painel se duplica: o principal vai para o
     * canto esquerdo (controla o lado esquerdo) e um segundo painel, no
     * canto direito, escolhe a imagem do lado direito.
     * Cada lado é um "pane" do Leaflet recortado com `clip` (CSS) nas
     * coordenadas das camadas.
     */
    var COMPARE_PANE = 'compareRight';
    var THEMATIC_PANE = 'thematic';
    // Abaixo disso os dois painéis abertos cobririam o mapa: começam recolhidos.
    var COMPARE_PANELS_MIN_WIDTH = 900;

    function setupCompare(map, imagery, panel) {
        var state = null;
        var bar = null;
        var button = L.control({ position: 'topleft' });
        button.onAdd = function () {
            bar = L.DomUtil.create('div', 'leaflet-bar compare-toggle');
            var link = L.DomUtil.create('a', '', bar);
            link.href = '#';
            link.title = 'Comparar duas imagens lado a lado';
            link.setAttribute('role', 'button');
            link.innerHTML = '<span aria-hidden="true">⇆</span><span class="ctl-label"> Comparar</span>';
            L.DomEvent.on(link, 'click', function (e) {
                L.DomEvent.preventDefault(e);
                if (state) { stop(); } else { start(); }
                L.DomUtil[state ? 'addClass' : 'removeClass'](bar, 'active');
            });
            L.DomEvent.disableClickPropagation(bar);
            return bar;
        };
        button.addTo(map);

        /**
         * Comparar imagens só no "Só 2D" (map_3d_view.js): com o 3D ao lado
         * (ou só o 3D) o botão some e uma comparação aberta é encerrada.
         */
        global.setImageCompareAvailable = function (on) {
            if (!on && state) {
                stop();
                L.DomUtil.removeClass(bar, 'active');
            }
            if (bar) bar.style.display = on ? '' : 'none';
        };

        function clipRect(pane, side, x) {
            var nw = map.containerPointToLayerPoint([0, 0]);
            var se = map.containerPointToLayerPoint(map.getSize());
            var cx = nw.x + x;
            var rect = side === 'right'
                ? [nw.y, se.x, se.y, cx]
                : [nw.y, cx, se.y, nw.x];
            map.getPane(pane).style.clip = 'rect(' + rect.join('px, ') + 'px)';
        }

        // Camadas temáticas são do lado esquerdo (o mapa principal).
        function leftPanes() {
            return [THEMATIC_PANE, global.THEMATIC_RELIEF_PANE].filter(function (p) { return p && map.getPane(p); });
        }

        function updateClip() {
            if (!state) return;
            var x = state.ratio * map.getSize().x;
            state.divider.style.left = x + 'px';
            clipRect(COMPARE_PANE, 'right', x);
            leftPanes().forEach(function (p) { clipRect(p, 'left', x); });
        }

        function choose(layer) {
            if (state.layer) map.removeLayer(state.layer);
            state.layer = layer;
            map.addLayer(layer);
            state.panel.activate(layer);
            updateClip();
        }

        function start() {
            global.registrarUso('comparar');
            if (!map.getPane(COMPARE_PANE)) {
                // Acima do mapa base (tilePane, 200), abaixo das temáticas (350).
                map.createPane(COMPARE_PANE).style.zIndex = 300;
            }
            var base = getBaseLayers(imagery, { pane: COMPARE_PANE, noBackdrop: true, withMapbiomas: true });
            var initialName = base.layers['Histórico (Esri Wayback)'] ? 'Histórico (Esri Wayback)' : Object.keys(base.layers)[0];

            var divider = L.DomUtil.create('div', 'compare-divider', map.getContainer());
            var handle = L.DomUtil.create('div', 'compare-handle', divider);
            handle.textContent = '⇆';
            handle.title = 'Arraste para comparar';
            L.DomEvent.disableClickPropagation(divider);
            L.DomEvent.disableScrollPropagation(divider);

            var wide = map.getSize().x >= COMPARE_PANELS_MIN_WIDTH;
            panel.setComparing(true);
            panel.setPosition('topleft');
            panel.show('imagem');
            panel.setOpen(wide);

            var rightPanel = setupMapPanel(map, {
                tabs: [{ key: 'imagem', label: 'Imagem · lado direito' }],
                openLabel: 'Lado direito',
                openTitle: 'Escolher a imagem do lado direito',
                open: wide
            });
            rightPanel.setComparing(true);
            var slot = rightPanel.section('imagem');
            L.DomUtil.create('p', 'map-panel-hint', slot).textContent =
                'Arraste a barra no mapa para comparar com o lado esquerdo (painel à esquerda).';

            state = { ratio: 0.5, divider: divider, layer: null, base: base, rightPanel: rightPanel };
            state.panel = setupImageryPanel(map, base, {
                mount: slot,
                idSuffix: '-direita',
                initial: base.layers[initialName]
            });
            // Os mesmos cartões do painel principal; a troca de camada é a da comparação.
            setupBaseList(map, base, slot, function (layer, mountSlot) {
                mountSlot.appendChild(state.panel.element);
                choose(layer);
            }, { initial: base.layers[initialName], swap: function () {} });

            var dragging = false;
            function move(e) {
                if (!dragging) return;
                var rect = map.getContainer().getBoundingClientRect();
                var clientX = e.touches ? e.touches[0].clientX : e.clientX;
                state.ratio = Math.min(0.98, Math.max(0.02, (clientX - rect.left) / rect.width));
                updateClip();
                L.DomEvent.preventDefault(e);
            }
            function end() {
                if (!dragging) return;
                dragging = false;
                map.dragging.enable();
            }
            L.DomEvent.on(handle, 'mousedown touchstart', function (e) {
                dragging = true;
                map.dragging.disable();
                L.DomEvent.preventDefault(e);
            });
            L.DomEvent.on(document, 'mousemove touchmove', move);
            L.DomEvent.on(document, 'mouseup touchend', end);
            state.unbind = function () {
                L.DomEvent.off(document, 'mousemove touchmove', move);
                L.DomEvent.off(document, 'mouseup touchend', end);
            };

            map.on('move zoomend resize', updateClip);
            updateClip();
        }

        function stop() {
            map.off('move zoomend resize', updateClip);
            state.unbind();
            if (state.layer) map.removeLayer(state.layer);
            state.panel.destroy();
            state.rightPanel.remove();
            panel.setComparing(false);
            panel.setPosition('topright');
            panel.setOpen(map.getSize().x >= 640);
            L.DomUtil.remove(state.divider);
            map.getPane(COMPARE_PANE).style.clip = '';
            leftPanes().forEach(function (p) { map.getPane(p).style.clip = ''; });
            state = null;
        }
    }

    /**
     * Initializes the Leaflet map instance with appropriate options based on static mode.
     * @param {string} elementId 
     * @param {boolean} isStatic 
     * @param {object} options 
     * @returns {L.Map}
     */
    function createMapInstance(elementId, isStatic, options) {
        if (isStatic) {
            return L.map(elementId, {
                zoomControl: false,
                attributionControl: false,
                dragging: false,
                scrollWheelZoom: false,
                doubleClickZoom: false,
                boxZoom: false,
                keyboard: false,
                tap: false,
                touchZoom: false,
                fullscreenControl: false
            });
        } else {
            var mapOptions = {
                // Canvas em vez de um <path> SVG por polígono: bem mais leve
                // com bases de muitos vértices (MapBiomas, PRODES...).
                preferCanvas: true,
                fullscreenControl: options.fullscreenControl || true,
                scrollWheelZoom: (options.scrollWheelZoom !== undefined) ? options.scrollWheelZoom : true
            };
            // Navegação livre: o zoom mínimo é do mapa (uma camada com
            // `minZoom` próprio limitaria o mapa inteiro).
            if (options.free) {
                mapOptions.minZoom = 3;
                mapOptions.worldCopyJump = true;
            }
            return L.map(elementId, mapOptions);
        }
    }

    /**
     * Generates a random HSL color.
     */
    function getRandomColor() {
        var h = Math.floor(Math.random() * 360);
        var s = Math.floor(Math.random() * 40) + 60; // 60-100%
        var l = Math.floor(Math.random() * 20) + 40; // 40-60%
        return 'hsl(' + h + ',' + s + '%,' + l + '%)';
    }

    /**
     * Processes a single item and adds it to the appropriate layer group.
     */
    function createGeoJsonLayer(item, layersByFonte, overlays, map, allGroup, legend) {
        try {
            var gj = item.gj;
            if (!gj) return;
            
            var geom = typeof gj === 'string' ? JSON.parse(gj) : gj;
            if (!geom) return;

            var f = item.fonte || 'Fonte';
            var isPropriedade = (f === PROPERTY_FONTE);
            var isPonto = (f === POINT_FONTE);

            // Determine color based on source
            var col;
            if (isPropriedade || isPonto) {
                col = item.color || '#000000';
            } else if (f.toLowerCase().indexOf('mapbiomas') !== -1) {
                col = '#ff0000'; // Red for Mapbiomas
            } else if (f.toLowerCase().indexOf('veredas') !== -1) {
                col = '#00ff00'; // Green for Veredas
            } else {
                col = getRandomColor();
            }
            
            var lbl = item.label || '';
            var area = item.area || '';

            // Os grupos só entram no mapa em initImoveisMap: desenhar todas as
            // bases para depois esconder quase todas travava a abertura.
            if (!layersByFonte[f]) {
                layersByFonte[f] = L.featureGroup();
                overlays[f] = layersByFonte[f];
            }

            var isSicar = (f === 'Base de Dados Sicar');
            // isPropriedade already defined above
            var baseFillOpacity = (isSicar || isPropriedade) ? 0 : isPonto ? 0.9 : 0.35;
            var baseWeight = 2;

            var layer = L.geoJSON(geom, {
                style: { color: col, weight: baseWeight, fillColor: col, fillOpacity: baseFillOpacity },
                // Círculo em vez do marcador padrão: aceita setStyle no hover.
                pointToLayer: function (feature, latlng) { return L.circleMarker(latlng, { radius: 8 }); }
            });

            var tt = [lbl || f, area]
                .filter(function (x) { return x && ('' + x).trim() !== ''; })
                .join('<br> Área: ');

            // Bind tooltip and hover effects
            // Nome do polígono quando ele é escolhido como área do download de imagem.
            var plainLabel = String(lbl).replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
            var downloadLabel = plainLabel && plainLabel !== f ? f + ' · ' + plainLabel : f;

            (function (l, tooltipText, isOutline, opacity, weight) {
                l.eachLayer(function (fl) {
                    fl.downloadLabel = downloadLabel;
                    // Vai junto no toGeoJSON (visão 3D, ver getMapOverlays).
                    if (fl.feature) {
                        fl.feature.properties = Object.assign({}, fl.feature.properties, {
                            _fonte: f, _label: plainLabel, _area: String(area || '')
                        });
                    }
                    if (tooltipText) { fl.bindTooltip(tooltipText, { sticky: true }); }
                    fl.on('mouseover', function (e) {
                        e.target.setStyle({ weight: 3, fillOpacity: isOutline ? 0.1 : 0.5 });
                    });
                    fl.on('mouseout', function (e) {
                        e.target.setStyle({ weight: weight, fillOpacity: opacity });
                    });
                });
            })(layer, tt, (isSicar || isPropriedade), baseFillOpacity, baseWeight);

            layer.addTo(layersByFonte[f]);
            allGroup.addLayer(layer);

            if (f && col) {
                legend[f] = col;
            }

        } catch (e) {
            console.error("Error processing item", e);
        }
    }

    /**
     * Iterates over all items to create layers and groups.
     */
    function processItems(items, map) {
        var overlays = {};
        var layersByFonte = {};
        // Fora do mapa: serve só para os limites do fitBounds.
        var allGroup = L.featureGroup();
        var legend = {};

        for (var i = 0; i < items.length; i++) {
            createGeoJsonLayer(items[i], layersByFonte, overlays, map, allGroup, legend);
        }

        return {
            overlays: overlays,
            layersByFonte: layersByFonte,
            allGroup: allGroup,
            legend: legend
        };
    }

    /**
     * Builds the interactive legend.
     */
    function setupLegend(legendEl, legendData, layersByFonte, map) {
        if (!legendEl) return;
        legendEl.innerHTML = '';

        var keys = Object.keys(legendData);
        for (var j = 0; j < keys.length; j++) {
            (function () {
                var k = keys[j];
                var item = document.createElement('button');
                item.type = 'button';
                item.className = 'legend-item';

                // Caixa de seleção visual: marcada enquanto o item não tem `.off`.
                var check = document.createElement('span');
                check.className = 'legend-check';
                check.setAttribute('aria-hidden', 'true');

                var sw = document.createElement('span');
                sw.className = 'legend-swatch';
                sw.style.backgroundColor = legendData[k];

                var lbl = document.createElement('span');
                lbl.className = 'legend-label';
                lbl.textContent = k;

                item.appendChild(check);
                item.appendChild(sw);
                item.appendChild(lbl);

                item.dataset.fonte = k;
                if (!map.hasLayer(layersByFonte[k])) {
                    item.classList.add('off');
                }
                item.addEventListener('click', function () {
                    var fonte = this.dataset.fonte;
                    var grp = layersByFonte[fonte];
                    if (!grp) return;
                    
                    if (map.hasLayer(grp)) {
                        map.removeLayer(grp);
                        this.classList.add('off');
                    } else {
                        map.addLayer(grp);
                        this.classList.remove('off');
                    }
                });
                legendEl.appendChild(item);
            })();
        }
    }

    /**
     * Configures the "Toggle All" button. O contorno da propriedade fica de
     * fora dessa ação — ele é a referência fixa do mapa, não uma "base".
     */
    function setupToggleAll(toggleBtn, layersByFonte, map, legendEl) {
        if (!toggleBtn) return;

        // Clone button to remove old event listeners
        var newBtn = toggleBtn.cloneNode(true);
        toggleBtn.parentNode.replaceChild(newBtn, toggleBtn);
        toggleBtn = newBtn;

        function baseFontes() {
            return Object.keys(layersByFonte).filter(function (f) { return f !== PROPERTY_FONTE; });
        }

        var allOn = baseFontes().some(function (f) { return map.hasLayer(layersByFonte[f]); });
        toggleBtn.textContent = allOn ? 'Desmarcar todas' : 'Marcar todas';

        toggleBtn.addEventListener('click', function () {
            var fontes = baseFontes();
            for (var i = 0; i < fontes.length; i++) {
                var f = fontes[i];
                var grp = layersByFonte[f];
                if (!grp) continue;

                if (allOn) {
                    if (map.hasLayer(grp)) { map.removeLayer(grp); }
                } else {
                    if (!map.hasLayer(grp)) { map.addLayer(grp); }
                }
            }

            if (legendEl) {
                var legendItems = legendEl.querySelectorAll('.legend-item');
                for (var k = 0; k < legendItems.length; k++) {
                    if (legendItems[k].dataset.fonte === PROPERTY_FONTE) continue;
                    if (allOn) { legendItems[k].classList.add('off'); }
                    else { legendItems[k].classList.remove('off'); }
                }
            }

            allOn = !allOn;
            this.textContent = allOn ? 'Desmarcar todas' : 'Marcar todas';
        });
    }

    var DOWNLOAD_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v10.5M8 11l4 4.5 4-4.5"/><path d="M4.5 15.5v3A1.5 1.5 0 0 0 6 20h12a1.5 1.5 0 0 0 1.5-1.5v-3"/></svg>';

    /**
     * Cartão "Baixar esta imagem" da aba Imagem: GeoTIFF do mapa base
     * escolhido (com a data/cena/composição do seletor), na área escolhida
     * no próprio cartão — imóvel, tela, desenho, polígono do mapa ou arquivo,
     * com ou sem recorte no contorno (download_area.js). Um botão no mapa
     * abre o painel direto nele. Ver image_export.js.
     */
    function setupImageDownload(map, layersByFonte, imageryPanel, panel, mount, imagery) {
        var card = L.DomUtil.create('div', 'image-download', mount);
        card.innerHTML =
            '<div class="image-download__head">' +
                '<span class="format-badge format-badge--tif">TIF</span>' +
                '<div>' +
                    '<div class="image-download__title">Baixar esta imagem</div>' +
                    '<div class="image-download__source"></div>' +
                '</div>' +
            '</div>' +
            '<ul class="image-download__meta">' +
                '<li>GeoTIFF georreferenciado</li><li class="image-download__area-chip">Área + margem</li><li>QGIS · ArcGIS</li>' +
            '</ul>' +
            '<div class="image-download__area"></div>' +
            '<button type="button" class="image-download__btn">' + DOWNLOAD_ICON + '<span>Baixar imagem</span></button>' +
            '<div class="image-download__progress" hidden><span></span></div>' +
            '<p class="image-download__status" role="status"></p>';
        var sourceEl = card.querySelector('.image-download__source');
        var btn = card.querySelector('.image-download__btn');
        var btnLabel = btn.querySelector('span');
        var progress = card.querySelector('.image-download__progress');
        var bar = progress.querySelector('span');
        var status = card.querySelector('.image-download__status');
        var areaChip = card.querySelector('.image-download__area-chip');
        var base = null, baseName = '', busy = false;

        // Atalho no mapa: abre o painel na aba Imagem, já no cartão.
        var shortcut = L.control({ position: 'topleft' });
        shortcut.onAdd = function () {
            var b = L.DomUtil.create('button', 'map-download-shortcut');
            b.type = 'button';
            b.title = 'Baixar a imagem de satélite desta área';
            b.innerHTML = DOWNLOAD_ICON + '<span>Baixar imagem</span>';
            L.DomEvent.disableClickPropagation(b);
            b.addEventListener('click', function () {
                panel.open('imagem');
                refresh();
                card.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
                card.classList.remove('is-highlighted');
                void card.offsetWidth;  // reinicia a animação
                card.classList.add('is-highlighted');
            });
            return b;
        };
        shortcut.addTo(map);

        function exportable(layer) {
            // Termos do Google não permitem baixar a imagem; mapas de referência não são imagem.
            return !!(layer && layer.imageryInfo && layer.imageryInfo.kind !== 'google' && global.exportBaseImage);
        }

        function areaBounds() {
            var group = layersByFonte[PROPERTY_FONTE];
            if (group && group.getLayers().length) return group.getBounds().pad(0.1);
            group = layersByFonte[POINT_FONTE];
            if (group && group.getLayers().length) return group.getBounds().getCenter().toBounds(1000);
            return map.getBounds();
        }

        // Polígonos do imóvel numa geometria só (calculada uma vez).
        var propertyGeometry;
        function property() {
            if (propertyGeometry !== undefined) return propertyGeometry;
            var polys = [];
            var group = layersByFonte[PROPERTY_FONTE];
            (function walk(l) {
                if (l.feature && l.feature.geometry) polys = polys.concat(global.exportBaseImage.polygonsOf(l.feature.geometry));
                else if (l.eachLayer) l.eachLayer(walk);
            })(group || L.layerGroup());
            propertyGeometry = !polys.length ? null
                : polys.length === 1 ? { type: 'Polygon', coordinates: polys[0] }
                : { type: 'MultiPolygon', coordinates: polys };
            return propertyGeometry;
        }

        // Seletor da área; sem download_area.js, fica o retângulo do imóvel.
        var area = null;
        if (global.setupDownloadArea && global.exportBaseImage && imagery && imagery.download_area_url) {
            area = global.setupDownloadArea(map, {
                mount: card.querySelector('.image-download__area'),
                property: property,
                point: function () {
                    var group = layersByFonte[POINT_FONTE];
                    return group && group.getLayers().length ? group.getBounds().getCenter() : null;
                },
                groups: function () {
                    return Object.keys(layersByFonte).map(function (name) { return { name: name, group: layersByFonte[name] }; });
                },
                uploadUrl: imagery.download_area_url,
                csrfToken: csrfToken,
                panel: panel,
                onChange: function () {
                    setStatus('');
                    refresh();
                }
            });
        }

        function currentArea() {
            return area ? area.current() : { bounds: areaBounds(), clip: null, slug: '' };
        }

        // Textos escolhidos nos seletores visíveis (data/cena e composição/ano).
        function selectedTexts() {
            if (imageryPanel.element.style.display === 'none') return [];
            return ['#imagery-picker-select', '#imagery-picker-sub'].map(function (id) {
                var sel = imageryPanel.element.querySelector(id);
                if (!sel || sel.style.display === 'none' || sel.selectedIndex < 0 || !sel.options.length) return '';
                return sel.options[sel.selectedIndex].text;
            }).filter(Boolean);
        }

        function filename(slug) {
            var name = [baseName].concat(selectedTexts(), slug ? [slug] : []).join(' ')
                .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
                .replace(/[^\w.-]+/g, '_').replace(/^_+|_+$/g, '');
            return (name || 'imagem') + '.tif';
        }

        function setProgress(fraction) {
            progress.hidden = fraction === null;
            bar.style.width = Math.round((fraction || 0) * 100) + '%';
        }

        function setStatus(text, kind) {
            status.textContent = text || '';
            status.className = 'image-download__status' + (kind ? ' is-' + kind : '');
        }

        function refresh() {
            var ok = exportable(base);
            var a = currentArea();
            card.classList.toggle('is-disabled', !ok);
            btn.disabled = busy || !ok || !!a.error;
            // Falta escolher a área: o botão diz o que fazer.
            if (!busy) btnLabel.textContent = ok && a.error ? a.error : 'Baixar imagem';
            areaChip.textContent = a.clip ? 'Recortada no contorno' : 'Retângulo da área' + (a.slug === 'tela' ? '' : ' + margem');
            if (ok) {
                sourceEl.textContent = [baseName].concat(selectedTexts()).join(' · ');
            } else {
                sourceEl.textContent = base && base.imageryInfo
                    ? 'O Google não permite baixar a imagem. Escolha outra fonte acima.'
                    : 'Escolha uma imagem de satélite acima para baixar.';
            }
        }

        // Mudou a data/cena/composição: o cartão mostra o que vai ser baixado.
        imageryPanel.element.addEventListener('change', function () {
            setStatus('');
            refresh();
        });
        card.addEventListener('mouseenter', refresh);

        btn.addEventListener('click', function () {
            var a = currentArea();
            if (busy || !exportable(base) || a.error) return;
            busy = true;
            global.registrarUso('baixar_imagem', baseName);
            refresh();
            card.classList.add('is-busy');
            btnLabel.textContent = 'Preparando…';
            setStatus('');
            setProgress(0);
            var resolution = base.imageryInfo.kind === 'landsat' ? 30 : 10;
            global.exportBaseImage(base, { bounds: a.bounds, clip: a.clip }, {
                filename: filename(a.slug),
                resolution: resolution,
                onProgress: function (text, fraction) {
                    btnLabel.textContent = text;
                    setProgress(fraction === undefined ? null : fraction);
                }
            }).then(function () {
                setStatus('Imagem salva na pasta de downloads.', 'done');
            }, function (err) {
                setStatus((err && err.message) || 'Não foi possível baixar a imagem.', 'error');
            }).then(function () {
                busy = false;
                card.classList.remove('is-busy');
                setProgress(null);
                refresh();
            });
        });

        // Na área "Tela", o que vai ser baixado acompanha o mapa.
        map.on('moveend', function () { if (!busy) refresh(); });

        refresh();
        return {
            setBase: function (layer, name) {
                base = layer;
                baseName = (name || '').trim();
                setStatus('');
                refresh();
            }
        };
    }

    /**
     * Botão "Só imagem": esconde de uma vez tudo o que está por cima do mapa
     * base (contorno do imóvel, bases da análise, camadas temáticas)
     * para olhar só a imagem de satélite. Só esconde os panes por CSS
     * (`.is-clean` em results.css) — o que estava ligado volta igual ao
     * desligar. Atalho: tecla H.
     */
    function setupCleanView(map) {
        var container = map.getContainer();
        var bar, link;
        var control = L.control({ position: 'topleft' });
        control.onAdd = function () {
            bar = L.DomUtil.create('div', 'leaflet-bar compare-toggle clean-toggle');
            link = L.DomUtil.create('a', '', bar);
            link.href = '#';
            link.setAttribute('role', 'button');
            L.DomEvent.on(link, 'click', function (e) {
                L.DomEvent.preventDefault(e);
                set(!container.classList.contains('is-clean'));
            });
            L.DomEvent.disableClickPropagation(bar);
            return bar;
        };
        control.addTo(map);

        function set(on) {
            container.classList.toggle('is-clean', on);
            bar.classList.toggle('active', on);
            link.setAttribute('aria-pressed', String(on));
            link.title = on ? 'Mostrar de novo as sobreposições (H)' : 'Esconder as sobreposições e ver só a imagem (H)';
            link.innerHTML = on
                ? '<span aria-hidden="true">◧</span><span class="ctl-label"> Mostrar camadas</span>'
                : '<span aria-hidden="true">◧</span><span class="ctl-label"> Só imagem</span>';
        }
        set(false);

        document.addEventListener('keydown', function (e) {
            if (e.key !== 'h' && e.key !== 'H') return;
            if (e.ctrlKey || e.metaKey || e.altKey) return;
            var t = e.target;
            if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
            // Só quando o mapa está na tela (a página de resultados é longa).
            var r = container.getBoundingClientRect();
            if (r.bottom < 0 || r.top > window.innerHeight) return;
            set(!container.classList.contains('is-clean'));
        });
    }

    // Só um ponto (sem imóvel): limites de tamanho zero levariam ao zoom máximo.
    function fitToItems(map, group, opts) {
        var bounds = group.getBounds();
        if (bounds.getNorthEast().equals(bounds.getSouthWest())) opts.maxZoom = 16;
        map.fitBounds(bounds, opts);
    }

    /**
     * Main entry point for initializing the map.
     */
    global.initImoveisMap = function (items, options) {
        options = options || {};
        var elementId = options.elementId || 'map-imoveis';
        var isStatic = options.isStatic || false;
        // `free`: navegação livre (página Explorar), sem análise nem itens.
        var free = !!options.free && !isStatic;

        items = items || [];
        if (!items.length && !free) return;
        
        var mapEl = document.getElementById(elementId);
        if (!mapEl) {
            console.warn('Map element not found:', elementId);
            return;
        }

        // 1. Initialize Map
        var map = createMapInstance(elementId, isStatic, options);

        // 2. Base Layers
        var baseLayersInfo = getBaseLayers(isStatic ? {} : options.imagery);
        if (options.defaultBase && baseLayersInfo.layers[options.defaultBase]) {
            baseLayersInfo.defaultLayer = baseLayersInfo.layers[options.defaultBase];
        }
        baseLayersInfo.defaultLayer.addTo(map);

        // 3. Process & Add Items (Overlays)
        var data = processItems(items, map);

        // Por padrão, só o contorno da propriedade fica marcado; as demais
        // bases começam desmarcadas para reduzir poluição visual no mapa.
        // (Mapas estáticos do relatório impresso continuam mostrando tudo,
        // já que lá não há como reativar uma camada escondida.)
        Object.keys(data.layersByFonte).forEach(function (f) {
            if (isStatic || f === PROPERTY_FONTE || f === POINT_FONTE) data.layersByFonte[f].addTo(map);
        });

        // 4. Fit Bounds
        if (data.allGroup.getLayers().length) {
            fitToItems(map, data.allGroup, { padding: [12, 12] });
        } else if (free) {
            // Sem nada para enquadrar: a última posição do usuário ou o estado.
            var view = options.view;
            if (view && view.center && isFinite(view.zoom)) map.setView(view.center, view.zoom);
            else map.fitBounds(options.bounds || FREE_BOUNDS);
        }

        // 5. Controls & Legend
        if (!isStatic) {
            // Only add the panel and legend if NOT static
            var panel = setupMapPanel(map, free
                ? { tabs: FREE_PANEL_TABS, openTitle: 'Mostrar desenhos, imagens e camadas' }
                : undefined);

            // Aba "Análise": bases da análise, ligadas/desligadas pela legenda.
            // Na navegação livre ela não existe: a 1ª aba é montada por explorar.js.
            if (!free) {
                var analise = panel.section('analise');
                var analiseHead = L.DomUtil.create('div', 'map-panel-heading-row', analise);
                L.DomUtil.create('div', 'map-panel-heading', analiseHead).textContent = 'Bases da análise';
                var toggleAllBtn = L.DomUtil.create('button', 'map-panel-link', analiseHead);
                toggleAllBtn.type = 'button';
                toggleAllBtn.id = 'toggle-all-layers';
                L.DomUtil.create('p', 'map-panel-hint', analise).textContent =
                    'Clique em uma base para mostrá-la ou escondê-la no mapa. Passe o mouse sobre um polígono para ver os detalhes.';
                var legendEl = L.DomUtil.create('div', '', analise);
                legendEl.id = 'legend-imoveis';
                setupLegend(legendEl, data.legend, data.layersByFonte, map);
                setupToggleAll(toggleAllBtn, data.layersByFonte, map, legendEl);
            }

            // Aba "Imagem": lista de mapas base, com os detalhes da imagem
            // logo abaixo da opção escolhida (na comparação, é o lado esquerdo).
            // Ordem na aba: satélites e mapas, depois o cartão de download.
            var imagem = panel.section('imagem');
            var chooserMount = L.DomUtil.create('div', '', imagem);
            var imageryPanel = setupImageryPanel(map, baseLayersInfo, { mount: imagem });
            var imageDownload = setupImageDownload(map, data.layersByFonte, imageryPanel, panel, imagem, options.imagery);
            setupBaseList(map, baseLayersInfo, chooserMount, function (layer, slot, name) {
                slot.appendChild(imageryPanel.element);
                imageryPanel.activate(layer);
                imageDownload.setBase(layer, name);
            }, { compareLabel: 'lado esquerdo', swap: function (from, to) {
                // `from` pode já ter saído (ex.: trocado pelo 3D lado a lado).
                if (from && map.hasLayer(from)) map.removeLayer(from);
                map.addLayer(to);
            } });

            // Camadas temáticas (MapBiomas, DETER, focos, relevo) num pane
            // entre o mapa base (200) e os polígonos da análise (400).
            map.createPane(THEMATIC_PANE).style.zIndex = 350;
            var tematicas = panel.section('tematicas');
            L.DomUtil.create('p', 'map-panel-hint', tematicas).textContent =
                'Sobreponha dados de uso do solo, desmatamento, fogo e relevo. Marque uma camada para escolher o período e a opacidade.';
            if (global.setupThematicLayers) global.setupThematicLayers(map, options.imagery || {}, THEMATIC_PANE, tematicas);
            setupCompare(map, options.imagery || {}, panel);
            setupCleanView(map);

            if (data.allGroup.getLayers().length) {
                fitToItems(map, data.allGroup, panel.fitPadding(12));
            }
        } else {
            // If static, ensure legend is empty
            var legendEl = document.getElementById('legend-imoveis');
            if (legendEl) legendEl.innerHTML = '';
        }

        mapState = {
            map: map,
            layersByFonte: data.layersByFonte,
            legend: data.legend,
            legendEl: (!isStatic) ? document.getElementById('legend-imoveis') : null,
            panel: (!isStatic) ? panel : null,
            allGroup: data.allGroup,
            free: free
        };

        // Para quem monta outras coisas no mesmo mapa (explorar.js): grupos
        // novos em `layersByFonte`/`legend` entram na visão 3D e no "Clicar
        // no mapa" do download de imagem.
        return {
            map: map,
            panel: (!isStatic) ? panel : null,
            layersByFonte: data.layersByFonte,
            legend: data.legend
        };
    };

    /**
     * O quadro do mapa mudou de tamanho (comparação lado a lado com o 3D):
     * o Leaflet recalcula o tamanho e, com `refit`, volta a enquadrar a
     * propriedade; sem ele, mantém o centro.
     */
    global.resizeImoveisMap = function (refit) {
        if (!mapState) return;
        mapState.map.invalidateSize({ animate: false });
        if (refit && mapState.allGroup && mapState.allGroup.getLayers().length) {
            fitToItems(mapState.map, mapState.allGroup, mapState.panel ? mapState.panel.fitPadding(12) : { padding: [12, 12] });
        }
    };

    /** Abre/recolhe o painel "Camadas" do mapa interativo. */
    global.setMapPanelOpen = function (open) {
        if (mapState && mapState.panel) mapState.panel.setOpen(open);
    };

    /**
     * Bases do mapa interativo para a visão 3D (map_3d_view.js): cada uma com
     * a mesma cor da legenda, se está ligada agora e as geometrias em GeoJSON
     * (com `_fonte`, `_label` e `_area` nas propriedades).
     */
    global.getMapOverlays = function () {
        if (!mapState) return [];
        return Object.keys(mapState.layersByFonte).map(function (f) {
            var grp = mapState.layersByFonte[f];
            return {
                fonte: f,
                color: mapState.legend[f] || '#ffffff',
                visible: mapState.map.hasLayer(grp),
                isProperty: f === PROPERTY_FONTE,
                isPoint: f === POINT_FONTE,
                // Navegação livre: o grupo existe mesmo sem nenhum desenho.
                keepEmpty: !!mapState.free,
                geojson: grp.toGeoJSON()
            };
        });
    };

    /** Cor de cada base na legenda do mapa: { fonte: '#rrggbb' } (sem montar GeoJSON). */
    global.getMapLegendColors = function () {
        var out = {};
        if (!mapState || !mapState.legend) return out;
        Object.keys(mapState.legend).forEach(function (f) { out[f] = mapState.legend[f]; });
        return out;
    };

    /** Quais bases estão ligadas agora no mapa interativo: { fonte: true/false }. */
    global.getMapOverlayVisibility = function () {
        var out = {};
        if (!mapState) return out;
        Object.keys(mapState.layersByFonte).forEach(function (f) {
            out[f] = mapState.map.hasLayer(mapState.layersByFonte[f]);
        });
        return out;
    };

    /**
     * Liga/desliga uma base no mapa interativo e na legenda do painel (a
     * comparação lado a lado com o 3D usa para manter os dois iguais).
     */
    global.setMapOverlayVisible = function (fonte, on) {
        if (!mapState) return;
        var grp = mapState.layersByFonte[fonte];
        if (!grp || mapState.map.hasLayer(grp) === on) return;
        if (on) mapState.map.addLayer(grp); else mapState.map.removeLayer(grp);
        if (mapState.legendEl) {
            var legendItems = mapState.legendEl.querySelectorAll('.legend-item');
            for (var i = 0; i < legendItems.length; i++) {
                if (legendItems[i].dataset.fonte === fonte) legendItems[i].classList.toggle('off', !on);
            }
        }
    };

    /** Instância Leaflet do mapa interativo (para controles extras, ex.: botão 3D). */
    global.getImoveisMap = function () {
        return mapState ? mapState.map : null;
    };

    /** Centro e zoom atuais do mapa interativo (a visão 3D abre no mesmo lugar). */
    global.getMapView = function () {
        if (!mapState) return null;
        var c = mapState.map.getCenter();
        return { center: [c.lng, c.lat], zoom: mapState.map.getZoom() };
    };

    /**
     * Pisca um polígono alternando o estilo (o mapa desenha em canvas, então
     * não há elemento SVG para animar por CSS).
     */
    function flashPath(fl) {
        if (!fl.setStyle) return;
        var original = { weight: fl.options.weight, fillOpacity: fl.options.fillOpacity };
        var blinks = 0;
        var timer = setInterval(function () {
            fl.setStyle(blinks % 2 ? original : { weight: 5, fillOpacity: 0.7 });
            if (++blinks >= 4) {
                clearInterval(timer);
                fl.setStyle(original);
            }
        }, 350);
    }

    /**
     * Centraliza o mapa na geometria de uma fonte/base e, se conseguir
     * identificar o item exato (por rótulo + área), destaca-o e ajusta
     * o zoom nele. Caso não encontre correspondência exata, centraliza
     * em todas as geometrias daquela fonte (degradação segura).
     *
     * @param {string} fonte Nome da base (deve bater com `item.fonte` usado ao montar o mapa).
     * @param {string} label Rótulo do item (item_info/unidade) usado para tentar achar a geometria exata.
     * @param {string|number} areaVal Área formatada com 4 casas decimais, usada como desempate na busca.
     * @returns {boolean} true se a base foi encontrada no mapa (mesmo sem match exato do item).
     */
    global.focusMapLayer = function (fonte, label, areaVal) {
        if (!mapState || !fonte) return false;
        var grp = mapState.layersByFonte[fonte];
        if (!grp) return false;

        // Mostra a base ligada na aba "Análise" (sem abrir o painel recolhido).
        if (mapState.panel) mapState.panel.show('analise');

        if (!mapState.map.hasLayer(grp)) {
            mapState.map.addLayer(grp);
            if (mapState.legendEl) {
                var legendItems = mapState.legendEl.querySelectorAll('.legend-item');
                for (var i = 0; i < legendItems.length; i++) {
                    if (legendItems[i].dataset.fonte === fonte) {
                        legendItems[i].classList.remove('off');
                    }
                }
            }
        }

        var normLabel = (label || '').trim().toLowerCase();
        var normArea = (areaVal || '').toString().trim();
        var target = null;

        grp.eachLayer(function (outerLayer) {
            if (target || !outerLayer.eachLayer) return;
            var matched = false;
            outerLayer.eachLayer(function (fl) {
                if (matched) return;
                var tt = fl.getTooltip ? fl.getTooltip() : null;
                var content = tt ? ('' + tt.getContent()).toLowerCase() : '';
                if (normLabel && content.indexOf(normLabel) !== -1 && (!normArea || content.indexOf(normArea) !== -1)) {
                    matched = true;
                }
            });
            if (matched) target = outerLayer;
        });

        var focusLayer = target || grp;
        if (focusLayer.getBounds) {
            try {
                var fitOpts = mapState.panel ? mapState.panel.fitPadding(24) : { padding: [24, 24] };
                fitOpts.maxZoom = 17;
                mapState.map.fitBounds(focusLayer.getBounds(), fitOpts);
            } catch (e) {
                // geometria sem bounds válidos: mantém o mapa como está
            }
        }

        if (target && target.eachLayer) {
            target.eachLayer(flashPath);
        }

        return true;
    };

})(window);
