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
})();
