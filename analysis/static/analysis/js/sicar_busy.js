/*
 * Aviso flutuante "Consultando o SICAR…" enquanto alguma chamada que passa
 * pela API do SICAR (WFS/WMS ao vivo) está em andamento: imagens do CAR de
 * MA, PI, BA..., clique num imóvel, busca por número do CAR ou por ponto.
 *
 *   var done = SicarBusy.start('Buscando o imóvel no SICAR…');  ...  done();
 *   SicarBusy.track(fetch(...));            // some quando a promise termina
 *   SicarBusy.watchTiles(leafletTileLayer); // enquanto os tiles carregam
 *
 * Só aparece se a espera passar de SHOW_DELAY (o que vem do cache não pisca)
 * e avisa que o SICAR está lento depois de SLOW_AFTER.
 */
(function (global) {
    'use strict';

    var SHOW_DELAY = 350;
    var SLOW_AFTER = 10000;
    var DEFAULT_TEXT = 'Consultando o SICAR…';
    var SLOW_TEXT = 'O SICAR está demorando para responder. Aguarde…';

    var CSS = [
        '.sicar-busy{position:fixed;left:50%;bottom:34px;z-index:2000;display:flex;align-items:center;gap:10px;',
        'max-width:calc(100vw - 32px);padding:9px 16px 9px 12px;border-radius:999px;',
        'background:rgba(18,39,26,.92);color:#fff;box-shadow:0 6px 22px rgba(0,0,0,.32);',
        'font:600 13px/1.3 Inter,system-ui,-apple-system,"Segoe UI",sans-serif;pointer-events:none;',
        'opacity:0;transform:translate(-50%,10px);transition:opacity .2s ease,transform .2s ease}',
        '.sicar-busy.is-on{opacity:1;transform:translate(-50%,0)}',
        '.sicar-busy.is-slow{background:rgba(92,62,8,.94)}',
        '.sicar-busy-spin{flex-shrink:0;width:16px;height:16px;border-radius:50%;',
        'border:2.5px solid rgba(255,255,255,.25);border-top-color:#e8c25a;animation:sicarBusySpin .8s linear infinite}',
        '.sicar-busy-text{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
        '@keyframes sicarBusySpin{to{transform:rotate(360deg)}}',
        '@media (prefers-reduced-motion:reduce){.sicar-busy{transition:none}',
        '.sicar-busy-spin{animation-duration:2.4s}}'
    ].join('');

    var box = null, textEl = null;
    var jobs = [];          // { text } das consultas em andamento
    var showTimer = null, slowTimer = null;

    function ensureBox() {
        if (box) return;
        var style = document.createElement('style');
        style.textContent = CSS;
        document.head.appendChild(style);
        box = document.createElement('div');
        box.className = 'sicar-busy';
        box.setAttribute('role', 'status');
        box.setAttribute('aria-live', 'polite');
        box.hidden = true;
        var spin = document.createElement('span');
        spin.className = 'sicar-busy-spin';
        spin.setAttribute('aria-hidden', 'true');
        textEl = document.createElement('span');
        textEl.className = 'sicar-busy-text';
        box.appendChild(spin);
        box.appendChild(textEl);
        document.body.appendChild(box);
    }

    function currentText() {
        // A consulta mais recente manda no texto.
        return (jobs.length && jobs[jobs.length - 1].text) || DEFAULT_TEXT;
    }

    function show() {
        showTimer = null;
        if (!jobs.length || !document.body) return;
        ensureBox();
        textEl.textContent = currentText();
        box.hidden = false;
        // Um quadro depois, para a transição de entrada acontecer.
        global.requestAnimationFrame(function () { if (jobs.length) box.classList.add('is-on'); });
        slowTimer = global.setTimeout(function () {
            if (!jobs.length) return;
            box.classList.add('is-slow');
            textEl.textContent = SLOW_TEXT;
        }, SLOW_AFTER);
    }

    function hide() {
        global.clearTimeout(showTimer);
        global.clearTimeout(slowTimer);
        showTimer = slowTimer = null;
        if (!box) return;
        box.classList.remove('is-on', 'is-slow');
        box.hidden = true;
    }

    function start(text) {
        var job = { text: text || DEFAULT_TEXT };
        jobs.push(job);
        if (box && !box.hidden) {
            if (!box.classList.contains('is-slow')) textEl.textContent = currentText();
        } else if (!showTimer) {
            showTimer = global.setTimeout(show, SHOW_DELAY);
        }
        var finished = false;
        return function done() {
            if (finished) return;
            finished = true;
            var i = jobs.indexOf(job);
            if (i >= 0) jobs.splice(i, 1);
            if (!jobs.length) hide();
            else if (box && !box.hidden && !box.classList.contains('is-slow')) textEl.textContent = currentText();
        };
    }

    function track(promise, text) {
        var done = start(text);
        Promise.resolve(promise).then(done, done);
        return promise;
    }

    // Camada de tiles do Leaflet: aviso do 'loading' até o 'load' (ou até a
    // camada sair do mapa no meio do carregamento).
    function watchTiles(layer, text) {
        var done = null;
        function stop() { if (done) { done(); done = null; } }
        layer.on('loading', function () { if (!done) done = start(text); });
        layer.on('load remove', stop);
        return layer;
    }

    global.SicarBusy = { start: start, track: track, watchTiles: watchTiles };
})(window);
