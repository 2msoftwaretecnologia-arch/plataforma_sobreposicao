/*
 * Aba "Entorno" da tela de resultados: o que uma base (o CAR, por padrão)
 * tem num raio em volta da área analisada, na lista e no mapa.
 *
 * Não é sobreposição: fica numa camada própria do mapa (tracejada, abaixo
 * das bases da análise) e não entra na legenda "Bases da análise", no
 * relatório nem nos downloads. Os dados vêm de `analysis_entorno`
 * (entorno_service.py), pedidos só quando a aba é aberta.
 */
(function (global) {
    'use strict';

    var doc = global.document;
    var root = doc.getElementById('entorno');
    var map = global.getImoveisMap ? global.getImoveisMap() : null;
    if (!root || !map || !global.L) return;

    var L = global.L;
    var PANE = 'entornoPane';
    var baseSel = doc.getElementById('entorno_base');
    var raioSel = doc.getElementById('entorno_raio');
    var showChk = doc.getElementById('entorno_show');
    var statusEl = doc.getElementById('entorno_status');
    var itemsEl = doc.getElementById('entorno_items');
    var countEl = doc.getElementById('entorno_count');
    var tab = doc.querySelector('.ws-tab[data-tab="entorno"]');

    // Abaixo dos polígonos da análise (400) e acima das camadas temáticas (350).
    map.createPane(PANE).style.zIndex = 380;
    var group = L.featureGroup();
    var layersById = {};
    var itemsById = {};
    var loaded = false;
    var optionsLoaded = false;
    var request = 0;

    var num = function (v, digits) {
        return Number(v).toLocaleString('pt-BR', { minimumFractionDigits: 0, maximumFractionDigits: digits });
    };

    function escapeHtml(s) {
        return String(s).replace(/[&<>"']/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
    }

    function formatDistance(p) {
        if (p.encosta) return 'Toca a área';
        var m = p.distancia_m;
        if (m === null || m === undefined) return '';
        if (m < 1000) return 'a ' + num(Math.round(m), 0) + ' m';
        return 'a ' + num(m / 1000, m < 10000 ? 1 : 0) + ' km';
    }

    function formatRaio(km) {
        return km < 1 ? num(km * 1000, 0) + ' m' : num(km, 1) + ' km';
    }

    function setStatus(text, kind) {
        statusEl.textContent = text || '';
        statusEl.className = 'en-status' + (kind ? ' en-status--' + kind : '');
        statusEl.hidden = !text;
    }

    function setCount(n) {
        if (!countEl) return;
        countEl.hidden = n === null;
        countEl.textContent = n === null ? '' : String(n);
    }

    function clear() {
        group.clearLayers();
        layersById = {};
        itemsById = {};
        itemsEl.innerHTML = '';
    }

    function flash(layer) {
        var paths = [];
        (function walk(l) {
            if (l.eachLayer) l.eachLayer(walk);
            else if (l.setStyle) paths.push(l);
        })(layer);
        var blinks = 0;
        var timer = setInterval(function () {
            paths.forEach(function (p) { p.setStyle(blinks % 2 ? p.options.baseStyle : { weight: 5, fillOpacity: 0.45 }); });
            if (++blinks >= 4) {
                clearInterval(timer);
                paths.forEach(function (p) { p.setStyle(p.options.baseStyle); });
            }
        }, 350);
    }

    function focusItem(id, scroll) {
        Object.keys(itemsById).forEach(function (k) { itemsById[k].classList.toggle('is-focused', k === String(id)); });
        var el = itemsById[id];
        if (el && scroll && !root.closest('.ws-pane').hidden) el.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    function focusOnMap(id) {
        var layer = layersById[id];
        if (!layer) return;
        if (!map.hasLayer(group)) {
            showChk.checked = true;
            map.addLayer(group);
        }
        try { map.fitBounds(layer.getBounds(), { padding: [40, 40], maxZoom: 17 }); } catch (e) { /* sem bounds */ }
        flash(layer);
        focusItem(id, false);
    }

    function fact(dl, label, value) {
        var div = doc.createElement('div');
        var dt = doc.createElement('dt');
        var dd = doc.createElement('dd');
        dt.textContent = label;
        dd.textContent = value;
        div.appendChild(dt);
        div.appendChild(dd);
        dl.appendChild(div);
    }

    function renderItem(p, nome) {
        var item = doc.createElement('article');
        item.className = 'ov-item en-item';

        var head = doc.createElement('div');
        head.className = 'ov-item__head';
        var dist = doc.createElement('span');
        dist.className = 'en-dist' + (p.encosta ? ' en-dist--encosta' : '');
        dist.textContent = formatDistance(p);
        var btn = doc.createElement('button');
        btn.type = 'button';
        btn.className = 'ov-locate';
        btn.title = 'Mostrar no mapa';
        btn.innerHTML = '<svg class="ico" aria-hidden="true"><use href="#i-map"/></svg> Mapa';
        btn.addEventListener('click', function () { focusOnMap(p.id); });
        head.appendChild(dist);
        head.appendChild(btn);
        item.appendChild(head);

        var title = doc.createElement('p');
        title.className = 'ov-item__title';
        title.textContent = p.titulo || nome;
        item.appendChild(title);

        var dl = doc.createElement('dl');
        dl.className = 'ov-facts';
        if (p.area_ha) fact(dl, 'Área', num(p.area_ha, 2) + ' ha');
        (p.campos || []).forEach(function (c) { fact(dl, c.rotulo, c.valor); });
        if (dl.children.length) item.appendChild(dl);

        itemsById[p.id] = item;
        return item;
    }

    function draw(data) {
        var color = data.cor || '#3a7a4b';
        if (data.raio) {
            // Limite do raio: traço branco sobre uma sombra escura, para
            // aparecer tanto no satélite quanto no mapa claro.
            [{ color: '#1b2a1f', weight: 4, opacity: 0.35 },
             { color: '#ffffff', weight: 2, opacity: 0.95, dashArray: '8 6' }].forEach(function (style) {
                L.geoJSON(data.raio, { pane: PANE, interactive: false, style: Object.assign({ fill: false }, style) }).addTo(group);
            });
        }
        (data.features || []).forEach(function (f) {
            var p = f.properties || {};
            var style = { color: color, weight: 1.5, dashArray: '5 4', fillColor: color, fillOpacity: 0.1, opacity: 0.95 };
            var layer = L.geoJSON(f, {
                pane: PANE,
                style: function () { return style; },
                pointToLayer: function (feat, latlng) { return L.circleMarker(latlng, { radius: 6 }); }
            });
            layer.eachLayer(function (fl) {
                fl.options.baseStyle = style;
                fl.bindTooltip(escapeHtml(p.titulo || data.nome) + '<br>' + formatDistance(p) +
                    (p.area_ha ? ' · ' + num(p.area_ha, 2) + ' ha' : ''), { sticky: true });
                fl.on('mouseover', function () { fl.setStyle({ weight: 3, fillOpacity: 0.3 }); });
                fl.on('mouseout', function () { fl.setStyle(style); });
                fl.on('click', function () { focusItem(p.id, true); });
            });
            layer.addTo(group);
            layersById[p.id] = layer;
        });
    }

    function fillOptions(data) {
        if (optionsLoaded || !data.bases) return;
        optionsLoaded = true;
        var current = baseSel.value;
        baseSel.innerHTML = '';
        data.bases.forEach(function (b) {
            var opt = doc.createElement('option');
            opt.value = b.modelo;
            opt.textContent = b.nome;
            if (b.modelo === current) opt.selected = true;
            baseSel.appendChild(opt);
        });
    }

    function load(fit) {
        var id = ++request;
        var params = new URLSearchParams({ base: baseSel.value, raio: raioSel.value });
        if (root.dataset.historico) params.set('historico', root.dataset.historico);
        if (!optionsLoaded) params.set('opcoes', '1');
        clear();
        setCount(null);
        root.classList.add('is-loading');
        setStatus('Buscando ' + baseSel.options[baseSel.selectedIndex].text + ' em até ' +
            formatRaio(+raioSel.value) + '…', 'loading');

        fetch(root.dataset.url + '?' + params.toString(), { credentials: 'same-origin' })
            .then(function (r) {
                return r.json().catch(function () { return {}; }).then(function (json) {
                    if (!r.ok) throw new Error(json.erro || 'Não foi possível buscar o entorno agora.');
                    return json;
                });
            })
            .then(function (data) {
                if (id !== request) return;
                fillOptions(data);
                draw(data);
                var feats = data.features || [];
                var frag = doc.createDocumentFragment();
                feats.forEach(function (f) { frag.appendChild(renderItem(f.properties || {}, data.nome)); });
                itemsEl.appendChild(frag);
                setCount(feats.length);

                var raio = formatRaio(data.raio_km);
                var msg = !feats.length
                    ? 'Nada de ' + data.nome + ' em até ' + raio + ' da área.'
                    : data.truncado
                        ? 'Mostrando os ' + feats.length + ' mais perto (há mais em até ' + raio + '; diminua o raio para ver todos).'
                        : feats.length + (feats.length === 1 ? ' item' : ' itens') + ' de ' + data.nome + ' em até ' + raio + '.';
                setStatus(data.aviso ? msg + ' ' + data.aviso : msg, data.aviso ? 'warn' : '');

                if (showChk.checked && !map.hasLayer(group)) map.addLayer(group);
                if (fit && group.getLayers().length) {
                    try { map.fitBounds(group.getBounds(), { padding: [24, 24] }); } catch (e) { /* sem bounds */ }
                }
            })
            .catch(function (err) {
                if (id !== request) return;
                setStatus(err.message || 'Não foi possível buscar o entorno agora.', 'error');
            })
            .then(function () {
                if (id === request) root.classList.remove('is-loading');
            });
    }

    function open() {
        if (loaded) return;
        loaded = true;
        load(true);
    }

    if (tab) tab.addEventListener('click', open);
    baseSel.addEventListener('change', function () { load(true); });
    raioSel.addEventListener('change', function () { load(true); });
    showChk.addEventListener('change', function () {
        if (showChk.checked) map.addLayer(group); else map.removeLayer(group);
    });
    setStatus('');
})(window);
