/*
 * Visão 3D do mapa de sobreposições (página de resultados): imagem de
 * satélite sobre o relevo, com a propriedade e as bases da análise
 * desenhadas por cima, nas mesmas cores do mapa 2D. A imagem é escolhida
 * entre as fontes do mapa 2D (Google, Esri, Wayback, Sentinel-2, Landsat,
 * CBERS-4A, Landsat 5/7 e provedores configurados); o CBERS-2B fica de fora
 * porque cada cena precisa ser baixada e corrigida no servidor antes.
 *
 * O MapLibre só é baixado quando o usuário abre a visão 3D. As camadas vêm do
 * mapa interativo (maps.js → getMapOverlays), então o que está ligado lá
 * aparece ligado aqui.
 *
 *   open3dView({ imagery: <imagery_config()>, opener: <botão> })
 */
(function (global) {
    'use strict';

    var MAPLIBRE_VERSION = '4.7.1';
    var MAPLIBRE_JS = 'https://unpkg.com/maplibre-gl@' + MAPLIBRE_VERSION + '/dist/maplibre-gl.js';
    var MAPLIBRE_CSS = 'https://unpkg.com/maplibre-gl@' + MAPLIBRE_VERSION + '/dist/maplibre-gl.css';

    // Esri World Imagery: na zona rural do Tocantins só há foto até o nível
    // 17 (do 18 em diante vem o tile "Map data not yet available"), então o
    // mapa amplia o 17 em vez de pedir os níveis seguintes.
    var ESRI_URL = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}';
    var ESRI_MAX_ZOOM = 17;
    var GOOGLE_MAX_ZOOM = 20;

    // Relevo: Terrain Tiles da AWS (Mapzen). Nível 14 ≈ 10 m por pixel.
    var TERRAIN_URL = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png';
    var TERRAIN_MAX_ZOOM = 14;

    // O Tocantins é quase todo plano: sem exagero o relevo some.
    var DEFAULT_EXAGGERATION = 2;
    var TOUR_PITCH = 62;
    var TOUR_BEARING = -28;
    var ORBIT_DEG_PER_SEC = 4;
    // Descida da câmera até a propriedade ao abrir (frameProperty), em ms.
    var FRAME_DURATION = 2600;

    var PROPERTY_COLOR = '#ffd23f';
    var SICAR_FONTE = 'Base de Dados Sicar';

    // ImageServer da Esri (Sentinel-2, Landsat) gera cada tile na hora:
    // tiles de 512 px para pedir menos imagens.
    var IMAGE_SERVER_TILE = 512;

    var state = {
        built: false,
        map: null,
        imagery: {},
        overlays: [],
        catalog: [],      // fontes de imagem (imageryCatalog)
        source: null,     // fonte escolhida
        lists: {},        // listas de datas/cenas já buscadas
        imgSeq: 0,        // só vale a resposta da última escolha
        opener: null,
        orbiting: false,
        orbitFrame: null,
        lastFrame: 0
    };
    var el = {};
    var trackers = {};
    var maplibrePromise = null;

    // =====================================================================
    // Utilidades
    // =====================================================================

    function loadMaplibre() {
        if (global.maplibregl) return Promise.resolve(global.maplibregl);
        if (maplibrePromise) return maplibrePromise;
        maplibrePromise = new Promise(function (resolve, reject) {
            var css = document.createElement('link');
            css.rel = 'stylesheet';
            css.href = MAPLIBRE_CSS;
            document.head.appendChild(css);

            var script = document.createElement('script');
            script.src = MAPLIBRE_JS;
            script.async = true;
            script.onload = function () {
                if (global.maplibregl) resolve(global.maplibregl);
                else reject(new Error('MapLibre não carregou'));
            };
            script.onerror = function () {
                maplibrePromise = null;  // deixa tentar de novo
                reject(new Error('Falha ao baixar o MapLibre'));
            };
            document.head.appendChild(script);
        });
        return maplibrePromise;
    }

    function absoluteUrl(url) {
        return /^https?:\/\//.test(url) ? url : global.location.origin + url;
    }

    function formatDateBR(iso) {
        var p = (iso || '').split('-');
        return p.length === 3 ? p[2] + '/' + p[1] + '/' + p[0] : iso;
    }

    function getJson(url) {
        return fetch(url, { credentials: 'same-origin' }).then(function (r) {
            // Sessão expirada: o login redireciona para a página de entrada (HTML).
            if (r.redirected && /\/auth\//.test(r.url)) throw new Error('sua sessão expirou; entre de novo');
            return r.json().catch(function () { return null; }).then(function (json) {
                if (!json) throw new Error('o servidor respondeu com erro ' + r.status);
                if (!r.ok && json.erro) throw new Error(json.erro);
                return json;
            });
        });
    }

    function fmtRelief(n) {
        return Number(n).toLocaleString('pt-BR', { maximumFractionDigits: 1 }) + '×';
    }

    function boundsOf(features) {
        var b = [Infinity, Infinity, -Infinity, -Infinity];
        function walk(c) {
            if (typeof c[0] === 'number') {
                b[0] = Math.min(b[0], c[0]); b[1] = Math.min(b[1], c[1]);
                b[2] = Math.max(b[2], c[0]); b[3] = Math.max(b[3], c[1]);
            } else {
                c.forEach(walk);
            }
        }
        features.forEach(function (f) {
            var g = f.geometry;
            if (!g) return;
            (g.type === 'GeometryCollection' ? g.geometries : [g]).forEach(function (gg) {
                if (gg && gg.coordinates) walk(gg.coordinates);
            });
        });
        return isFinite(b[0]) ? [[b[0], b[1]], [b[2], b[3]]] : null;
    }

    var ICONS = {
        orbit: '<path d="M20 12a8 8 0 1 1-2.3-5.6"/><path d="M20 4v5h-5"/>',
        center: '<circle cx="12" cy="12" r="6.5"/><circle cx="12" cy="12" r="1.5"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3"/>',
        expand: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
        shrink: '<path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/>',
        close: '<path d="M6 6l12 12M18 6 6 18"/>',
        film: '<path d="M3 7.5A1.5 1.5 0 0 1 4.5 6h10A1.5 1.5 0 0 1 16 7.5v9a1.5 1.5 0 0 1-1.5 1.5h-10A1.5 1.5 0 0 1 3 16.5Z"/><path d="m16 10.5 5-3v9l-5-3"/>',
        rec: '<circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="3" fill="currentColor"/>',
        stop: '<rect x="6.5" y="6.5" width="11" height="11" rx="1.5"/>'
    };

    // Botão com ícone e texto; o texto também vira o nome acessível/dica.
    function iconButton(parent, cls, icon, label, title) {
        var b = create('button', cls, parent);
        b.type = 'button';
        b.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true">' + icon + '</svg>';
        b.label = create('span', 'm3d-btn-label', b, label);
        b.title = title;
        return b;
    }

    function create(tag, cls, parent, text) {
        var node = document.createElement(tag);
        if (cls) node.className = cls;
        if (text) node.textContent = text;
        if (parent) parent.appendChild(node);
        return node;
    }

    // =====================================================================
    // Estrutura da tela
    // =====================================================================

    function buildDom() {
        var root = create('div', 'm3d', document.body);
        root.setAttribute('role', 'dialog');
        root.setAttribute('aria-modal', 'true');
        root.setAttribute('aria-label', 'Visão 3D do mapa de sobreposições');
        root.hidden = true;

        el.root = root;
        el.map = create('div', 'm3d-map', root);

        var bar = create('header', 'm3d-bar', root);
        var title = create('div', 'm3d-title', bar);
        create('strong', '', title, 'Visão 3D');
        var note = create('div', 'm3d-note', title);
        el.subtitle = create('span', '', note, 'Imagem de satélite sobre o relevo');
        el.imgRetry = create('button', 'm3d-retry m3d-retry-inline', note, 'Tentar de novo');
        el.imgRetry.type = 'button';
        el.imgRetry.hidden = true;
        el.imgRetry.addEventListener('click', retryImagery);

        var controls = create('div', 'm3d-controls', bar);

        // Imagem de satélite: fonte, data/cena/composição e (Landsat 5/7) composição.
        el.imagery = create('div', 'm3d-imagery', controls);
        el.imgSelect = create('select', 'm3d-select m3d-select-main', el.imagery);
        el.imgSelect.setAttribute('aria-label', 'Imagem de satélite');
        el.imgSelect.title = 'Imagem de satélite';
        // Período (mês do Sentinel-2): trocar refaz a lista de cenas.
        el.periodSelect = create('select', 'm3d-select', el.imagery);
        el.periodSelect.hidden = true;
        el.subSelect = create('select', 'm3d-select', el.imagery);
        el.subSelect.hidden = true;
        el.secSelect = create('select', 'm3d-select', el.imagery);
        el.secSelect.hidden = true;
        el.imgSelect.addEventListener('change', function () {
            selectSource(el.imgSelect.value);
            if (global.registrarUso && state.source) global.registrarUso('satelite', state.source.name);
        });
        el.periodSelect.addEventListener('change', function () {
            if (!state.source || !state.source.period) return;
            state.source.period.selected = el.periodSelect.value;
            selectSource(state.source.key);
        });
        el.subSelect.addEventListener('change', function () {
            if (!state.source) return;
            state.source.selected = el.subSelect.value;
            applyChoice(state.source);
        });
        el.secSelect.addEventListener('change', function () {
            if (!state.source || !state.source.secondary) return;
            state.source.secondary.selected = el.secSelect.value;
            applyChoice(state.source);
        });

        // Lado a lado o painel do 3D some (o menu é o do 2D): o exagero do
        // relevo vem para cá.
        el.reliefSlot = create('div', 'm3d-relief-slot', controls);

        // Ações: ícone + texto (na tela 3D estreita fica só o ícone, ver CSS).
        var actions = create('div', 'm3d-actions', controls);
        el.orbit = iconButton(actions, 'm3d-btn', ICONS.orbit, 'Girar', 'Girar a câmera ao redor da propriedade');
        el.orbit.setAttribute('aria-pressed', 'false');
        el.reset = iconButton(actions, 'm3d-btn', ICONS.center, 'Recentralizar', 'Voltar a câmera para a propriedade');
        el.film = iconButton(actions, 'm3d-btn m3d-film-btn', ICONS.film, 'Sobrevoo', 'Sobrevoo cinematográfico: a câmera desce e voa rente ao imóvel');
        el.film.addEventListener('click', function () {
            // Lado a lado o sobrevoo ocupa a tela toda.
            if (state.mode !== 'full') {
                state.pendingFilm = true;
                enter('full', { opener: el.film });
            } else {
                playFilm(false);
            }
        });
        el.expand = iconButton(actions, 'm3d-btn', ICONS.expand, 'Tela cheia', 'Tela cheia');
        el.expand.hidden = true;
        // Lado a lado: a tela cheia leva os dois mapas juntos. Sem a API de
        // tela cheia (iPhone), abre só o 3D por cima da página.
        el.expand.addEventListener('click', function () {
            if (state.page && canFullscreen(state.page.stage)) toggleStageFullscreen();
            else enter('full', { opener: el.expand });
        });
        el.close = iconButton(actions, 'm3d-btn m3d-close', ICONS.close, 'Fechar', 'Fechar a visão 3D');

        el.bar = bar;
        buildPanel(root);

        el.hint = create('div', 'm3d-hint', root,
            'Clique direito e arraste (ou Ctrl + arrastar) para girar e inclinar · roda do mouse para aproximar');

        buildFilmOverlay(root);

        el.status = create('div', 'm3d-status', root);
        el.status.setAttribute('role', 'status');
        el.status.hidden = true;

        el.close.addEventListener('click', close);
        el.reset.addEventListener('click', function () { stopOrbit(); frameProperty(true); });
        el.orbit.addEventListener('click', function () { state.orbiting ? stopOrbit() : startOrbit(); });
        el.relief.addEventListener('input', function () {
            el.reliefValue.textContent = fmtRelief(el.relief.value);
            if (state.map) state.map.setTerrain({ source: 'terrain', exaggeration: Number(el.relief.value) });
        });
        document.addEventListener('keydown', function (e) {
            if (e.key !== 'Escape' || root.hidden) return;
            if (film) { stopFilm(); return; }
            if (state.mode === 'full') close();
        });
        global.addEventListener('resize', placeLegend);

        state.built = true;
    }

    // A barra do topo quebra em duas linhas quando os seletores de imagem
    // não cabem: a legenda desce junto (no celular ela fica embaixo, pelo CSS).
    function isSmall() {
        return el.root.clientWidth <= 760;
    }

    function placeLegend() {
        if (!state.built || el.root.hidden) return;
        el.legendBox.style.top = isSmall() ? '' : (el.bar.offsetTop + el.bar.offsetHeight + 12) + 'px';
    }

    // Opções com `group` vão em <optgroup> (ex.: as versões de cada satélite).
    function fillSelect(select, options, selected) {
        select.innerHTML = '';
        var parent = select, groupName = null;
        (options || []).forEach(function (opt) {
            if (opt.group !== groupName) {
                groupName = opt.group;
                parent = groupName ? create('optgroup', '', select) : select;
                if (groupName) parent.label = groupName;
            }
            var o = create('option', '', parent, opt.text);
            o.value = opt.value;
        });
        select.hidden = !options || !options.length;
        if (!select.hidden) select.value = selected;
        placeLegend();
    }

    // =====================================================================
    // Painel lateral: bases da análise e camadas temáticas
    // =====================================================================

    var LAYERS_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 2.5 8 12 13l9.5-5L12 3Z"/>' +
        '<path d="m2.5 12 9.5 5 9.5-5"/><path d="m2.5 16 9.5 5 9.5-5"/></svg>';

    function buildPanel(root) {
        var panel = el.legendBox = create('aside', 'm3d-panel', root);
        panel.setAttribute('aria-label', 'Bases e camadas temáticas no mapa 3D');

        el.panelToggle = create('button', 'm3d-panel-toggle', panel);
        el.panelToggle.type = 'button';
        el.panelToggle.innerHTML = LAYERS_ICON + '<span class="m3d-panel-label">Camadas</span>';
        el.panelCount = create('span', 'm3d-badge', el.panelToggle);
        create('span', 'm3d-chev', el.panelToggle).setAttribute('aria-hidden', 'true');
        el.panelToggle.addEventListener('click', function () {
            setPanelOpen(panel.classList.contains('is-collapsed'));
        });

        el.panelBody = create('div', 'm3d-panel-body', panel);
        el.panelBody.id = 'm3d-panel-body';
        el.panelToggle.setAttribute('aria-controls', el.panelBody.id);

        // Exagero do relevo (antes ficava na barra do topo).
        var relief = el.reliefBox = create('label', 'm3d-relief', el.panelBody);
        relief.title = 'Exagero do relevo';
        el.reliefLabel = create('span', '', relief, 'Exagero do relevo');
        el.relief = create('input', '', relief);
        el.relief.type = 'range';
        el.relief.min = '1';
        el.relief.max = '5';
        el.relief.step = '0.5';
        el.relief.value = String(DEFAULT_EXAGGERATION);
        el.relief.setAttribute('aria-label', 'Exagero do relevo');
        el.reliefValue = create('b', '', relief, fmtRelief(DEFAULT_EXAGGERATION));

        var bases = panelSection(state.free ? 'Desenhos' : 'Bases da análise', 'Ligue e desligue o que aparece sobre o relevo.');
        el.legend = bases.list;
        el.basesCount = bases.count;

        var th = panelSection('Camadas temáticas', 'Uso do solo, desmatamento, fogo e relevo, com o período e a opacidade.');
        el.thematicsSection = th.root;
        el.thematics = th.list;
        el.thematicsCount = th.count;

        setPanelOpen(true);
    }

    function panelSection(title, hint) {
        // <div>, não <section>: o landing_page.css põe 92px de padding em todo <section>.
        var sec = create('div', 'm3d-sec', el.panelBody);
        var head = create('button', 'm3d-sec-head', sec);
        head.type = 'button';
        head.setAttribute('aria-expanded', 'true');
        create('span', 'm3d-chev', head).setAttribute('aria-hidden', 'true');
        create('span', 'm3d-sec-title', head, title);
        var count = create('span', 'm3d-badge', head);
        var body = create('div', 'm3d-sec-body', sec);
        if (hint) create('p', 'm3d-sec-hint', body, hint);
        var list = create('ul', 'm3d-list', body);
        head.addEventListener('click', function () {
            var open = head.getAttribute('aria-expanded') !== 'true';
            head.setAttribute('aria-expanded', String(open));
            body.hidden = !open;
        });
        return { root: sec, count: count, list: list };
    }

    /**
     * 2D + 3D lado a lado: um menu só, o painel "Camadas" do 2D, que liga
     * as bases e as temáticas nos dois mapas. O do 3D some e o exagero do
     * relevo vai para a barra. Só 3D e tela 3D sozinha: o painel do 3D.
     */
    function placePanel() {
        var shared = state.mode === 'split' && state.view === 'split';
        el.legendBox.hidden = shared;
        el.root.classList.toggle('m3d--shared-menu', shared);
        var target = shared ? el.reliefSlot : el.panelBody;
        if (el.reliefBox.parentNode !== target) {
            if (shared) target.appendChild(el.reliefBox);
            else target.insertBefore(el.reliefBox, target.firstChild);
        }
        el.reliefLabel.textContent = shared ? 'Relevo' : 'Exagero do relevo';
    }

    function setPanelOpen(open) {
        el.legendBox.classList.toggle('is-collapsed', !open);
        el.panelToggle.setAttribute('aria-expanded', String(open));
        el.panelToggle.title = open ? 'Recolher o painel de camadas' : 'Mostrar o painel de camadas';
    }

    // Uma chave liga/desliga (checkbox com cara de interruptor).
    function switchRow(parent, name, checked, color) {
        var label = create('label', 'm3d-row', parent);
        var input = create('input', 'm3d-switch', label);
        input.type = 'checkbox';
        input.checked = checked;
        if (color) create('span', 'm3d-swatch', label).style.setProperty('--c', color);
        create('span', 'm3d-row-name', label, name);
        return input;
    }

    function updateCounts() {
        var bases = state.overlays.filter(function (ov) { return ov.visible; }).length;
        var ths = (state.thematics || []).filter(function (t) { return t.on; }).length;
        el.basesCount.textContent = bases + '/' + state.overlays.length;
        el.thematicsCount.textContent = ths ? ths + ' ligada' + (ths > 1 ? 's' : '') : '';
        el.thematicsCount.hidden = !ths;
        el.panelCount.textContent = String(bases + ths);
        el.panelCount.title = (bases + ths) + ' camada(s) ligada(s)';
    }

    function buildLegend() {
        el.legend.innerHTML = '';
        state.overlays.forEach(function (ov, i) {
            var li = create('li', 'm3d-item', el.legend);
            var check = ov.switchEl = switchRow(li, ov.fonte, ov.visible, ov.isProperty ? PROPERTY_COLOR : ov.color);
            check.addEventListener('change', function () {
                ov.visible = check.checked;
                setOverlayVisible(i, ov.visible);
                updateCounts();
                if (state.mode === 'split' && global.setMapOverlayVisible) global.setMapOverlayVisible(ov.fonte, ov.visible);
            });
        });
        updateCounts();
    }

    // =====================================================================
    // Mapa
    // =====================================================================

    // A Esri fica sempre no estilo (é o fundo das fontes com `backdrop`);
    // a imagem escolhida entra como a fonte 'sat-extra' (showTiles).
    function rasterSources() {
        return {
            'sat-esri': {
                type: 'raster', tiles: [ESRI_URL], tileSize: 256, maxzoom: ESRI_MAX_ZOOM,
                attribution: 'Imagens &copy; Esri'
            },
            terrain: {
                type: 'raster-dem', tiles: [TERRAIN_URL], tileSize: 256, maxzoom: TERRAIN_MAX_ZOOM,
                encoding: 'terrarium', attribution: 'Relevo &copy; Mapzen/AWS Terrain Tiles'
            }
        };
    }

    // =====================================================================
    // Imagens de satélite (as mesmas fontes do mapa 2D, ver maps.js)
    // =====================================================================

    // ImageServer da Esri como tiles: o MapLibre troca {bbox-epsg-3857}
    // pelo retângulo de cada tile.
    function imageServerTiles(url, rule) {
        var size = IMAGE_SERVER_TILE;
        return [url + '/exportImage?bbox={bbox-epsg-3857}&bboxSR=3857&imageSR=3857&size=' + size + ',' + size +
            '&format=jpgpng&f=image&renderingRule=' + encodeURIComponent(JSON.stringify(rule))];
    }

    // Centro da propriedade: as listas de cenas (CBERS, Landsat 5/7) são do lugar.
    function imageryCenter() {
        var b = state.free ? null : boundsOf(targetFeatures());
        if (b) return { lng: (b[0][0] + b[1][0]) / 2, lat: (b[0][1] + b[1][1]) / 2 };
        return state.map.getCenter();
    }

    function centerQuery(url) {
        var c = imageryCenter();
        return url + '?lat=' + c.lat.toFixed(3) + '&lon=' + c.lng.toFixed(3);
    }

    /**
     * Fontes do seletor, agrupadas por satélite como no 2D (maps.js,
     * imageryFamilies): `group` é o satélite e `text` a versão dele no
     * seletor. Cada uma: `name`, `note` (subtítulo), `tiles(opção,
     * composição)` (null = a Esri do estilo), `options` ou `load()` (lista de
     * datas/cenas/composições), `label`, `initial(opções)`, `secondary`
     * (segundo seletor), `period` (seletor do mês, que refaz a lista),
     * `backdrop` (Esri por baixo), `minzoom`/`maxzoom`, `tileSize` e
     * `centered` (lista depende do lugar).
     */
    function imageryCatalog() {
        var im = state.imagery || {};
        var defs = global.IMAGERY_DEFS;
        var list = [];

        if (im.google_tile_url) {
            list.push({
                key: 'google', name: 'Google', group: 'Google', text: 'Google · atual', note: 'Imagem do Google sobre o relevo',
                maxzoom: GOOGLE_MAX_ZOOM, mapMaxZoom: GOOGLE_MAX_ZOOM + 0.5, attribution: 'Imagens &copy; Google',
                tiles: function () { return [absoluteUrl(im.google_tile_url)]; }
            });
        }
        list.push({ key: 'esri', name: 'Esri', group: 'Esri World Imagery', text: 'Esri · atual', note: 'Imagem da Esri sobre o relevo', tiles: null });

        if (im.wayback_tile_url && im.wayback_releases_url) {
            list.push({
                key: 'wayback', name: 'Esri Wayback', group: 'Esri World Imagery', text: 'Esri · histórico (escolha a data)',
                note: 'Imagem histórica da Esri',
                // Data em que a Esri publicou a versão, não a da foto.
                label: 'Versão do mosaico', backdrop: true, maxzoom: ESRI_MAX_ZOOM,
                attribution: 'Imagens &copy; Esri (World Imagery Wayback)',
                load: function () {
                    return getJson(absoluteUrl(im.wayback_releases_url)).then(function (j) {
                        return (j.releases || []).map(function (r) {
                            return { value: String(r.id), text: formatDateBR(r.date) };
                        });
                    });
                },
                tiles: function (o) { return [im.wayback_tile_url.replace('{release}', o.value)]; }
            });
        }

        // Planet, Copernicus...: só os configurados no servidor. O
        // Copernicus entra junto do Sentinel-2 (mais abaixo).
        var providerSources = {};
        (im.providers || []).forEach(function (p) {
            var copernicus = p.key === 'copernicus';
            providerSources[p.key] = {
                key: 'prov-' + p.key, name: p.base_name, note: p.base_name, label: p.label,
                group: copernicus ? 'Sentinel-2' : 'Planet',
                text: copernicus ? 'Copernicus · camadas da conta' : 'Planet · mosaicos',
                backdrop: true, attribution: p.attribution,
                load: function () {
                    return getJson(absoluteUrl(p.layers_url)).then(function (j) {
                        return (j.layers || []).map(function (l) {
                            return { value: encodeURIComponent(l.id), text: l.title, maxZoom: l.max_zoom };
                        });
                    });
                },
                maxzoom: function (o) { return o.maxZoom || 19; },
                tiles: function (o) { return [absoluteUrl(p.tile_url.replace('{layer}', o.value))]; }
            };
        });
        if (providerSources.planet) list.push(providerSources.planet);

        // Sentinel-2 mês a mês: o mês (`period`) e, dentro dele, a cena.
        if (im.sentinel2 && defs) {
            var s2 = im.sentinel2;
            var s2Source = {
                key: 'sentinel2-scenes', name: 'Sentinel-2', group: 'Sentinel-2', text: 'Sentinel-2 · mês a mês (10 m)',
                label: 'Cena (dia · satélite · nuvens)', centered: true,
                note: 'Sentinel-2 · 10 m',
                emptyText: 'Nenhuma cena Sentinel-2 deste mês cobre este ponto.',
                backdrop: true, maxzoom: s2.max_native_zoom,
                attribution: 'Contém dados Copernicus Sentinel modificados, via Microsoft Planetary Computer',
                // Sem mês escolhido, o servidor devolve o mais recente com cena.
                period: { label: 'Mês', options: defs.monthOptions(s2.first_month, s2.last_month), selected: '' },
                load: function () {
                    var period = s2Source.period;
                    var url = centerQuery(absoluteUrl(s2.scenes_url)) + (period.selected ? '&mes=' + period.selected : '');
                    return getJson(url).then(function (j) {
                        if (j.month) {
                            if (j.month > period.options[0].value) period.options = defs.monthOptions(s2.first_month, j.month);
                            period.selected = j.month;
                        }
                        return (j.scenes || []).map(function (s) {
                            return {
                                value: s.id, cloud: s.cloud,
                                text: formatDateBR(s.date) + ' · ' + s.platform.replace('Sentinel-', 'S') + ' · ' + s.cloud + '% nuvens'
                            };
                        });
                    });
                },
                // A de menos nuvem do mês, como no 2D.
                initial: function (options) {
                    return options.reduce(function (best, o) { return o.cloud < best.cloud ? o : best; }).value;
                },
                secondary: { label: 'Composição', options: s2.compositions, selected: s2.compositions[0].value },
                tiles: function (o, comp) {
                    return [absoluteUrl(s2.tile_url.replace('{scene}', o.value).replace('{comp}', comp))];
                }
            };
            list.push(s2Source);
        }
        if (providerSources.copernicus) list.push(providerSources.copernicus);

        if (defs) {
            list.push({
                key: 'landsat', name: 'Landsat 8/9', group: 'Landsat', text: 'Landsat · 2013 – hoje (Landsat 8/9)', label: 'Composição',
                note: 'Landsat 8/9 · melhor cena recente, gerada na hora',
                backdrop: true, tileSize: IMAGE_SERVER_TILE, maxzoom: 14,
                attribution: 'Landsat (USGS/NASA) &copy; Esri',
                options: defs.LANDSAT_RENDERINGS,
                tiles: function (o) { return imageServerTiles(defs.LANDSAT_URL, defs.landsatRenderingRule(o.value)); }
            });
        }

        if (im.landsat_legacy) {
            var ll = im.landsat_legacy;
            list.push({
                key: 'landsat-legacy', name: 'Landsat 4/5/7', group: 'Landsat',
                text: 'Landsat · ' + ll.years[0] + ' – ' + ll.years[1] + ' (Landsat 4/5/7)',
                label: 'Cena (ano · data · satélite · nuvens)', centered: true,
                note: 'Landsat 5/7 · 30 m',
                emptyText: 'Nenhuma cena Landsat 5/7 cobre este ponto.',
                backdrop: true, maxzoom: ll.max_native_zoom,
                attribution: 'Landsat (USGS/NASA) via Microsoft Planetary Computer',
                load: function () {
                    return getJson(centerQuery(absoluteUrl(ll.scenes_url))).then(function (j) {
                        return (j.scenes || []).map(function (s) {
                            var sat = s.platform.replace('landsat-', 'Landsat ');
                            var stripes = s.platform === 'landsat-7' && +s.date.slice(0, 4) >= 2003 ? ' (com faixas)' : '';
                            return {
                                value: s.id, year: s.date.slice(0, 4), cloud: s.cloud,
                                text: s.date.slice(0, 4) + ' · ' + formatDateBR(s.date).slice(0, 5) + ' · ' + sat + stripes + ' · ' + s.cloud + '% nuvens'
                            };
                        });
                    });
                },
                // A de menos nuvem de 2008 (marco do Código Florestal), como no 2D.
                initial: function (options) {
                    var y2008 = options.filter(function (o) { return o.year === '2008'; });
                    if (!y2008.length) return null;
                    return y2008.reduce(function (best, o) { return o.cloud < best.cloud ? o : best; }).value;
                },
                secondary: { label: 'Composição', options: ll.compositions, selected: ll.compositions[0].value },
                tiles: function (o, comp) {
                    return [absoluteUrl(ll.tile_url.replace('{scene}', o.value).replace('{comp}', comp))];
                }
            });
        }

        // O CBERS-2B (preparado no servidor sob demanda) fica só no 2D.
        if (im.cbers) {
            list.push({
                key: 'cbers', name: 'CBERS-4A', group: 'CBERS (INPE)', text: 'CBERS-4A · 2 m', label: 'Cena CBERS-4A', centered: true,
                note: 'CBERS-4A · aparece de perto; ao fundo fica a Esri',
                emptyText: 'Nenhuma cena CBERS-4A cobre este ponto.',
                backdrop: true, minzoom: im.cbers.min_zoom, maxzoom: 18,
                attribution: 'CBERS-4A &copy; INPE (Brazil Data Cube)',
                load: function () {
                    return getJson(centerQuery(absoluteUrl(im.cbers.scenes_url))).then(function (j) {
                        return (j.scenes || []).map(function (s) { return { value: s.id, text: formatDateBR(s.date) }; });
                    });
                },
                tiles: function (o) { return [absoluteUrl(im.cbers.tile_url.replace('{scene}', o.value))]; }
            });
        }
        return list;
    }

    function buildImagery() {
        state.catalog = imageryCatalog();
        fillSelect(el.imgSelect, state.catalog.map(function (s) { return { value: s.key, text: s.text || s.name, group: s.group }; }),
            state.catalog[0].key);
        el.imgSelect.hidden = state.catalog.length < 2;
    }

    // Subtítulo da barra: qual imagem está na tela, ou o aviso de erro dela
    // (`kind`: 'error' | 'warn'), com o botão "Tentar de novo" se `retry`.
    function setNote(text, kind, retry) {
        var sig = text + '|' + kind + '|' + !!retry;
        if (el.noteSig === sig) return;
        el.noteSig = sig;
        el.subtitle.textContent = text;
        el.subtitle.classList.toggle('is-error', kind === 'error' || kind === true);
        el.subtitle.classList.toggle('is-warn', kind === 'warn');
        el.imgRetry.hidden = !retry;
        placeLegend();
    }

    // Pedidos de tiles de cada fonte do mapa (imagem, relevo, temáticas):
    // quantos chegaram e quantos falharam, para avisar quando a API cai.
    function track(prefix, onChange) {
        trackers[prefix] = { errors: 0, loaded: 0, onChange: onChange };
        return trackers[prefix];
    }

    // Cada tile que chega dispara um evento: os avisos (que mexem no painel e
    // na barra) são recalculados uma vez só, no fim do quadro.
    var trackerFrame = 0;
    function trackerChanged(tr) {
        tr.dirty = true;
        if (trackerFrame) return;
        trackerFrame = (global.requestAnimationFrame || setTimeout)(function () {
            trackerFrame = 0;
            Object.keys(trackers).forEach(function (k) {
                var t = trackers[k];
                if (t && t.dirty) { t.dirty = false; t.onChange(); }
            });
        });
    }

    function trackerFor(sourceId) {
        for (var k in trackers) {
            if (sourceId === k || sourceId.indexOf(k + '-') === 0) return trackers[k];
        }
        return null;
    }

    function evalImagery() {
        var src = state.source;
        if (!src || !state.map) return;
        var extra = trackers['sat-extra'];
        var tr = extra || trackers['sat-esri'];
        if (!tr || !tr.errors) return;
        var name = extra ? src.name : 'Esri';
        if (!tr.loaded) {
            // Sem a imagem escolhida, a Esri cobre o terreno.
            if (extra) state.map.setLayoutProperty('sat-esri', 'visibility', 'visible');
            setNote('Erro ao carregar a API de imagens (' + name + '). O serviço pode estar fora do ar ou sobrecarregado.' +
                (extra ? ' Mostrando a Esri.' : ''), 'error', true);
        } else {
            setNote('Parte da imagem não carregou: a API (' + name + ') falhou em alguns trechos.', 'warn', true);
        }
    }

    function evalTerrain() {
        var tr = trackers.terrain;
        if (tr && tr.errors && !tr.loaded) {
            setNote('Erro ao carregar a API de relevo (AWS Terrain Tiles): o terreno pode aparecer plano.', 'warn', true);
        }
    }

    function readdSource(id, spec, layer, beforeRe) {
        var map = state.map;
        var vis = map.getLayer(id) ? map.getLayoutProperty(id, 'visibility') || 'visible' : 'visible';
        if (map.getLayer(id)) map.removeLayer(id);
        if (map.getSource(id)) map.removeSource(id);
        map.addSource(id, spec);
        if (layer) map.addLayer(Object.assign({ id: id, source: id, layout: { visibility: vis } }, layer), firstLayerMatching(beforeRe));
    }

    // "Tentar de novo" da barra: refaz a lista (se ela falhou) e os tiles que falharam.
    function retryImagery() {
        if (!state.map || !state.source) return;
        state.imgTries = (state.imgTries || 0) + 1;
        var esri = trackers['sat-esri'];
        if (esri && esri.errors) {
            readdSource('sat-esri', {
                type: 'raster', tiles: [withRetry(ESRI_URL, state.imgTries)], tileSize: 256, maxzoom: ESRI_MAX_ZOOM,
                attribution: 'Imagens &copy; Esri'
            }, { type: 'raster' }, /^(sat-extra|th-|ov\d+-)/);
            track('sat-esri', evalImagery);
        }
        var terrain = trackers.terrain;
        if (terrain && terrain.errors) {
            // O terreno é o relevo 3D, não uma camada: troca a fonte e religa.
            state.map.setTerrain(null);
            readdSource('terrain', {
                type: 'raster-dem', tiles: [withRetry(TERRAIN_URL, state.imgTries)], tileSize: 256, maxzoom: TERRAIN_MAX_ZOOM,
                encoding: 'terrarium', attribution: 'Relevo &copy; Mapzen/AWS Terrain Tiles'
            });
            state.map.setTerrain({ source: 'terrain', exaggeration: Number(el.relief.value) });
            track('terrain', evalTerrain);
        }
        selectSource(state.source.key);
    }

    // Ordem das camadas: imagem (sat-*) < relevo sombreado e temáticas (th-*)
    // < bases da análise (ov*). Devolve o id antes do qual inserir.
    function firstLayerMatching(re) {
        var layers = state.map.getStyle().layers;
        for (var i = 0; i < layers.length; i++) {
            if (re.test(layers[i].id)) return layers[i].id;
        }
        return undefined;
    }

    function firstOverlayLayer() {
        return firstLayerMatching(/^(th-|ov\d+-)/);
    }

    // Troca a imagem por cima da Esri; sem `tiles`, fica só a Esri.
    function showTiles(src, opt) {
        var map = state.map;
        if (map.getLayer('sat-extra')) map.removeLayer('sat-extra');
        if (map.getSource('sat-extra')) map.removeSource('sat-extra');
        // Fonte com lista (datas, cenas...) só mostra algo com uma opção escolhida.
        var ready = src && src.tiles && (opt || !(src.options || src.load));
        var tiles = ready ? src.tiles(opt || {}, src.secondary && src.secondary.selected) : null;
        delete trackers['sat-extra'];
        if (tiles) {
            var maxzoom = typeof src.maxzoom === 'function' ? src.maxzoom(opt || {}) : src.maxzoom;
            track('sat-extra', evalImagery);
            map.addSource('sat-extra', {
                type: 'raster',
                tiles: tiles.map(function (u) { return withRetry(u, state.imgTries); }),
                tileSize: src.tileSize || 256,
                minzoom: src.minzoom || 0, maxzoom: maxzoom || 19, attribution: src.attribution
            });
            map.addLayer({ id: 'sat-extra', type: 'raster', source: 'sat-extra' }, firstOverlayLayer());
        }
        map.setLayoutProperty('sat-esri', 'visibility', !tiles || src.backdrop ? 'visible' : 'none');
    }

    function currentOption(src) {
        return (src.list || []).find(function (o) { return o.value === src.selected; }) || null;
    }

    function applyChoice(src) {
        var opt = currentOption(src);
        showTiles(src, opt);
        setNote(src.note + (opt && src.list.length > 1 ? ' · ' + opt.text : ''));
    }

    // Seletor do período (mês), só nas fontes com `period`.
    function fillPeriod(src) {
        var period = src.period;
        fillSelect(el.periodSelect, period ? period.options : null, period && (period.selected || period.options[0].value));
        el.periodSelect.setAttribute('aria-label', period ? period.label : '');
        el.periodSelect.title = period ? period.label : '';
    }

    function selectSource(key) {
        var src = state.catalog.find(function (s) { return s.key === key; }) || state.catalog[0];
        var seq = ++state.imgSeq;
        state.source = src;
        el.imgSelect.value = src.key;
        state.map.setMaxZoom(src.mapMaxZoom || ESRI_MAX_ZOOM + 2);
        fillSelect(el.subSelect, null);
        fillSelect(el.secSelect, src.secondary ? src.secondary.options : null, src.secondary && src.secondary.selected);
        el.secSelect.setAttribute('aria-label', src.secondary ? src.secondary.label : '');
        fillPeriod(src);

        if (!src.options && !src.load) {
            src.list = [];
            applyChoice(src);
            return;
        }

        var cacheKey = src.key;
        if (src.centered) {
            var c = imageryCenter();
            cacheKey += '@' + c.lat.toFixed(2) + ',' + c.lng.toFixed(2);
        }
        if (src.period) cacheKey += '#' + src.period.selected;
        var pending = src.options ? Promise.resolve(src.options) : state.lists[cacheKey];
        if (!pending) {
            pending = state.lists[cacheKey] = src.load();
            // Enquanto a lista não chega, a Esri segura o fundo.
            showTiles(null);
            setNote('Carregando as imagens disponíveis…');
        }
        pending.then(function (options) {
            if (seq !== state.imgSeq) return;
            src.list = options;
            // O mês que o servidor escolheu (pedido sem mês) ou um mês novo na lista.
            fillPeriod(src);
            if (!options.length) {
                showTiles(null);
                fillSelect(el.secSelect, null);
                setNote((src.emptyText || 'Nenhuma imagem desta fonte cobre este ponto.') + ' Mostrando a Esri.', 'warn');
                return;
            }
            var kept = options.some(function (o) { return o.value === src.selected; });
            if (!kept) src.selected = (src.initial && src.initial(options)) || options[0].value;
            fillSelect(el.subSelect, options, src.selected);
            el.subSelect.setAttribute('aria-label', src.label || 'Opção da imagem');
            el.subSelect.title = src.label || '';
            applyChoice(src);
        }, function (err) {
            delete state.lists[cacheKey];
            if (seq !== state.imgSeq) return;
            showTiles(null);
            var reason = err instanceof TypeError ? 'sem resposta do servidor' : err.message;
            setNote('Erro ao carregar a API de imagens (' + src.name + '): ' + reason + '. Mostrando a Esri.', 'error', true);
        });
    }

    function overlayLayerIds(i) {
        return ['ov' + i + '-fill', 'ov' + i + '-casing', 'ov' + i + '-line', 'ov' + i + '-pt'];
    }

    function addOverlays(map) {
        // A propriedade por último: fica por cima das bases.
        var order = state.overlays.map(function (ov, i) { return i; }).sort(function (a, b) {
            return (state.overlays[a].isProperty ? 1 : 0) - (state.overlays[b].isProperty ? 1 : 0);
        });
        order.forEach(function (i) {
            var ov = state.overlays[i];
            var src = 'ov' + i;
            var vis = { visibility: ov.visible ? 'visible' : 'none' };
            map.addSource(src, { type: 'geojson', data: ov.geojson });

            var polygons = ['match', ['geometry-type'], ['Polygon', 'MultiPolygon'], true, false];
            var lines = ['match', ['geometry-type'], ['Polygon', 'MultiPolygon', 'LineString', 'MultiLineString'], true, false];
            var points = ['match', ['geometry-type'], ['Point', 'MultiPoint'], true, false];

            if (ov.isProperty) {
                map.addLayer({ id: src + '-casing', type: 'line', source: src, filter: lines,
                    layout: Object.assign({ 'line-join': 'round' }, vis),
                    paint: { 'line-color': '#ffffff', 'line-width': 6.5, 'line-opacity': 0.85 } });
                map.addLayer({ id: src + '-line', type: 'line', source: src, filter: lines,
                    layout: Object.assign({ 'line-join': 'round' }, vis),
                    paint: { 'line-color': PROPERTY_COLOR, 'line-width': 3.2 } });
            } else {
                // Como no mapa 2D: SICAR só com contorno, as demais preenchidas.
                var outlineOnly = ov.fonte === SICAR_FONTE;
                // `_color`: cor própria da feição (desenhos da navegação livre).
                var color = ['coalesce', ['get', '_color'], ov.color];
                map.addLayer({ id: src + '-fill', type: 'fill', source: src, filter: polygons, layout: vis,
                    paint: { 'fill-color': color, 'fill-opacity': outlineOnly ? 0 : state.free ? 0.2 : 0.38 } });
                map.addLayer({ id: src + '-line', type: 'line', source: src, filter: lines,
                    layout: Object.assign({ 'line-join': 'round' }, vis),
                    paint: { 'line-color': color, 'line-width': state.free ? 3 : 2.2 } });
            }
            map.addLayer({ id: src + '-pt', type: 'circle', source: src, filter: points, layout: vis,
                paint: {
                    'circle-color': ['coalesce', ['get', '_color'], ov.color], 'circle-radius': 8,
                    'circle-stroke-color': '#ffffff', 'circle-stroke-width': 2
                } });
        });
    }

    function setOverlayVisible(i, on) {
        if (!state.map) return;
        overlayLayerIds(i).forEach(function (id) {
            if (state.map.getLayer(id)) state.map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none');
        });
    }

    function refreshOverlays() {
        var map = state.map;
        state.overlays.forEach(function (ov, i) {
            var src = map.getSource('ov' + i);
            if (src) src.setData(ov.geojson);
            setOverlayVisible(i, ov.visible);
        });
    }

    // Os desenhos do mapa 2D mudaram (navegação livre, explorar.js): as
    // mesmas geometrias vão para o 3D que já está aberto.
    function overlayDataFrom2D() {
        if (!state.built || !state.map || !global.getMapOverlays) return;
        var fresh = {};
        global.getMapOverlays().forEach(function (ov) { fresh[ov.fonte] = ov.geojson; });
        state.overlays.forEach(function (ov, i) {
            if (!fresh[ov.fonte]) return;
            ov.geojson = fresh[ov.fonte];
            var src = state.map.isStyleLoaded() ? state.map.getSource('ov' + i) : null;
            if (src) src.setData(ov.geojson);
        });
    }

    function createMap(maplibregl) {
        var layers = [{ id: 'sat-esri', type: 'raster', source: 'sat-esri' }];

        var view = global.getMapView ? global.getMapView() : null;
        var map = new maplibregl.Map({
            container: el.map,
            center: view ? view.center : [-48.3, -10.2],
            zoom: view ? view.zoom : 14,
            maxPitch: 80,
            maxZoom: GOOGLE_MAX_ZOOM + 0.5,
            style: {
                version: 8,
                sources: rasterSources(),
                layers: layers,
                terrain: { source: 'terrain', exaggeration: Number(el.relief.value) },
                sky: {
                    'sky-color': '#9cc3d5',
                    'horizon-color': '#f3e3bc',
                    'fog-color': '#dcead8',
                    'sky-horizon-blend': 0.5,
                    'horizon-fog-blend': 0.6,
                    'fog-ground-blend': 0.35
                }
            }
        });
        map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'bottom-right');
        map.addControl(new maplibregl.ScaleControl({ unit: 'metric' }), 'bottom-right');

        // Usuário mexeu na câmera: para de girar sozinho e a inclinação fica
        // onde ele deixar.
        ['mousedown', 'touchstart', 'wheel'].forEach(function (ev) {
            map.getCanvasContainer().addEventListener(ev, function () {
                state.intro = null;
                stopFilm();
                stopOrbit();
            }, { passive: true });
        });

        // O easeTo/flyTo do MapLibre 4 termina com a elevação da câmera
        // "congelada" (`_elevationFreeze`; só um gesto do mouse solta). Assim
        // a câmera mira o nível do mar embaixo do centro e, com o relevo, o
        // meio da tela 3D mostra outro lugar, centenas de metros adiante: o
        // 2D e o 3D deixam de mostrar o mesmo ponto. Solta no fim de cada
        // movimento; o mapa volta a pôr o centro no chão a cada quadro.
        map.on('moveend', function () {
            if (!map._elevationFreeze || map.isMoving()) return;
            map._elevationFreeze = false;
            map.triggerRepaint();
        });

        map.on('click', function (e) {
            var ids = [];
            state.overlays.forEach(function (ov, i) {
                if (!ov.visible) return;
                overlayLayerIds(i).forEach(function (id) { if (map.getLayer(id)) ids.push(id); });
            });
            var f = map.queryRenderedFeatures(e.point, { layers: ids })[0];
            if (!f) return;
            var p = f.properties || {};
            var box = document.createElement('div');
            box.className = 'm3d-popup';
            create('strong', '', box, p._fonte || '');
            if (p._label && p._label !== p._fonte) create('div', '', box, p._label);
            if (p._area) create('div', 'm3d-popup-area', box, 'Área: ' + p._area);
            new maplibregl.Popup({ maxWidth: '320px' }).setLngLat(e.lngLat).setDOMContent(box).addTo(map);
        });
        map.on('mousemove', function (e) {
            var ids = [];
            state.overlays.forEach(function (ov, i) {
                if (ov.visible) overlayLayerIds(i).forEach(function (id) { if (map.getLayer(id)) ids.push(id); });
            });
            map.getCanvas().style.cursor = map.queryRenderedFeatures(e.point, { layers: ids }).length ? 'pointer' : '';
        });

        // Tiles que chegaram e que falharam, por fonte (ver track).
        map.on('error', function (e) {
            var tr = e && e.sourceId ? trackerFor(e.sourceId) : null;
            if (tr) { tr.errors++; trackerChanged(tr); }
            if (global.console) console.warn('[visão 3D]', (e && e.sourceId) || '', e && e.error);
        });
        map.on('data', function (e) {
            if (e.dataType !== 'source' || !e.tile || !e.sourceId) return;
            var tr = trackerFor(e.sourceId);
            if (tr) { tr.loaded++; trackerChanged(tr); }
        });
        track('sat-esri', evalImagery);
        track('terrain', evalTerrain);

        state.map = map;
        // `style.load`, não `load`: o `load` espera todos os tiles (imagem e
        // relevo) e a câmera ficaria parada até lá. A imagem completa depois.
        return new Promise(function (resolve) {
            function ready() {
                addOverlays(map);
                // Começa no Google quando ele está configurado (o 1º da lista).
                selectSource(state.catalog[0].key);
                // Temáticas marcadas antes do mapa ficar pronto (ou numa tentativa anterior).
                (state.thematics || []).forEach(function (t) { if (t.on) showThematic(t); });
                map.on('zoomend', evalAllThematics);
                evalAllThematics();
                resolve(map);
            }
            if (map.isStyleLoaded()) ready();
            else map.once('style.load', ready);
        });
    }

    // =====================================================================
    // Camadas temáticas (os mesmos itens do mapa 2D, ver map_thematic.js)
    // =====================================================================

    var THEMATIC_ATTRIBUTION = {
        mapbiomas: 'MapBiomas', fogo: 'MapBiomas Fogo',
        deter: 'DETER &copy; INPE', focos: 'Focos de calor &copy; INPE (Queimadas)'
    };

    // Declividade: tiles calculados aqui a partir da elevação Terrarium.
    function registerSlopeProtocol(maplibregl) {
        if (state.slopeProtocol || !global.drawSlopeTile || !maplibregl.addProtocol) return;
        state.slopeProtocol = true;
        maplibregl.addProtocol('slope', function (params, abortController) {
            var m = /^slope:\/\/(\d+)\/(\d+)\/(\d+)/.exec(params.url);
            var coords = { z: +m[1], x: +m[2], y: +m[3] };
            var url = global.TERRARIUM_URL.replace('{z}', coords.z).replace('{x}', coords.x).replace('{y}', coords.y);
            return fetch(url, { signal: abortController.signal })
                .then(function (r) {
                    if (!r.ok) throw new Error('elevação indisponível');
                    return r.blob();
                })
                .then(function (blob) { return createImageBitmap(blob); })
                .then(function (bitmap) {
                    var canvas = document.createElement('canvas');
                    canvas.width = 256;
                    canvas.height = 256;
                    global.drawSlopeTile(canvas, bitmap, coords);
                    return new Promise(function (resolve, reject) {
                        canvas.toBlob(function (b) { b ? resolve(b) : reject(new Error('falha ao gerar o tile')); }, 'image/png');
                    });
                })
                .then(function (blob) { return blob.arrayBuffer(); })
                .then(function (data) { return { data: data }; });
        });
    }

    // Quem responde por cada camada, para dizer qual API falhou.
    var THEMATIC_API = {
        mapbiomas: 'do MapBiomas', fogo: 'do MapBiomas',
        deter: 'do INPE (TerraBrasilis)', focos: 'do INPE (Queimadas)',
        declividade: 'de elevação (AWS Terrain Tiles)', relevo: 'de elevação (AWS Terrain Tiles)'
    };

    function buildThematics() {
        var items = global.getThematicItems ? global.getThematicItems(state.imagery) : [];
        // Sem `gl` não há como desenhar no 3D; a declividade precisa do protocolo próprio.
        state.thematics = items.filter(function (it) {
            return it.gl && (it.key !== 'declividade' || global.drawSlopeTile);
        }).map(function (it) {
            return { item: it, on: false, value: it.options ? it.options[0].value : null, opacity: it.opacity, layerIds: [], tries: 0 };
        });
        el.thematicsSection.hidden = !state.thematics.length;
        el.thematics.innerHTML = '';
        state.thematics.forEach(buildThematicItem);
        updateCounts();
    }

    function buildThematicItem(t) {
        var it = t.item;
        var li = t.el = create('li', 'm3d-item m3d-th', el.thematics);
        var top = create('div', 'm3d-th-top', li);
        var check = t.check = switchRow(top, it.name, false);
        t.dot = create('span', 'm3d-dot', top);
        t.dot.setAttribute('aria-hidden', 'true');

        var body = t.body = create('div', 'm3d-th-body', li);
        body.hidden = true;

        if (it.options) {
            var select = t.select = create('select', 'm3d-th-select', body);
            select.setAttribute('aria-label', 'Período de ' + it.name);
            it.options.forEach(function (opt) { create('option', '', select, opt.text).value = opt.value; });
            select.value = t.value;
            select.addEventListener('change', function () {
                t.value = select.value;
                if (t.on) showThematic(t);
                thematicTo2D(t);
            });
        }

        var row = create('label', 'm3d-th-opacity', body);
        create('span', '', row, 'Opacidade');
        var range = t.range = create('input', '', row);
        range.type = 'range';
        range.min = '0.1';
        range.max = '1';
        range.step = '0.05';
        range.value = String(t.opacity);
        var pct = t.pct = create('b', '', row, Math.round(t.opacity * 100) + '%');
        range.addEventListener('input', function () {
            t.opacity = parseFloat(range.value);
            pct.textContent = Math.round(t.opacity * 100) + '%';
            setThematicOpacity(t);
            thematicTo2D(t);
        });

        // Aviso: aproximar, erro da API (com "Tentar de novo") ou falha parcial.
        t.alert = create('div', 'm3d-alert', body);
        t.alert.setAttribute('role', 'status');
        t.alert.hidden = true;
        t.alertText = create('span', '', t.alert);
        t.retry = create('button', 'm3d-retry', t.alert, 'Tentar de novo');
        t.retry.type = 'button';
        t.retry.addEventListener('click', function () {
            t.tries++;
            showThematic(t);
        });

        if (it.legend && it.legend.length) {
            // MapBiomas tem dezenas de classes: a legenda fica recolhida.
            var details = create('details', 'm3d-th-legend', body);
            create('summary', '', details, 'Legenda');
            var grid = create('div', 'm3d-th-legend-grid', details);
            it.legend.forEach(function (entry) {
                var r = create('div', 'm3d-th-legend-row', grid);
                if (entry.img) {
                    var img = create('img', '', r);
                    img.src = entry.img;
                    img.alt = entry.label;
                } else {
                    var sw = create('span', 'm3d-th-swatch', r);
                    if (entry.color) sw.style.background = entry.color; else sw.classList.add('is-empty');
                    r.appendChild(document.createTextNode(entry.label));
                }
            });
        }
        if (it.note) create('p', 'm3d-th-note', body, it.note);

        check.addEventListener('change', function () {
            setThematicOn(t, check.checked);
            thematicTo2D(t);
        });
    }

    function setThematicOn(t, on) {
        t.on = on;
        t.check.checked = on;
        t.body.hidden = !on;
        t.el.classList.toggle('is-on', on);
        if (on) showThematic(t); else hideThematic(t);
        evalThematic(t);
        updateCounts();
    }

    // As temáticas são as mesmas nos dois mapas: o que muda no 3D (Só 3D)
    // muda no 2D, e o que muda no painel do 2D (lado a lado) muda no 3D.
    function thematicTo2D(t) {
        if (state.page && global.setMapThematic) {
            global.setMapThematic(t.item.key, { on: t.on, value: t.value, opacity: t.opacity });
        }
    }

    function thematicFrom2D(t, st) {
        if (!st) return;
        if (t.select && st.value != null && String(st.value) !== t.value) {
            t.value = String(st.value);
            t.select.value = t.value;
            if (t.on && st.on) showThematic(t);
        }
        if (st.opacity != null && st.opacity !== t.opacity) {
            t.opacity = st.opacity;
            t.range.value = String(st.opacity);
            t.pct.textContent = Math.round(st.opacity * 100) + '%';
            setThematicOpacity(t);
        }
        if (!!st.on !== t.on) setThematicOn(t, !!st.on);
    }

    function thematicsFrom2D() {
        if (!state.page || !state.thematics || !global.getMapThematics) return;
        var all = global.getMapThematics();
        state.thematics.forEach(function (t) { thematicFrom2D(t, all[t.item.key]); });
    }

    function hideThematic(t) {
        delete trackers['th-' + t.item.key];
        t.tracker = null;
        if (!state.map) return;
        var map = state.map;
        t.layerIds.forEach(function (id) {
            if (map.getLayer(id)) map.removeLayer(id);
            if (map.getSource(id)) map.removeSource(id);
        });
        t.layerIds = [];
    }

    // Em "Tentar de novo" a URL muda um pouco: o navegador não reaproveita
    // a resposta de erro guardada no cache.
    function withRetry(url, tries) {
        if (!tries || !/^(https?:|\/)/.test(url)) return url;
        return url + (url.indexOf('?') < 0 ? '?' : '&') + '_tentativa=' + tries;
    }

    // (Re)cria as fontes da temática com o período escolhido.
    function showThematic(t) {
        if (!state.map) return;  // o mapa aplica as marcadas quando ficar pronto
        hideThematic(t);
        var map = state.map;
        var key = t.item.key;
        t.tracker = track('th-' + key, function () { evalThematic(t); });
        t.item.gl(t.value).forEach(function (spec, i) {
            var id = 'th-' + key + '-' + i;
            if (spec.hillshade) {
                // Relevo sombreado por baixo das outras temáticas.
                map.addSource(id, {
                    type: 'raster-dem', tiles: [withRetry(TERRAIN_URL, t.tries)], tileSize: 256, maxzoom: TERRAIN_MAX_ZOOM,
                    encoding: 'terrarium', attribution: 'Relevo &copy; Mapzen/AWS Terrain Tiles'
                });
                map.addLayer({ id: id, type: 'hillshade', source: id }, firstLayerMatching(/^(th-|ov\d+-)/));
            } else {
                map.addSource(id, {
                    type: 'raster',
                    tiles: spec.tiles.map(function (u) {
                        return /^slope:/.test(u) ? u : withRetry(absoluteUrl(u), t.tries);
                    }),
                    tileSize: spec.tileSize || 256,
                    minzoom: spec.minzoom || 0,
                    maxzoom: spec.maxzoom || 19,
                    attribution: spec.attribution || THEMATIC_ATTRIBUTION[key] || ''
                });
                map.addLayer({ id: id, type: 'raster', source: id }, firstLayerMatching(/^ov\d+-/));
            }
            t.layerIds.push(id);
        });
        setThematicOpacity(t);
        evalThematic(t);
    }

    function setThematicOpacity(t) {
        if (!state.map) return;
        var map = state.map, op = t.opacity;
        t.layerIds.forEach(function (id) {
            var layer = map.getLayer(id);
            if (!layer) return;
            if (layer.type === 'hillshade') {
                map.setPaintProperty(id, 'hillshade-shadow-color', 'rgba(0,0,0,' + op + ')');
                map.setPaintProperty(id, 'hillshade-accent-color', 'rgba(0,0,0,' + (op * 0.5) + ')');
                map.setPaintProperty(id, 'hillshade-highlight-color', 'rgba(255,255,255,' + (op * 0.35) + ')');
            } else {
                map.setPaintProperty(id, 'raster-opacity', op);
            }
        });
    }

    // Estado da camada: carregando, carregada, aproximar, falha parcial ou erro.
    function setThematicState(t, kind, text) {
        var sig = kind + '|' + text;
        if (t.stateSig === sig) return;
        t.stateSig = sig;
        t.dot.className = 'm3d-dot' + (kind ? ' is-' + kind : '');
        t.dot.title = text || '';
        var showAlert = kind === 'zoom' || kind === 'warn' || kind === 'error';
        t.alert.hidden = !showAlert;
        t.alert.className = 'm3d-alert' + (kind ? ' is-' + kind : '');
        t.alertText.textContent = showAlert ? text : '';
        t.retry.hidden = kind !== 'warn' && kind !== 'error';
        t.el.classList.toggle('has-error', kind === 'error');
    }

    function evalThematic(t) {
        if (!t.on) return setThematicState(t, '', '');
        var api = THEMATIC_API[t.item.key] || 'do provedor';
        var tr = t.tracker;
        if (tr && tr.errors && !tr.loaded) {
            return setThematicState(t, 'error', 'Erro ao carregar a API ' + api + '. O serviço pode estar fora do ar ou sobrecarregado.');
        }
        var min = t.item.minZoom;
        if (state.map && min && state.map.getZoom() < min) {
            return setThematicState(t, 'zoom', 'Aproxime a câmera (zoom ' + min + '+) para ver esta camada.');
        }
        if (tr && tr.errors) {
            return setThematicState(t, 'warn', 'Alguns trechos não carregaram: a API ' + api + ' falhou em parte dos pedidos.');
        }
        if (tr && tr.loaded) return setThematicState(t, 'ok', 'Camada carregada');
        setThematicState(t, 'loading', 'Carregando…');
    }

    function evalAllThematics() {
        (state.thematics || []).forEach(evalThematic);
    }

    // =====================================================================
    // Câmera
    // =====================================================================

    function targetFeatures() {
        var prop = state.overlays.filter(function (ov) { return ov.isProperty || ov.isPoint; })[0];
        if (prop && prop.geojson.features.length) return prop.geojson.features;
        return state.overlays.reduce(function (acc, ov) {
            return ov.visible ? acc.concat(ov.geojson.features) : acc;
        }, []);
    }

    function framePadding() {
        var w = el.root.clientWidth, h = el.root.clientHeight;
        var small = isSmall();
        var panelOpen = !el.legendBox.classList.contains('is-collapsed');
        var p = {
            top: el.bar.offsetTop + el.bar.offsetHeight + 16,
            bottom: small && panelOpen ? Math.min(h * 0.45, el.legendBox.offsetHeight) + 24 : 60,
            left: !small && panelOpen ? el.legendBox.offsetLeft + el.legendBox.offsetWidth + 24 : 30,
            right: small ? 30 : 70
        };
        // Margens maiores que o mapa fariam o cameraForBounds desistir.
        if (p.left + p.right > w - 120) { p.left = 30; p.right = 30; }
        if (p.top + p.bottom > h - 120) { p.top = 20; p.bottom = 20; }
        return p;
    }

    // Enquadra a propriedade de cima e desce inclinando, como um drone.
    function frameProperty(animate) {
        var map = state.map;
        var flat;
        if (state.free) {
            // Navegação livre: não há imóvel para enquadrar; o 3D abre onde o
            // mapa 2D está (os desenhos podem estar longe dali).
            var view = global.getMapView && global.getMapView();
            if (!view) return;
            flat = { center: view.center, zoom: view.zoom - LEAFLET_ZOOM_OFFSET };
        } else {
            var bounds = boundsOf(targetFeatures());
            if (!bounds) return;
            var single = bounds[0][0] === bounds[1][0] && bounds[0][1] === bounds[1][1];
            flat = single
                ? { center: bounds[0], zoom: 17 }
                : map.cameraForBounds(bounds, { padding: framePadding(), maxZoom: 18 });
        }
        if (!flat) return;
        map.jumpTo({ center: flat.center, zoom: flat.zoom, pitch: 0, bearing: 0 });
        // Inclinada, a propriedade fica menor na tela (o fundo foge): um
        // pouco mais de zoom compensa sem cortar as bordas.
        var tilted = { center: flat.center, zoom: flat.zoom + 0.25, pitch: TOUR_PITCH, bearing: TOUR_BEARING };
        if (animate && !reduceMotion()) map.easeTo(Object.assign({ duration: FRAME_DURATION, essential: true }, tilted));
        else map.jumpTo(tilted);
    }

    function reduceMotion() {
        return global.matchMedia && global.matchMedia('(prefers-reduced-motion: reduce)').matches;
    }

    function orbitStep(now) {
        if (!state.orbiting || !state.map) return;
        var dt = state.lastFrame ? Math.min(now - state.lastFrame, 100) : 16;
        state.lastFrame = now;
        state.map.setBearing(state.map.getBearing() + ORBIT_DEG_PER_SEC * dt / 1000);
        state.orbitFrame = global.requestAnimationFrame(orbitStep);
    }

    // Inclinação de abertura em andamento: { pitch, bearing, end }. Lado a
    // lado, qualquer movimento do 2D (o layout da página assentando, a
    // janela mudando de tamanho) chega ao 3D por um jumpTo, que cancela o
    // easeTo da inclinação: ela parava no meio, ou deitada, e o giro
    // automático começava num mapa chapado. Enquanto há `intro`, a
    // inclinação é retomada depois de cada jumpTo da sincronização.
    function tiltTo(pitch, bearing, duration) {
        state.intro = { pitch: pitch, bearing: bearing, end: Date.now() + duration };
        if (reduceMotion()) state.map.jumpTo({ pitch: pitch, bearing: bearing });
        else state.map.easeTo({ pitch: pitch, bearing: bearing, duration: duration, essential: true });
    }

    function resumeIntro() {
        var intro = state.intro;
        if (!intro || !state.map) return;
        var left = Math.max(intro.end - Date.now(), 400);
        if (reduceMotion()) state.map.jumpTo({ pitch: intro.pitch, bearing: intro.bearing });
        else state.map.easeTo({ pitch: intro.pitch, bearing: intro.bearing, duration: left, essential: true });
    }

    function startOrbit() {
        if (state.orbiting || !state.map) return;
        state.intro = null;
        state.orbiting = true;
        state.lastFrame = 0;
        el.orbit.setAttribute('aria-pressed', 'true');
        el.orbit.classList.add('is-on');
        state.orbitFrame = global.requestAnimationFrame(orbitStep);
    }

    // Ao abrir a visão 3D a câmera desce até a propriedade e, quando termina,
    // começa a girar sozinha. Mexer no mapa antes disso (ou fechar) cancela.
    function autoOrbit() {
        global.clearTimeout(state.autoOrbitTimer);
        // Navegação livre: a câmera fica onde o usuário pôs (gira só no botão).
        if (reduceMotion() || state.free) return;
        state.autoOrbitTimer = global.setTimeout(function () {
            state.autoOrbitTimer = null;
            state.awaitTilt = ++tiltSeq;
            orbitWhenTilted(tiltSeq);
        }, FRAME_DURATION + 300);
    }

    // Só começa a girar com o mapa inclinado (girar de cima parece um mapa
    // 2D rodando). Se a descida foi interrompida, inclina de novo e espera o
    // fim do movimento; cada interrupção da sincronização gera outro
    // 'moveend' e a espera continua. Mexer no 3D (stopOrbit) desiste.
    var tiltSeq = 0;
    function orbitWhenTilted(seq) {
        var map = state.map;
        if (state.awaitTilt !== seq) return;
        if (!map || el.root.hidden) { state.awaitTilt = false; return; }
        if (map.getPitch() >= TOUR_PITCH - 2) {
            state.awaitTilt = false;
            startOrbit();
            return;
        }
        if (!state.intro || !map.isMoving()) tiltTo(TOUR_PITCH, map.getBearing(), 900);
        map.once('moveend', function () { global.setTimeout(function () { orbitWhenTilted(seq); }, 0); });
    }

    function stopOrbit() {
        global.clearTimeout(state.autoOrbitTimer);
        state.autoOrbitTimer = null;
        state.awaitTilt = false;
        if (!state.orbiting) return;
        state.orbiting = false;
        if (state.orbitFrame) global.cancelAnimationFrame(state.orbitFrame);
        el.orbit.setAttribute('aria-pressed', 'false');
        el.orbit.classList.remove('is-on');
    }

    // =====================================================================
    // Sobrevoo: um "filme" da propriedade. A câmera parte do alto, desce
    // inclinando como um drone, dá uma volta rente ao contorno (olhando para
    // o meio do imóvel, com a borda em primeiro plano) e termina afastando
    // para mostrar a área inteira. "Gravar vídeo" refaz o voo gravando a
    // tela 3D (MediaRecorder) e baixa o arquivo no fim.
    // =====================================================================

    var FILM = {
        approach: 7000,   // descida do alto até a borda do imóvel
        orbit: 32000,     // volta completa rente ao contorno
        reveal: 6000,     // afastamento final
        hold: 1500,       // quadro parado no fim
        pitch: 70,
        startAz: 205,     // a câmera começa a sudoeste, olhando para nordeste
        bins: 72          // raio do contorno a cada 5°
    };
    var film = null;
    var filmSeq = 0;

    function buildFilmOverlay(root) {
        var box = el.filmBox = create('div', 'm3d-cinema', root);
        box.hidden = true;
        create('div', 'm3d-cinema-bar m3d-cinema-bar--top', box);
        create('div', 'm3d-cinema-bar m3d-cinema-bar--bottom', box);

        var ctl = create('div', 'm3d-cinema-ctl', box);
        el.filmRecBadge = create('span', 'm3d-cinema-rec', ctl, 'Gravando');
        el.filmRecBadge.hidden = true;
        el.filmRecord = iconButton(ctl, 'm3d-btn', ICONS.rec, 'Gravar vídeo', 'Recomeçar o sobrevoo gravando um vídeo para baixar');
        el.filmRecord.addEventListener('click', function () { playFilm(true); });
        el.filmStop = iconButton(ctl, 'm3d-btn m3d-close', ICONS.stop, 'Parar', 'Parar o sobrevoo (Esc)');
        el.filmStop.addEventListener('click', function () { stopFilm(); });

        var card = el.filmCard = create('div', 'm3d-cinema-card', box);
        create('span', 'm3d-cinema-kicker', card, 'Sobrevoo 3D');
        el.filmTitle = create('strong', '', card);
        el.filmMeta = create('span', 'm3d-cinema-meta', card);

        // Antes de gravar, a câmera passa pelos pontos do voo para baixar as
        // imagens de perto; esta capa esconde os saltos.
        el.filmPrep = create('div', 'm3d-cinema-prep', box);
        el.filmPrepText = create('span', '', el.filmPrep);
        el.filmPrep.hidden = true;

        el.filmProgress = create('div', 'm3d-cinema-progress', box);
        el.filmProgressBar = create('i', '', el.filmProgress);
    }

    function playPendingFilm() {
        if (!state.pendingFilm) return;
        state.pendingFilm = false;
        playFilm(false);
    }

    function setCinema(on) {
        el.root.classList.toggle('m3d--cinema', on);
        el.filmBox.hidden = !on;
        el.film.classList.toggle('is-on', on);
        if (!on) {
            el.filmPrep.hidden = true;
            el.filmCard.classList.remove('is-shown');
            el.filmRecBadge.hidden = true;
        }
    }

    function easeInOutSine(t) { return -(Math.cos(Math.PI * t) - 1) / 2; }
    function easeInOutCubic(t) { return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; }

    // Contorno do imóvel em volta do centro: para cada direção (azimute), a
    // que distância fica a borda. A câmera segue esse raio, então o voo
    // acompanha o formato da área em vez de um círculo.
    function propertyShape() {
        var feats = targetFeatures();
        var bounds = boundsOf(feats);
        if (!bounds) {
            var c = state.map.getCenter();
            bounds = [[c.lng, c.lat], [c.lng, c.lat]];
        }
        var c0 = [(bounds[0][0] + bounds[1][0]) / 2, (bounds[0][1] + bounds[1][1]) / 2];
        var kx = Math.cos(c0[1] * Math.PI / 180) * 111320, ky = 110540;
        var rings = [];
        function toXY(p) { return [(p[0] - c0[0]) * kx, (p[1] - c0[1]) * ky]; }
        function walk(g) {
            if (!g) return;
            if (g.type === 'GeometryCollection') { g.geometries.forEach(walk); return; }
            var cs = g.coordinates;
            if (g.type === 'Polygon') rings.push(cs[0].map(toXY));
            else if (g.type === 'MultiPolygon') cs.forEach(function (poly) { rings.push(poly[0].map(toXY)); });
            else if (g.type === 'LineString') rings.push(cs.map(toXY));
            else if (g.type === 'MultiLineString') cs.forEach(function (l) { rings.push(l.map(toXY)); });
            else if (g.type === 'Point') rings.push([toXY(cs)]);
            else if (g.type === 'MultiPoint') rings.push(cs.map(toXY));
        }
        feats.forEach(function (f) { walk(f.geometry); });

        var n = FILM.bins, r = [], i;
        for (i = 0; i < n; i++) r.push(0);
        function add(x, y) {
            var d = Math.sqrt(x * x + y * y);
            if (d < 1) return;
            var az = Math.atan2(x, y) / (2 * Math.PI);
            var k = Math.floor(((az % 1) + 1) % 1 * n) % n;
            if (d > r[k]) r[k] = d;
        }
        var diag = Math.max(Math.abs(bounds[1][0] - bounds[0][0]) * kx, Math.abs(bounds[1][1] - bounds[0][1]) * ky);
        var step = Math.max(diag / 400, 1);
        rings.forEach(function (ring) {
            if (ring.length === 1) { add(ring[0][0], ring[0][1]); return; }
            for (var j = 1; j < ring.length; j++) {
                var a = ring[j - 1], b = ring[j];
                var len = Math.sqrt(Math.pow(b[0] - a[0], 2) + Math.pow(b[1] - a[1], 2));
                var parts = Math.max(1, Math.ceil(len / step));
                for (var q = 0; q <= parts; q++) {
                    add(a[0] + (b[0] - a[0]) * q / parts, a[1] + (b[1] - a[1]) * q / parts);
                }
            }
        });

        // Direções sem borda (ponto, linha): completa pelos vizinhos.
        var filled = r.filter(function (v) { return v > 0; });
        if (!filled.length) {
            for (i = 0; i < n; i++) r[i] = 250;
        } else {
            var known = [];
            for (i = 0; i < n; i++) if (r[i] > 0) known.push(i);
            var orig = r.slice();
            for (i = 0; i < n; i++) {
                if (orig[i] > 0) continue;
                var prev = null, next = null;
                for (var s1 = 1; s1 < n && prev === null; s1++) if (orig[(i - s1 + n) % n] > 0) prev = s1;
                for (var s2 = 1; s2 < n && next === null; s2++) if (orig[(i + s2) % n] > 0) next = s2;
                var vp = orig[(i - prev + n) % n], vn = orig[(i + next) % n];
                r[i] = vp + (vn - vp) * prev / (prev + next);
            }
        }
        // Suaviza: uma borda recortada faria a câmera dar trancos.
        for (var pass = 0; pass < 3; pass++) {
            var src = r.slice();
            for (i = 0; i < n; i++) {
                var sum = 0;
                for (var w = -2; w <= 2; w++) sum += src[(i + w + n) % n];
                r[i] = sum / 5;
            }
        }
        var maxR = Math.max.apply(null, r);
        var minR = Math.max(maxR * 0.35, 60);
        r = r.map(function (v) { return Math.max(v, minR); });
        return { center: c0, kx: kx, ky: ky, r: r, maxR: Math.max(maxR, 60), bounds: bounds, single: diag < 1 };
    }

    function radiusAt(shape, azDeg) {
        var n = shape.r.length;
        var f = (((azDeg / 360) % 1) + 1) % 1 * n;
        var i = Math.floor(f) % n, t = f - Math.floor(f);
        return shape.r[i] + (shape.r[(i + 1) % n] - shape.r[i]) * t;
    }

    function lngLatAt(shape, azDeg, dist) {
        var a = azDeg * Math.PI / 180;
        return [shape.center[0] + Math.sin(a) * dist / shape.kx, shape.center[1] + Math.cos(a) * dist / shape.ky];
    }

    // Zoom em que a largura da tela mostra `meters` no chão, no centro.
    function zoomForWidth(meters, lat) {
        var w = Math.max(el.root.clientWidth, 320);
        return Math.log(40075016 * Math.cos(lat * Math.PI / 180) * w / (512 * meters)) / Math.LN2;
    }

    // Ponto do voo rente ao contorno: o alvo fica um pouco para dentro da
    // borda e a câmera, do lado de fora, olha para o centro do imóvel.
    function orbitPose(shape, zoom, az, t) {
        var wave = Math.sin(2 * Math.PI * t);
        return {
            center: lngLatAt(shape, az, radiusAt(shape, az) * 0.8),
            zoom: zoom + 0.25 * wave,
            pitch: FILM.pitch + 5 * Math.sin(4 * Math.PI * t) * (1 - Math.abs(wave) * 0.4),
            bearing: az + 180
        };
    }

    function propertyCaption() {
        var feats = targetFeatures();
        var p = (feats[0] && feats[0].properties) || {};
        var title = p._label || p._fonte || 'Área analisada';
        return { title: title, meta: p._area ? 'Área: ' + p._area : '' };
    }

    function playFilm(record) {
        var map = state.map;
        if (!map) return;
        stopFilm(true);
        stopOrbit();
        state.intro = null;

        var id = ++filmSeq;
        film = { id: id, raf: 0, timer: 0, rec: null };
        var shape = propertyShape();
        var lat = shape.center[1];
        var closeZoom = Math.min(Math.max(zoomForWidth(shape.maxR * 1.3, lat), 12), 18);
        var overview = shape.single
            ? { center: shape.center, zoom: 16.5 }
            : map.cameraForBounds(shape.bounds, { padding: 70, maxZoom: 18 }) || { center: shape.center, zoom: closeZoom - 1 };
        var az0 = FILM.startAz;
        var reduce = reduceMotion();

        var cap = propertyCaption();
        el.filmTitle.textContent = cap.title;
        el.filmMeta.textContent = cap.meta;
        el.filmMeta.hidden = !cap.meta;
        el.filmRecBadge.hidden = true;
        el.filmRecord.hidden = !!record;
        el.filmProgressBar.style.transform = 'scaleX(0)';
        setCinema(true);
        if (global.registrarUso) global.registrarUso('sobrevoo_3d', record ? 'Gravar vídeo' : 'Assistir');

        var total = FILM.approach + FILM.orbit + FILM.reveal;
        var started = 0;
        function progress(ms) {
            el.filmProgressBar.style.transform = 'scaleX(' + Math.min(ms / total, 1).toFixed(4) + ')';
        }
        function alive() { return film && film.id === id; }

        // 1) Do alto, de cima para baixo.
        var high = { center: shape.center, zoom: Math.max(overview.zoom - 3.2, 3), pitch: 0, bearing: 0 };

        // Gravando: passa antes pelos pontos do voo (volta rente e vista
        // final), esperando as imagens de cada um, para o vídeo não sair
        // borrado. Assistindo, começa na hora.
        var stops = [];
        if (record && !reduce) {
            for (var k = 0; k < 8; k++) stops.push(orbitPose(shape, closeZoom, az0 + k * 45, k / 8));
            stops.push({ center: overview.center, zoom: overview.zoom - 0.1, pitch: 52, bearing: az0 + 35 });
        }
        stops.push(high);
        el.filmPrep.hidden = stops.length < 2;
        var stopIdx = 0;
        function nextStop() {
            if (!alive()) return;
            var pose = stops[stopIdx++];
            var last = stopIdx === stops.length;
            el.filmPrepText.textContent = 'Preparando as imagens do voo… ' + Math.round(100 * (stopIdx - 1) / stops.length) + '%';
            map.jumpTo(pose);
            var done = false;
            function go() {
                if (done || !alive()) return;
                done = true;
                global.clearTimeout(film.timer);
                if (last) begin(); else nextStop();
            }
            film.timer = global.setTimeout(go, 4000);
            map.once('idle', function () { global.setTimeout(go, last ? 400 : 0); });
        }
        nextStop();

        // Começa (e grava) com a imagem do alto já carregada.
        var begun = false;
        function begin() {
            if (begun || !alive()) return;
            begun = true;
            el.filmPrep.hidden = true;
            if (record) {
                film.rec = startRecorder();
                el.filmRecBadge.hidden = !film.rec;
                if (!film.rec) {
                    setStatus('Este navegador não grava vídeo da tela 3D. Use o Chrome ou o Edge.', true);
                    global.setTimeout(function () { setStatus(''); }, 4000);
                }
            }
            started = performance.now();
            approach();
        }

        function approach() {
            var start = orbitPose(shape, closeZoom, az0, 0);
            if (reduce) { map.jumpTo(start); orbit(); return; }
            map.flyTo(Object.assign({ duration: FILM.approach, curve: 1.25, essential: true }, start));
            tick(function () { return performance.now() - started; }, FILM.approach, orbit);
        }

        // Atualiza a barra de progresso enquanto um flyTo/easeTo anda e
        // segue para a próxima etapa no tempo certo (o moveend não serve: o
        // flyTo também termina quando alguém o interrompe).
        function tick(elapsed, until, next) {
            function step() {
                if (!alive()) return;
                var ms = elapsed();
                progress(ms);
                if (ms >= until) { next(); return; }
                film.raf = global.requestAnimationFrame(step);
            }
            film.raf = global.requestAnimationFrame(step);
        }

        // 2) A volta rente ao contorno.
        function orbit() {
            if (!alive()) return;
            var t0 = performance.now();
            el.filmCard.classList.add('is-shown');
            function step(now) {
                if (!alive()) return;
                var t = Math.min((now - t0) / FILM.orbit, 1);
                var az = az0 + 360 * easeInOutSine(t);
                map.jumpTo(orbitPose(shape, closeZoom, az, t));
                progress(FILM.approach + t * FILM.orbit);
                if (t >= 1) { reveal(az); return; }
                film.raf = global.requestAnimationFrame(step);
            }
            film.raf = global.requestAnimationFrame(step);
        }

        // 3) Afasta e mostra o imóvel inteiro, ainda inclinado.
        function reveal(az) {
            el.filmCard.classList.remove('is-shown');
            var end = { center: overview.center, zoom: overview.zoom - 0.1, pitch: 52, bearing: az + 180 + 35 };
            if (reduce) { map.jumpTo(end); finish(); return; }
            map.easeTo(Object.assign({ duration: FILM.reveal, easing: easeInOutCubic, essential: true }, end));
            var t0 = performance.now();
            tick(function () { return FILM.approach + FILM.orbit + performance.now() - t0; }, total, function () {
                film.timer = global.setTimeout(finish, FILM.hold);
            });
        }

        function finish() {
            if (!alive()) return;
            progress(total);
            var rec = film.rec;
            film.rec = null;
            if (rec) stopRecorder(rec, true, cap.title);
            stopFilm();
        }
    }

    // `quiet`: vai começar outro sobrevoo em seguida (não mexe na tela).
    function stopFilm(quiet) {
        if (!film) return;
        var f = film;
        film = null;
        global.cancelAnimationFrame(f.raf);
        global.clearTimeout(f.timer);
        if (f.rec) stopRecorder(f.rec, false);
        if (state.map && state.map.isMoving()) state.map.stop();
        if (!quiet) setCinema(false);
    }

    function startRecorder() {
        var canvas = state.map && state.map.getCanvas();
        if (!canvas || !canvas.captureStream || !global.MediaRecorder) return null;
        var types = ['video/mp4;codecs=avc1.640028', 'video/mp4;codecs=avc1', 'video/mp4',
            'video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm'];
        var type = types.filter(function (t) { return global.MediaRecorder.isTypeSupported(t); })[0];
        if (!type) return null;
        try {
            var stream = canvas.captureStream(30);
            var rec = new global.MediaRecorder(stream, { mimeType: type, videoBitsPerSecond: 12000000 });
            var r = { rec: rec, stream: stream, chunks: [], type: type };
            rec.ondataavailable = function (e) { if (e.data && e.data.size) r.chunks.push(e.data); };
            rec.start(1000);
            return r;
        } catch (e) {
            if (global.console) console.warn('[sobrevoo] gravação indisponível', e);
            return null;
        }
    }

    function stopRecorder(r, save, title) {
        r.rec.onstop = function () {
            r.stream.getTracks().forEach(function (t) { t.stop(); });
            if (!save || !r.chunks.length) return;
            var blob = new Blob(r.chunks, { type: r.type.split(';')[0] });
            var ext = r.type.indexOf('mp4') >= 0 ? 'mp4' : 'webm';
            var slug = String(title || 'imovel').normalize('NFD').replace(/[̀-ͯ]/g, '')
                .toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 50) || 'imovel';
            var a = document.createElement('a');
            a.href = URL.createObjectURL(blob);
            a.download = 'sobrevoo-' + slug + '.' + ext;
            document.body.appendChild(a);
            a.click();
            a.remove();
            global.setTimeout(function () { URL.revokeObjectURL(a.href); }, 60000);
        };
        try { r.rec.stop(); } catch (e) { /* já parado */ }
    }

    // =====================================================================
    // Comparação lado a lado: o mapa 2D (Leaflet) e o 3D seguem o mesmo
    // ponto e zoom, e as bases da análise ligadas são as mesmas.
    // =====================================================================

    // Zoom do Leaflet (tiles de 256 px) = zoom do MapLibre (512 px) + 1.
    var LEAFLET_ZOOM_OFFSET = 1;
    var sync = { lock: null, timer2d: 0, frameOv: 0, timer3d: 0, last3d: null, bound: false };
    // Cada passo da câmera redesenha o outro mapa (relevo, bases, camadas),
    // no mesmo processador: durante o movimento, o outro mapa acompanha
    // em passos; quando o movimento termina, fica exato.
    var CAMERA_TO_2D_MS = 150;
    var CAMERA_TO_3D_MS = 100;

    function splitActive() {
        return state.mode === 'split' && !!state.map;
    }

    // Câmera do 3D no mesmo lugar do 2D (mantém a inclinação e o giro, a
    // não ser que `extra` traga outros). Tudo num jumpTo só e travado: um
    // movimento à parte antes disso empurraria o 2D para a posição antiga.
    function cameraFrom2D(extra) {
        var lmap = global.getImoveisMap && global.getImoveisMap();
        if (!lmap || !splitActive()) return;
        var c = lmap.getCenter();
        clearTimeout(sync.timer3d);
        sync.timer3d = 0;
        sync.lock = '2d';
        state.map.jumpTo(Object.assign({ center: [c.lng, c.lat], zoom: lmap.getZoom() - LEAFLET_ZOOM_OFFSET }, extra || {}));
        sync.lock = null;
        sync.last3d = null;
        if (!extra) resumeIntro();
    }

    // 2D no mesmo lugar do 3D, só quando o centro ou o zoom mudaram (girar a
    // câmera muda só o rumo e não mexe no 2D).
    function cameraTo2D() {
        var lmap = global.getImoveisMap && global.getImoveisMap();
        if (!lmap || !splitActive() || sync.lock === '2d') return;
        var c = state.map.getCenter();
        var z = state.map.getZoom() + LEAFLET_ZOOM_OFFSET;
        var last = sync.last3d;
        // Tolerância ~1 m: com relevo, o centro oscila um pouco enquanto gira.
        if (last && Math.abs(last.lat - c.lat) < 1e-5 && Math.abs(last.lng - c.lng) < 1e-5 && Math.abs(last.z - z) < 0.01) return;
        sync.last3d = { lat: c.lat, lng: c.lng, z: z };
        sync.lock = '3d';
        lmap.setView([c.lat, c.lng], Math.round(z), { animate: false });
        sync.lock = null;
    }

    // Bases ligadas/desligadas no 2D (legenda, "Marcar todas", cartões).
    function overlaysFrom2D() {
        if (!state.built || !global.getMapOverlayVisibility) return;
        var vis = global.getMapOverlayVisibility();
        state.overlays.forEach(function (ov, i) {
            if (!(ov.fonte in vis) || vis[ov.fonte] === ov.visible) return;
            ov.visible = vis[ov.fonte];
            if (ov.switchEl) ov.switchEl.checked = ov.visible;
            setOverlayVisible(i, ov.visible);
        });
        updateCounts();
    }

    function bindSync() {
        if (sync.bound) return;
        var lmap = global.getImoveisMap && global.getImoveisMap();
        if (!lmap || !state.map) return;
        sync.bound = true;
        lmap.on('move', function () {
            if (!splitActive() || sync.lock === '3d' || sync.timer2d) return;
            sync.timer2d = setTimeout(function () {
                sync.timer2d = 0;
                cameraFrom2D();
            }, CAMERA_TO_3D_MS);
        });
        lmap.on('moveend', function () {
            if (!splitActive() || sync.lock === '3d') return;
            clearTimeout(sync.timer2d);
            sync.timer2d = 0;
            cameraFrom2D();
        });
        // Mexeu no 2D (arrastar, roda do mouse, painel Camadas): o 3D para de
        // girar sozinho. Girando, ele redesenha a cada quadro e trava o 2D.
        var container = lmap.getContainer && lmap.getContainer();
        if (container) {
            ['pointerdown', 'wheel', 'touchstart', 'keydown'].forEach(function (ev) {
                container.addEventListener(ev, function () { if (splitActive()) stopOrbit(); }, { passive: true });
            });
        }
        lmap.on('layeradd layerremove', function () {
            if (state.mode !== 'split' || sync.frameOv) return;
            sync.frameOv = global.requestAnimationFrame(function () {
                sync.frameOv = 0;
                overlaysFrom2D();
            });
        });
        // 3D -> 2D: o 2D redesenha bases e camadas a cada passo, então
        // acompanha a cada 150 ms durante o movimento e exato no fim.
        state.map.on('move', function () {
            if (sync.lock === '2d' || sync.timer3d) return;
            sync.timer3d = setTimeout(function () {
                sync.timer3d = 0;
                cameraTo2D();
            }, CAMERA_TO_2D_MS);
        });
        state.map.on('moveend', function () {
            if (sync.lock === '2d') return;
            clearTimeout(sync.timer3d);
            sync.timer3d = 0;
            cameraTo2D();
        });
    }

    // =====================================================================
    // Abrir / fechar
    // =====================================================================

    function setStatus(text, isError) {
        el.status.hidden = !text;
        el.status.textContent = text || '';
        el.status.classList.toggle('is-error', !!isError);
    }

    // Põe a tela 3D no lugar: por cima de tudo ('full') ou dentro da
    // metade direita do quadro do mapa ('split').
    function mountRoot(mode) {
        var host = mode === 'split' ? state.splitHost : document.body;
        if (el.root.parentNode !== host) host.appendChild(el.root);
        el.root.classList.toggle('m3d--embedded', mode === 'split');
        el.root.setAttribute('aria-modal', mode === 'full' ? 'true' : 'false');
        el.root.setAttribute('role', mode === 'full' ? 'dialog' : 'region');
        document.documentElement.classList.toggle('m3d-open', mode === 'full');
        var inPage = state.view === 'split' || state.view === '3d';
        el.close.label.textContent = mode === 'split' ? 'Fechar 3D' : (inPage ? 'Voltar' : 'Fechar');
        el.close.title = mode === 'split' ? 'Fechar o 3D e ver só o mapa 2D'
            : (inPage ? 'Voltar para o mapa da página' : 'Fechar a visão 3D');
        el.expand.hidden = mode !== 'split';
    }

    function enter(mode, opts) {
        opts = opts || {};
        if (!global.getMapOverlays) return;
        // Um mapa em tela cheia esconderia a tela 3D (que fica no <body>).
        if (mode === 'full' && fsElement()) exitFullscreen();
        var overlays = global.getMapOverlays().filter(function (ov) {
            return ov.geojson && ov.geojson.features && (ov.keepEmpty || ov.geojson.features.length);
        });
        if (!overlays.length) return;
        state.overlays = overlays;
        if (global.registrarUso) global.registrarUso('visao_3d', mode === 'full' ? 'Tela cheia' : 'Lado a lado');

        if (!state.built) buildDom();
        state.imagery = opts.imagery || state.imagery || {};
        if (mode === 'full' && opts.opener) state.opener = opts.opener;
        state.mode = mode;
        stopOrbit();
        mountRoot(mode);
        el.root.hidden = false;
        buildLegend();
        placePanel();
        // Na metade da tela o painel cobriria o mapa: começa recolhido.
        setPanelOpen((mode === 'full' || state.view === '3d') && el.root.clientWidth > 760);
        if (mode === 'full') el.close.focus();

        if (state.map) {
            state.map.resize();
            placeLegend();
            refreshOverlays();
            thematicsFrom2D();
            startView();
            playPendingFilm();
            return;
        }

        setStatus('Carregando a imagem 3D...');
        buildImagery();
        if (!state.thematics) buildThematics();
        thematicsFrom2D();
        placeLegend();
        loadMaplibre()
            .then(function (maplibregl) {
                registerSlopeProtocol(maplibregl);
                return createMap(maplibregl);
            })
            .then(function () {
                setStatus('');
                startView();
                playPendingFilm();
            })
            .catch(function () {
                setStatus('Não foi possível abrir a visão 3D. Confira a conexão e tente de novo.', true);
                if (state.map) { try { state.map.remove(); } catch (e) { /* já removido */ } }
                state.map = null;
            });
    }

    // Câmera ao abrir: em tela cheia desce até a propriedade; lado a lado
    // parte do mesmo ponto do 2D e só inclina. Depois gira sozinha.
    function startView() {
        if (state.mode === 'split') {
            bindSync();
            cameraFrom2D({ pitch: 0, bearing: 0 });
            tiltTo(TOUR_PITCH, TOUR_BEARING, FRAME_DURATION);
        } else {
            frameProperty(true);
        }
        autoOrbit();
    }

    function hide() {
        stopFilm();
        state.intro = null;
        stopOrbit();
        el.root.hidden = true;
        state.mode = null;
        document.documentElement.classList.remove('m3d-open');
    }

    // "Fechar" / Esc: da tela cheia volta para o lado a lado (se estava
    // nele); do lado a lado, fecha a comparação.
    function close() {
        if (!state.built || el.root.hidden) return;
        stopFilm();
        if (state.mode === 'full') {
            if (state.view === 'split' || state.view === '3d') {
                enter('split');
            } else {
                hide();
            }
            if (state.opener && state.opener.focus) state.opener.focus();
            return;
        }
        saveView('2d');
        setView('2d');
    }

    var VIEW_KEY = 'mapa_resultados_visualizacao';
    var VIEWS = ['2d', 'split', '3d'];

    // Última escolha do usuário ('2d' (só o mapa 2D), 'split' (2D + 3D lado a lado) ou '3d' (só o 3D, no quadro)); só conveniência local.
    function savedView() {
        try {
            var v = global.localStorage.getItem(state.viewKey || VIEW_KEY);
            return VIEWS.indexOf(v) >= 0 ? v : null;
        } catch (e) { return null; }
    }

    function saveView(value) {
        try { global.localStorage.setItem(state.viewKey || VIEW_KEY, value); } catch (e) { /* sem armazenamento: tudo bem */ }
    }

    // Roda `fn` quando o elemento aparece na tela (o 3D só baixa o MapLibre
    // e os tiles quando o usuário chega no mapa).
    function whenVisible(node, fn) {
        if (!global.IntersectionObserver) { fn(); return; }
        var io = new global.IntersectionObserver(function (entries) {
            if (!entries.some(function (e) { return e.isIntersecting; })) return;
            io.disconnect();
            fn();
        }, { threshold: 0.15 });
        io.observe(node);
    }

    /**
     * Troca o que o quadro do mapa mostra: '2d' (só o mapa 2D), 'split' (2D + 3D lado a lado) ou '3d' (só o 3D, no quadro).
     * `o.lazy`: abre o 3D só quando o mapa aparecer na tela; `o.refit`:
     * reenquadra a propriedade no 2D (na abertura da página). Trocar de
     * visualização não sai da tela cheia: o seletor flutua nela.
     */
    function setView(view, o) {
        o = o || {};
        var p = state.page;
        if (!p || VIEWS.indexOf(view) < 0) return;
        state.view = view;
        var with3d = view !== '2d';
        p.stage.classList.toggle('is-split', view === 'split');
        p.stage.classList.toggle('is-3d-only', view === '3d');
        p.side.hidden = !with3d;
        p.buttons.forEach(function (b) {
            var active = b.getAttribute('data-view') === view;
            b.classList.toggle('is-active', active);
            b.setAttribute('aria-pressed', String(active));
        });
        // Comparar imagens (barra arrastável) só no Só 2D. Antes do painel
        // "Camadas": encerrar a comparação mexe nele.
        if (global.setImageCompareAvailable) global.setImageCompareAvailable(view === '2d');
        // Na metade da largura o painel "Camadas" do 2D cobriria o mapa.
        if (global.setMapPanelOpen) global.setMapPanelOpen(view === '2d' && p.stage.clientWidth >= 640);
        // O Leaflet não percebe sozinho que o quadro dele mudou de tamanho.
        // Escondido (só 3D) não dá para enquadrar: ele segue o 3D.
        if (global.resizeImoveisMap) global.resizeImoveisMap(!!o.refit && view !== '3d');
        if (!with3d) {
            if (state.mode === 'split') hide();
            return;
        }
        if (state.mode === 'split' && state.map) {
            // O 3D já está no quadro: só mudou de largura.
            placePanel();
            state.map.resize();
            setPanelOpen(view === '3d' && el.root.clientWidth > 760);
            placeLegend();
            return;
        }
        var start = function () { if (state.view !== '2d') enter('split', { imagery: p.imagery }); };
        if (o.lazy) whenVisible(p.stage, start); else start();
    }

    // ----- Tela cheia do quadro do mapa (2D + 3D juntos) -----

    function fsElement() {
        return document.fullscreenElement || document.webkitFullscreenElement || null;
    }

    function canFullscreen(node) {
        return !!(node && (node.requestFullscreen || node.webkitRequestFullscreen));
    }

    function exitFullscreen() {
        var exit = document.exitFullscreen || document.webkitExitFullscreen;
        if (!exit) return;
        var r = exit.call(document);
        if (r && r.catch) r.catch(function () {});
    }

    function toggleStageFullscreen() {
        var stage = state.page && state.page.stage;
        if (!stage) return;
        if (fsElement() === stage) { exitFullscreen(); return; }
        var request = stage.requestFullscreen || stage.webkitRequestFullscreen;
        var r = request.call(stage);
        // Navegador recusou (permissão, iframe...): pelo menos o 3D grande.
        if (r && r.catch) r.catch(function () { enter('full', { opener: el.expand }); });
    }

    // Entrou/saiu da tela cheia: botões, classe do quadro e tamanho dos mapas.
    function onFullscreenChange() {
        var p = state.page;
        if (!p) return;
        var on = fsElement() === p.stage;
        p.stage.classList.toggle('is-fullscreen', on);
        // Na tela cheia o cabeçalho some: o seletor 2D/3D vai junto, flutuando.
        if (p.switchEl) {
            if (on) p.stage.appendChild(p.switchEl);
            else p.switchHome.insertBefore(p.switchEl, p.switchNext);
            p.switchEl.classList.toggle('is-floating', on);
        }
        if (state.built) {
            el.expand.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true">' + (on ? ICONS.shrink : ICONS.expand) + '</svg>';
            el.expand.label = create('span', 'm3d-btn-label', el.expand, on ? 'Sair da tela cheia' : 'Tela cheia');
            el.expand.title = on ? 'Sair da tela cheia (Esc)' : 'Tela cheia';
            el.expand.setAttribute('aria-pressed', String(on));
        }
        // O botão de tela cheia do Leaflet mostra o ícone de "sair".
        var lmap = global.getImoveisMap && global.getImoveisMap();
        if (lmap) {
            var container = lmap.getContainer();
            container.classList.toggle('leaflet-fullscreen-on', on);
            var fsBtn = container.querySelector && container.querySelector('.leaflet-control-fullscreen-button');
            if (fsBtn) fsBtn.title = on ? 'Sair da tela cheia (Esc)' : 'Tela cheia';
        }
        if (global.resizeImoveisMap) global.resizeImoveisMap(false);
        if (state.map) state.map.resize();
        placeLegend();
    }

    /**
     * Liga os controles do cabeçalho do mapa: "Ver em 3D" (tela cheia), o
     * seletor "Mapa 2D | 2D + 3D lado a lado" e um botão "3D" no próprio
     * mapa Leaflet (visível também em tela cheia).
     *
     *   install3dView({ imagery, button, viewSwitch, stage, side })
     *
     * Navegação livre (explorar.js): `free` (o 3D abre onde o 2D está, sem
     * imóvel para enquadrar), `viewKey` (a escolha da visualização é
     * guardada à parte da página de resultados) e `defaultView`.
     */
    function install(opts) {
        opts = opts || {};
        var imagery = opts.imagery || {};
        state.free = !!opts.free;
        state.viewKey = opts.viewKey || null;
        var headerBtn = opts.button;
        var hasSwitch = !!(opts.viewSwitch && opts.stage && opts.side);
        // Com o seletor Só 2D | 2D + 3D | Só 3D, o "Ver em 3D" sobra.
        if (headerBtn && !hasSwitch) {
            headerBtn.hidden = false;
            headerBtn.addEventListener('click', function () { enter('full', { imagery: imagery, opener: headerBtn }); });
        }
        if (hasSwitch) {
            var buttons = Array.prototype.slice.call(opts.viewSwitch.querySelectorAll('[data-view]'));
            state.page = {
                stage: opts.stage, side: opts.side, buttons: buttons, imagery: imagery,
                switchEl: opts.viewSwitch, switchHome: opts.viewSwitch.parentNode, switchNext: opts.viewSwitch.nextSibling
            };
            state.splitHost = opts.side;
            state.view = '2d';
            if (global.onMapThematicChange) {
                global.onMapThematicChange(function (key, st) {
                    var t = (state.thematics || []).find(function (x) { return x.item.key === key; });
                    if (t) thematicFrom2D(t, st);
                });
            }
            opts.viewSwitch.hidden = false;
            buttons.forEach(function (b) {
                b.addEventListener('click', function () {
                    var view = b.getAttribute('data-view');
                    saveView(view);
                    if (view !== state.view) setView(view);
                });
            });

            // Padrão: 2D e 3D lado a lado, ou a última escolha do usuário. Em
            // tela estreita o 3D ficaria embaixo do 2D: começa no 2D.
            var initial = savedView() || opts.defaultView || (opts.stage.clientWidth >= 900 ? 'split' : '2d');
            if (initial !== '2d' && global.getMapOverlays && global.getMapOverlays().length) {
                setView(initial, { lazy: true, refit: true });
            }

            // Rolou a página e o mapa saiu da tela: para de girar (economiza
            // a placa de vídeo); volta quando o usuário mexer ou clicar em Girar.
            if (global.IntersectionObserver) {
                new global.IntersectionObserver(function (entries) {
                    var visible = entries.some(function (e) { return e.isIntersecting; });
                    if (!visible && state.mode === 'split') stopOrbit();
                }, { threshold: 0 }).observe(opts.stage);
            }
        }
        if (state.page) {
            document.addEventListener('fullscreenchange', onFullscreenChange);
            document.addEventListener('webkitfullscreenchange', onFullscreenChange);
        }
        var lmap = global.getImoveisMap && global.getImoveisMap();
        if (!lmap || !global.L) return;

        // Botão de tela cheia do 2D (Leaflet.fullscreen): a tela cheia é do
        // quadro todo, com o seletor 2D/3D flutuando nela.
        if (lmap.toggleFullscreen && state.page) {
            var leafletToggle = lmap.toggleFullscreen;
            lmap.toggleFullscreen = function () {
                if (canFullscreen(state.page.stage)) toggleStageFullscreen();
                else return leafletToggle.apply(lmap, arguments);
            };
        }
        // Botão "3D" no mapa: só sem o seletor (com ele, sobraria).
        if (state.page) return;
        var Control = global.L.Control.extend({
            options: { position: 'topleft' },
            onAdd: function () {
                var bar = global.L.DomUtil.create('div', 'leaflet-bar m3d-leaflet-btn');
                var a = global.L.DomUtil.create('a', '', bar);
                a.href = '#';
                a.role = 'button';
                a.title = 'Ver em 3D';
                a.setAttribute('aria-label', 'Ver o mapa em 3D');
                a.textContent = '3D';
                global.L.DomEvent.disableClickPropagation(bar);
                global.L.DomEvent.on(a, 'click', function (e) {
                    global.L.DomEvent.preventDefault(e);
                    enter('full', { imagery: imagery, opener: a });
                });
                return bar;
            }
        });
        new Control().addTo(lmap);
    }

    global.open3dView = function (opts) { enter('full', opts); };
    global.close3dView = close;
    // Abre a visão 3D em tela cheia e roda o sobrevoo da propriedade.
    global.play3dFlyover = function (opts) {
        state.pendingFilm = true;
        enter('full', opts);
    };
    global.install3dView = install;
    global.sync3dOverlays = overlayDataFrom2D;
    global.loadMaplibreGl = loadMaplibre;
})(window);
