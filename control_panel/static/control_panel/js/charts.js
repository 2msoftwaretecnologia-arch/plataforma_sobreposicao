// Dicas ao passar o mouse nos gráficos do painel (Armazenamento e Usuários).
(function () {
    'use strict';

    var tip = document.querySelector('.st-tooltip');
    if (!tip) return;

    function showTip(html, clientX, clientY) {
        tip.innerHTML = html;
        tip.hidden = false;
        var w = tip.offsetWidth, h = tip.offsetHeight;
        var x = clientX + 14, y = clientY - h - 12;
        if (x + w > window.innerWidth - 8) x = clientX - w - 14;
        if (y < 8) y = clientY + 16;
        tip.style.transform = 'translate(' + Math.round(x) + 'px,' + Math.round(y) + 'px)';
    }

    function hideTip() { tip.hidden = true; }

    function esc(text) {
        var d = document.createElement('div');
        d.textContent = text;
        return d.innerHTML;
    }

    // ---- Linha/área: régua vertical + valor do dia mais próximo ----
    document.querySelectorAll('.st-time').forEach(function (wrap) {
        var dataEl = document.getElementById(wrap.dataset.chart);
        if (!dataEl) return;
        var points = JSON.parse(dataEl.textContent);
        var svg = wrap.querySelector('svg');
        var hit = wrap.querySelector('.tc-hit');
        var hover = wrap.querySelector('.tc-hover');
        var line = hover.querySelector('line');
        var dot = hover.querySelector('circle');

        function move(evt) {
            var ctm = svg.getScreenCTM();
            if (!ctm) return;
            var pt = svg.createSVGPoint();
            pt.x = evt.clientX; pt.y = evt.clientY;
            var x = pt.matrixTransform(ctm.inverse()).x;
            var best = points[0];
            points.forEach(function (p) { if (Math.abs(p.x - x) < Math.abs(best.x - x)) best = p; });
            line.setAttribute('x1', best.x); line.setAttribute('x2', best.x);
            dot.setAttribute('cx', best.x); dot.setAttribute('cy', best.y);
            hover.removeAttribute('hidden');
            showTip('<span class="tt-label">' + esc(best.label) + '</span><strong>' + esc(best.value) + '</strong>',
                evt.clientX, evt.clientY);
        }

        hit.addEventListener('pointermove', move);
        hit.addEventListener('pointerleave', function () { hover.setAttribute('hidden', ''); hideTip(); });
    });

    // ---- Roscas: destaca a fatia e a linha correspondente da legenda ----
    function setActive(donutId, index) {
        document.querySelectorAll('[data-donut="' + donutId + '"]').forEach(function (el) {
            var slices = el.matches('.st-donut') ? el.querySelectorAll('.d-slice') : [el];
            slices.forEach(function (s) {
                var on = index === null || s.dataset.index === String(index);
                s.classList.toggle('is-dim', !on);
                s.classList.toggle('is-active', index !== null && on);
            });
        });
    }

    document.querySelectorAll('.st-donut').forEach(function (donut) {
        var id = donut.dataset.donut;
        donut.querySelectorAll('.d-slice').forEach(function (slice) {
            slice.addEventListener('pointermove', function (evt) {
                setActive(id, slice.dataset.index);
                showTip('<span class="tt-label">' + esc(slice.dataset.label) + '</span><strong>' +
                    esc(slice.dataset.value) + '</strong> · ' + esc(slice.dataset.percent), evt.clientX, evt.clientY);
            });
            slice.addEventListener('pointerleave', function () { setActive(id, null); hideTip(); });
        });
    });

    document.querySelectorAll('.d-row').forEach(function (row) {
        row.addEventListener('pointerenter', function () { setActive(row.dataset.donut, row.dataset.index); });
        row.addEventListener('pointerleave', function () { setActive(row.dataset.donut, null); });
    });

    // ---- Dica genérica: qualquer elemento com data-tip (ex.: mapa de calor) ----
    document.querySelectorAll('[data-tip]').forEach(function (el) {
        el.addEventListener('pointermove', function (evt) {
            showTip('<span class="tt-label">' + esc(el.dataset.tip) + '</span><strong>' +
                esc(el.dataset.value || '') + '</strong>', evt.clientX, evt.clientY);
        });
        el.addEventListener('pointerleave', hideTip);
    });

    // ---- Mapa dos locais buscados (Leaflet) ----
    var mapEl = document.getElementById('sx-map');
    var mapData = document.getElementById('sx-map-data');
    if (mapEl && mapData && window.L) {
        var pontos = JSON.parse(mapData.textContent);
        var css = getComputedStyle(document.body);
        var corConflito = css.getPropertyValue('--series-2').trim() || '#f47230';
        var corLimpa = css.getPropertyValue('--series-3').trim() || '#00b894';
        var esri = function (s) {
            return 'https://server.arcgisonline.com/ArcGIS/rest/services/' + s + '/MapServer/tile/{z}/{y}/{x}';
        };
        var map = L.map(mapEl, { scrollWheelZoom: false, zoomControl: true, attributionControl: true });
        var fundos = {
            satelite: L.layerGroup([
                L.tileLayer(esri('World_Imagery'), { maxZoom: 18, attribution: 'Esri, Maxar, Earthstar Geographics' }),
                L.tileLayer(esri('Reference/World_Boundaries_and_Places'), { maxZoom: 18 })
            ]),
            mapa: L.layerGroup([
                L.tileLayer(esri('Canvas/World_Light_Gray_Base'), { maxZoom: 16, attribution: 'Esri' }),
                L.tileLayer(esri('Canvas/World_Light_Gray_Reference'), { maxZoom: 16 })
            ])
        };
        var fundoAtual = 'satelite';
        fundos[fundoAtual].addTo(map);

        // Alternador Satélite / Mapa no canto do mapa
        var Alternador = L.Control.extend({
            options: { position: 'topright' },
            onAdd: function () {
                var box = L.DomUtil.create('div', 'sx-basemap');
                box.setAttribute('role', 'group');
                box.setAttribute('aria-label', 'Fundo do mapa');
                [['satelite', 'Satélite'], ['mapa', 'Mapa']].forEach(function (op) {
                    var btn = L.DomUtil.create('button', op[0] === fundoAtual ? 'active' : '', box);
                    btn.type = 'button';
                    btn.textContent = op[1];
                    btn.setAttribute('aria-pressed', op[0] === fundoAtual ? 'true' : 'false');
                    L.DomEvent.on(btn, 'click', function (e) {
                        L.DomEvent.stop(e);
                        if (op[0] === fundoAtual) return;
                        map.removeLayer(fundos[fundoAtual]);
                        fundoAtual = op[0];
                        fundos[fundoAtual].addTo(map);
                        box.querySelectorAll('button').forEach(function (b) {
                            var on = b === btn;
                            b.classList.toggle('active', on);
                            b.setAttribute('aria-pressed', on ? 'true' : 'false');
                        });
                    });
                });
                L.DomEvent.disableClickPropagation(box);
                return box;
            }
        });
        map.addControl(new Alternador());
        map.on('click', function () { map.scrollWheelZoom.enable(); });
        map.on('mouseout', function () { map.scrollWheelZoom.disable(); });

        // Janela do clique: as buscas daquele lugar, cada uma com o link para o resultado.
        var escAttr = function (t) { return esc(t).replace(/"/g, '&quot;'); };
        var popupBuscas = function (p) {
            var itens = (p.buscas || []).map(function (b) {
                var res = b.conflitos
                    ? '<span class="sx-pop-res is-conflito">' + b.conflitos + (b.conflitos === 1 ? ' conflito' : ' conflitos') + '</span>'
                    : '<span class="sx-pop-res is-limpa">Sem conflito</span>';
                return '<li><div class="sx-pop-info"><strong title="' + escAttr(b.alvo) + '">' + esc(b.alvo) + '</strong>' +
                    '<small>' + esc(b.quem) + ' · ' + esc(b.quando) + '</small>' + res + '</div>' +
                    '<a class="sx-pop-open" href="' + escAttr(b.url) + '">Ver resultado</a></li>';
            }).join('');
            var resto = p.n - (p.buscas || []).length;
            return '<div class="sx-pop"><div class="sx-pop-head"><strong>' + esc(p.municipio) + '</strong>' +
                '<span>' + p.n + (p.n === 1 ? ' busca' : ' buscas') + ' aqui</span></div>' +
                '<ul>' + itens + '</ul>' +
                (resto > 0 ? '<p class="sx-pop-more">e mais ' + resto + (resto === 1 ? ' busca antiga' : ' buscas antigas') +
                    ' — veja no histórico abaixo</p>' : '') + '</div>';
        };

        var bounds = [];
        pontos.sort(function (a, b) { return b.n - a.n; }).forEach(function (p) {
            var cor = p.conflito > 0 ? corConflito : corLimpa;
            var marker = L.circleMarker([p.lat, p.lon], {
                radius: 6 + Math.sqrt(p.n) * 3,
                color: '#ffffff', weight: 2, fillColor: cor, fillOpacity: 0.82
            }).addTo(map);
            marker.bindTooltip(
                '<strong>' + esc(p.municipio) + '</strong><br>' +
                p.n + (p.n === 1 ? ' busca' : ' buscas') +
                (p.conflito ? ' · ' + p.conflito + ' com conflito' : ' · sem conflito') +
                '<br><span class="sx-map-tip-date">Última: ' + esc(p.ultima) + '</span>',
                { direction: 'top', offset: [0, -4], className: 'sx-map-tip' }
            );
            marker.bindPopup(popupBuscas(p), { className: 'sx-map-pop', maxWidth: 340, minWidth: 260 });
            marker.on('popupopen', function () { marker.closeTooltip(); });
            bounds.push([p.lat, p.lon]);
        });
        if (bounds.length === 1) map.setView(bounds[0], 10);
        else map.fitBounds(bounds, { padding: [28, 28], maxZoom: 11 });
    }
})();
