/* Swarm intro — played once right after login.
 * It opens with "powered by" and the 2M Software logo drawn by hundreds of cursors;
 * the logo breaks apart and a few of those cursors go on to "rebuild" what is on
 * screen: dragging boxes, typing text, placing media and Alt-dragging duplicates.
 * The real elements are only hidden with `visibility`, so layout and page scripts
 * are never affected. Esc / "Pular" skips; "Não mostrar mais" turns it off for good.
 *
 * TerraView: veio do CRM (crm_Agropassos/static/js/swarm-intro.js). Aqui ele só
 * começa quando a tela de carregamento (_boot_splash.html) sai, já com o mapa
 * pronto, e ao terminar dispara `terraview:intro-fim` (o tour guiado espera).
 */
(function () {
    'use strict';

    var root = document.documentElement;
    if (!root.classList.contains('swarm-pending')) return;

    var script = document.currentScript;
    var userName = (script && script.dataset.userName) || 'Você';

    var MAX_ITEMS = 90;
    var BUILD_MS = 2600;          // target duration of the build phase (TerraView: metade do CRM, cursores mais rápidos)
    var WATCHDOG_MS = 20000;      // hard stop, whatever happens (logo ~4s + build)
    var COLORS = ['#2f855a', '#7c3aed', '#2563eb', '#db2777', '#ea580c', '#0891b2', '#ca8a04', '#dc2626', '#4f46e5', '#059669'];
    var LABELS = ['Mapa', 'Imagens', 'CAR', 'Camadas', 'Análise', 'Visão 3D', 'Desenho', 'Relatório', 'Busca'];

    function store(key, value) {
        try {
            if (value === undefined) return localStorage.getItem(key);
            localStorage.setItem(key, value);
        } catch (e) { return null; }
    }

    var aborted = false;
    var finished = false;
    var layer, items = [], cursors = [];

    /* ---------- helpers ---------- */

    function rand(a, b) { return a + Math.random() * (b - a); }
    function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
    function easeInOut(t) { return t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; }
    function easeOut(t) { return 1 - Math.pow(1 - t, 3); }
    function el(tag, cls, parent) {
        var n = document.createElement(tag);
        if (cls) n.className = cls;
        if (parent) parent.appendChild(n);
        return n;
    }
    function wait(ms) {
        return new Promise(function (res) { setTimeout(res, aborted ? 0 : ms); });
    }
    function tween(ms, fn, ease) {
        ease = ease || easeInOut;
        return new Promise(function (res) {
            if (aborted) return res();
            var t0 = performance.now();
            function step(now) {
                if (aborted) return res();
                var p = Math.min(1, (now - t0) / ms);
                fn(ease(p));
                if (p < 1) requestAnimationFrame(step); else res();
            }
            requestAnimationFrame(step);
        });
    }

    /* ---------- sound (Web Audio, synthesized, no files) ---------- */

    var Sound = {
        ctx: null,
        muted: store('swarmIntroMuted') === '1',
        init: function () {
            try {
                var AC = window.AudioContext || window.webkitAudioContext;
                if (!AC) return;
                this.ctx = new AC();
                this.master = this.ctx.createGain();
                this.master.gain.value = .55;
                this.master.connect(this.ctx.destination);
                var len = this.ctx.sampleRate;
                this.noiseBuf = this.ctx.createBuffer(1, len, this.ctx.sampleRate);
                var d = this.noiseBuf.getChannelData(0);
                for (var i = 0; i < len; i++) d[i] = Math.random() * 2 - 1;
                if (this.ctx.state === 'suspended') this.ctx.resume().catch(function () {});
            } catch (e) { this.ctx = null; }
        },
        ok: function () { return this.ctx && !this.muted && this.ctx.state === 'running'; },
        out: function (pan, when) {
            var g = this.ctx.createGain();
            if (this.ctx.createStereoPanner) {
                var p = this.ctx.createStereoPanner();
                p.pan.value = clamp(pan || 0, -1, 1);
                g.connect(p); p.connect(this.master);
            } else g.connect(this.master);
            return g;
        },
        noise: function (dur, freq, q, vol, pan) {
            if (!this.ok()) return;
            var t = this.ctx.currentTime;
            var src = this.ctx.createBufferSource();
            src.buffer = this.noiseBuf;
            var f = this.ctx.createBiquadFilter();
            f.type = 'bandpass'; f.frequency.value = freq; f.Q.value = q;
            var g = this.out(pan);
            g.gain.setValueAtTime(vol, t);
            g.gain.exponentialRampToValueAtTime(.0001, t + dur);
            src.connect(f); f.connect(g);
            src.start(t, Math.random() * .8, dur + .02);
        },
        click: function (pan) { this.noise(.035, 2600, 1.4, .3, pan); this.noise(.05, 420, 1, .12, pan); },
        key: function (pan) { this.noise(.028, rand(3200, 4600), 2.2, .14, pan); this.noise(.04, rand(260, 360), 1.2, .09, pan); },
        snap: function (pan) { this.noise(.02, 5200, 3, .22, pan); },
        // E major pentatonic, quantized to an eighth-note grid (~160 bpm).
        SCALE: [329.63, 369.99, 415.30, 493.88, 554.37, 659.25, 739.99, 830.61, 987.77, 1108.73],
        tone: function (freq, when, vol, decay, pan) {
            var o = this.ctx.createOscillator(), o2 = this.ctx.createOscillator();
            var g = this.out(pan);
            o.type = 'sine'; o.frequency.value = freq;
            o2.type = 'sine'; o2.frequency.value = freq * 3.01;
            var g2 = this.ctx.createGain(); g2.gain.value = .18;
            o.connect(g); o2.connect(g2); g2.connect(g);
            g.gain.setValueAtTime(.0001, when);
            g.gain.exponentialRampToValueAtTime(vol, when + .008);
            g.gain.exponentialRampToValueAtTime(.0001, when + decay);
            o.start(when); o2.start(when); o.stop(when + decay + .05); o2.stop(when + decay + .05);
        },
        note: function (x01, pan) {
            if (!this.ok()) return;
            var grid = .1875, t = this.ctx.currentTime;
            var when = Math.ceil(t / grid) * grid + .01;
            var idx = clamp(Math.round(x01 * (this.SCALE.length - 1)), 0, this.SCALE.length - 1);
            this.tone(this.SCALE[idx], when, .09, 1.4, pan);
        },
        arpeggio: function () {
            if (!this.ok()) return;
            var t = this.ctx.currentTime + .02, self = this;
            [0, 2, 4, 5, 7].forEach(function (n, i) { self.tone(self.SCALE[n], t + i * .07, .07, 1, (i - 2) / 3); });
        },
        chord: function () {
            if (!this.ok()) return;
            var t = this.ctx.currentTime + .02, self = this;
            [0, 3, 5].forEach(function (n) { self.tone(self.SCALE[n], t, .06, 2.2, 0); });
        }
    };

    /* ---------- snapshot: what is on screen becomes a list of build tasks ---------- */

    var SKIP_TAGS = { SCRIPT: 1, STYLE: 1, LINK: 1, META: 1, TEMPLATE: 1, NOSCRIPT: 1, BR: 1 };
    var MEDIA_TAGS = { IMG: 1, svg: 1, SVG: 1, CANVAS: 1, VIDEO: 1, IFRAME: 1, PICTURE: 1, OBJECT: 1, EMBED: 1 };
    var CONTROL_TAGS = { INPUT: 1, TEXTAREA: 1, SELECT: 1, BUTTON: 1 };

    function transparent(color) {
        return !color || color === 'transparent' || /rgba\([^)]*,\s*0\)$/.test(color);
    }
    function hasOwnText(node) {
        for (var c = node.firstChild; c; c = c.nextSibling) {
            if (c.nodeType === 3 && c.nodeValue.trim()) return true;
        }
        return false;
    }
    function classify(node, cs) {
        if (MEDIA_TAGS[node.tagName] || node.classList.contains('leaflet-container')) return 'media';
        if (cs.backgroundImage && cs.backgroundImage.indexOf('url(') !== -1) return 'media';
        var boxy = !transparent(cs.backgroundColor) || cs.boxShadow !== 'none' ||
            (parseFloat(cs.borderTopWidth) > 0 && !transparent(cs.borderTopColor) && cs.borderTopStyle !== 'none') ||
            (parseFloat(cs.borderLeftWidth) > 0 && !transparent(cs.borderLeftColor) && cs.borderLeftStyle !== 'none');
        if (boxy || CONTROL_TAGS[node.tagName]) return 'box';
        if (hasOwnText(node)) return 'text';
        return null;
    }

    function snapshot() {
        var vw = innerWidth, vh = innerHeight, found = [];
        function walk(parent, depth) {
            for (var node = parent.firstElementChild; node; node = node.nextElementSibling) {
                if (SKIP_TAGS[node.tagName] || node === layer || node.id === 'boot-splash') continue;
                var cs = getComputedStyle(node);
                if (cs.display === 'none' || cs.visibility !== 'visible' || parseFloat(cs.opacity) === 0) continue;
                var r = node.getBoundingClientRect();
                var kind = classify(node, cs);
                if (kind && r.width >= 4 && r.height >= 4 && r.bottom > 0 && r.right > 0 && r.top < vh && r.left < vw) {
                    found.push({ el: node, kind: kind, top: r.top, left: r.left, area: r.width * r.height, depth: depth });
                }
                // TerraView: a barra de desenho, Comparar e o painel Desenhos/Imagem/Temáticas
                // são controles do Leaflet, dentro do mapa. Entra só neles (não nos tiles),
                // para os cursores montarem cada um depois do mapa.
                var controls = node.classList.contains('leaflet-container') &&
                    node.querySelector(':scope > .leaflet-control-container');
                if (controls) walk(controls, depth + 1);
                else if (kind !== 'media' && !CONTROL_TAGS[node.tagName]) walk(node, depth + 1);
            }
        }
        walk(document.body, 0);

        // Too many? Keep the biggest pieces; small ones appear together with their parent.
        if (found.length > MAX_ITEMS) {
            found.sort(function (a, b) { return b.area - a.area; });
            found = found.slice(0, MAX_ITEMS);
        }
        var byEl = new Map();
        found.forEach(function (it) { byEl.set(it.el, it); });
        found.forEach(function (it) {
            for (var p = it.el.parentElement; p && p !== document.body; p = p.parentElement) {
                if (byEl.has(p)) { it.parent = byEl.get(p); break; }
            }
            // Repeated sibling (same tag + classes + size) → Alt-drag duplicate of the previous one.
            var prev = it.el.previousElementSibling;
            var master = prev && byEl.get(prev);
            if (master && it.kind !== 'media' && prev.tagName === it.el.tagName && prev.className === it.el.className) {
                var a = prev.getBoundingClientRect(), b = it.el.getBoundingClientRect();
                if (Math.abs(a.width - b.width) < 6 && Math.abs(a.height - b.height) < 6) it.master = master;
            }
        });
        // Top-down, parents before children.
        found.sort(function (a, b) {
            return (Math.floor(a.top / 90) - Math.floor(b.top / 90)) || (a.depth - b.depth) || (a.left - b.left);
        });
        return found;
    }

    /* ---------- cursors ---------- */

    var SVG_ARROW = '<svg class="swarm-c-arrow" width="20" height="22" viewBox="0 0 20 22"><path d="M2 2 L2 18 L6.5 14 L9.5 20.5 L12.5 19.2 L9.6 12.8 L15.5 12.6 Z" fill="var(--c)" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>';
    var SVG_CROSS = '<svg class="swarm-c-cross" width="22" height="22" viewBox="0 0 22 22"><path d="M11 1v20M1 11h20" stroke="#fff" stroke-width="3.4"/><path d="M11 1v20M1 11h20" stroke="var(--c)" stroke-width="1.5"/></svg>';
    var SVG_IBEAM = '<svg class="swarm-c-ibeam" width="12" height="22" viewBox="0 0 12 22"><path d="M2 1.5h8M2 20.5h8M6 1.5v19" stroke="#fff" stroke-width="3.4" stroke-linecap="round"/><path d="M2 1.5h8M2 20.5h8M6 1.5v19" stroke="var(--c)" stroke-width="1.5" stroke-linecap="round"/></svg>';

    function makeCursor(i) {
        var color = COLORS[i % COLORS.length];
        var node = el('div', 'swarm-cursor', layer);
        node.style.setProperty('--c', color);
        node.dataset.mode = 'arrow';
        node.innerHTML = SVG_ARROW + SVG_CROSS + SVG_IBEAM;
        var tag = el('span', 'swarm-tag', node);
        tag.style.background = color;
        tag.textContent = i === 0 ? userName : LABELS[(i - 1) % LABELS.length];
        var c = { node: node, color: color, x: innerWidth / 2, y: innerHeight / 2 };
        place(c, c.x, c.y);
        return c;
    }
    function place(c, x, y) {
        c.x = x; c.y = y;
        c.node.style.transform = 'translate(' + x.toFixed(1) + 'px,' + y.toFixed(1) + 'px)';
    }
    function pan(x) { return (x / innerWidth) * 1.6 - .8; }

    // Curved, slightly organic flight from the current spot to (x, y).
    function moveTo(c, x, y, ms) {
        var x0 = c.x, y0 = c.y, dx = x - x0, dy = y - y0;
        var bend = rand(-.25, .25);
        var cx = x0 + dx / 2 - dy * bend, cy = y0 + dy / 2 + dx * bend;
        return tween(ms, function (t) {
            var u = 1 - t;
            place(c, u * u * x0 + 2 * u * t * cx + t * t * x, u * u * y0 + 2 * u * t * cy + t * t * y);
        });
    }
    function press(c, down) {
        c.node.classList.toggle('is-pressed', down);
        if (down) Sound.click(pan(c.x));
    }

    /* ---------- build tasks ---------- */

    function reveal(it, anim) {
        it.el.classList.remove('swarm-hide');
        it.el.classList.add('swarm-show', anim);
        it.done = true;
    }
    function selection(c, cls) {
        var s = el('div', 'swarm-select' + (cls ? ' ' + cls : ''), layer);
        s.style.setProperty('--c', c.color);
        return s;
    }
    function badge(c, cls) {
        var b = el('div', 'swarm-badge' + (cls ? ' ' + cls : ''), layer);
        b.style.setProperty('--c', c.color);
        return b;
    }
    function setBox(n, x, y, w, h) {
        n.style.left = x + 'px'; n.style.top = y + 'px';
        n.style.width = Math.max(0, w) + 'px'; n.style.height = Math.max(0, h) + 'px';
    }
    function fadeOut(nodes) {
        nodes.forEach(function (n) { n.classList.add('is-gone'); });
        setTimeout(function () { nodes.forEach(function (n) { n.remove(); }); }, 300);
    }
    function visibleRect(it) {
        var r = it.el.getBoundingClientRect();
        var x = clamp(r.left, 0, innerWidth), y = clamp(r.top, 0, innerHeight);
        return { x: x, y: y, w: clamp(r.right, 0, innerWidth) - x, h: clamp(r.bottom, 0, innerHeight) - y, fullW: r.width, fullH: r.height };
    }

    async function drawBox(c, it, T) {
        var r = visibleRect(it);
        c.node.dataset.mode = 'arrow';
        await moveTo(c, r.x, r.y, T * .32);
        c.node.dataset.mode = 'cross';
        press(c, true);
        var s = selection(c, it.kind === 'media' ? 'is-media' : '');
        var b = badge(c);
        await tween(T * .42, function (t) {
            var w = r.w * t, h = r.h * t;
            setBox(s, r.x, r.y, w, h);
            place(c, r.x + w, r.y + h);
            b.style.left = (r.x + w + 8) + 'px';
            b.style.top = (r.y + h + 8) + 'px';
            b.textContent = Math.round(r.fullW * t) + ' × ' + Math.round(r.fullH * t);
        }, easeOut);
        press(c, false);
        reveal(it, it.kind === 'media' ? 'swarm-sweep' : 'swarm-fade');
        if (Math.random() < .55 || it.kind === 'media') Sound.note(r.x / innerWidth, pan(c.x));
        await wait(T * .14);
        fadeOut([s, b]);
    }

    async function typeText(c, it, T) {
        var r = visibleRect(it);
        var lineH = Math.min(r.h, parseFloat(getComputedStyle(it.el).lineHeight) || 18);
        c.node.dataset.mode = 'arrow';
        await moveTo(c, r.x, r.y + lineH / 2, T * .3);
        c.node.dataset.mode = 'ibeam';
        press(c, true); press(c, false);
        var caret = el('div', 'swarm-caret', layer);
        caret.style.setProperty('--c', c.color);
        caret.style.height = lineH + 'px';
        caret.style.top = r.y + 'px';
        var ms = T * .6;
        it.el.style.setProperty('--swarm-wipe-ms', Math.round(ms) + 'ms');
        reveal(it, 'swarm-wipe');
        var lastKey = 0;
        await tween(ms, function (t) {
            var x = r.x + r.w * t;
            caret.style.left = x + 'px';
            place(c, x + 4, r.y + lineH / 2 + 4);
            var now = performance.now();
            if (now - lastKey > rand(38, 70)) { lastKey = now; Sound.key(pan(x)); }
        }, function (t) { return t; });
        await wait(T * .1);
        caret.remove();
    }

    async function duplicate(c, it, T) {
        var m = it.master.el.getBoundingClientRect(), r = it.el.getBoundingClientRect();
        c.node.dataset.mode = 'arrow';
        await moveTo(c, m.left + m.width / 2, m.top + m.height / 2, T * .28);
        press(c, true);
        var src = selection(c);
        setBox(src, m.left, m.top, m.width, m.height);
        var ghost = selection(c, 'is-ghost');
        var gap = badge(c, 'is-gap');
        var alt = badge(c);
        alt.textContent = 'Alt';
        var dx = r.left - m.left, dy = r.top - m.top;
        await tween(T * .45, function (t) {
            var gx = m.left + dx * t, gy = m.top + dy * t;
            setBox(ghost, gx, gy, m.width, m.height);
            place(c, gx + m.width / 2, gy + m.height / 2);
            alt.style.left = (gx + m.width / 2 + 16) + 'px';
            alt.style.top = (gy + m.height / 2 + 26) + 'px';
            var vertical = Math.abs(dy) >= Math.abs(dx);
            var space = Math.max(0, Math.round((vertical ? Math.abs(dy) - m.height : Math.abs(dx) - m.width) * (t > .98 ? 1 : t)));
            gap.textContent = space + ' px';
            gap.style.left = (vertical ? gx + m.width + 8 : gx - 30) + 'px';
            gap.style.top = (vertical ? gy - 14 : gy + m.height + 6) + 'px';
        }, easeOut);
        press(c, false);
        Sound.snap(pan(c.x));
        reveal(it, 'swarm-fade');
        if (Math.random() < .4) Sound.note(r.left / innerWidth, pan(c.x));
        await wait(T * .12);
        fadeOut([src, ghost, gap, alt]);
    }

    function nextTask(c) {
        var best = null, bestD = Infinity, seen = 0;
        for (var i = 0; i < items.length && seen < 5; i++) {
            var it = items[i];
            if (it.taken) continue;
            if ((it.parent && !it.parent.done) || (it.master && !it.master.done)) continue;
            seen++;
            var d = Math.hypot(it.left - c.x, it.top - c.y);
            if (d < bestD) { bestD = d; best = it; }
        }
        return best;
    }

    async function worker(c, T) {
        while (!aborted) {
            var it = nextTask(c);
            if (!it) {
                if (items.every(function (x) { return x.taken; })) return;
                await wait(50);
                continue;
            }
            it.taken = true;
            var jitter = T * rand(.85, 1.15);
            if (it.master) await duplicate(c, it, jitter);
            else if (it.kind === 'text') await typeText(c, it, jitter);
            else await drawBox(c, it, jitter);
            it.done = true;
        }
    }

    /* ---------- intro: "powered by" + 2M Software logo made of cursors ---------- */

    // "2M" glyph from the 2M Software brand (logo-2m-sigla.svg), viewBox 3 3 288 157.
    var LOGO_2M = 'M3.04 159.89C2.61 159.72 2.87 159.29 4.21 157.95C4.96 157.19 6.67 155.41 7.99 153.99C9.31 152.58 11.23 150.55 12.24 149.48C13.25 148.42 14.95 146.63 16 145.50C17.05 144.37 18.18 143.17 18.50 142.83C19.50 141.79 23 137.92 24.92 135.73C25.47 135.11 26.11 134.40 26.35 134.17C26.59 133.94 27.33 133.11 28 132.33C28.67 131.55 29.27 130.88 29.33 130.83C29.52 130.70 31.55 128.34 31.93 127.81C32.13 127.55 32.81 126.75 33.46 126.04C34.11 125.33 35.23 124.03 35.95 123.15C36.66 122.26 37.81 120.87 38.50 120.05C39.19 119.22 40.05 118.16 40.42 117.67C40.78 117.19 41.60 116.19 42.22 115.44C42.85 114.69 43.60 113.75 43.88 113.33C44.16 112.92 44.70 112.21 45.08 111.75C45.46 111.29 45.88 110.76 46.01 110.56C46.14 110.37 47.04 109.17 48 107.90C48.96 106.64 49.86 105.44 50 105.24C50.36 104.71 51.58 103.02 52.16 102.25C52.43 101.88 52.81 101.32 53 101.00C53.19 100.68 53.64 100 54.01 99.50C54.73 98.52 55.50 97.37 56.52 95.75C56.87 95.20 57.29 94.56 57.46 94.33C57.63 94.10 58.09 93.35 58.50 92.67C58.90 91.98 59.34 91.28 59.49 91.11C59.63 90.94 59.95 90.45 60.19 90.03C61.27 88.16 62.61 85.78 62.95 85.14C63.16 84.76 63.47 84.29 63.64 84.10C63.82 83.91 64.05 83.47 64.16 83.13C64.27 82.78 64.43 82.46 64.52 82.40C64.61 82.35 64.87 81.92 65.09 81.44C65.31 80.97 65.56 80.47 65.65 80.33C65.73 80.20 66.34 78.96 67 77.58C67.66 76.21 68.27 74.97 68.35 74.83C68.44 74.70 68.66 74.25 68.85 73.83C69.03 73.42 69.37 72.71 69.59 72.25C69.82 71.79 70 71.29 70 71.14C70 70.99 70.21 70.46 70.47 69.97C70.73 69.48 70.99 68.82 71.06 68.51C71.12 68.19 71.28 67.82 71.40 67.68C71.53 67.53 71.76 66.97 71.92 66.42C72.08 65.87 72.35 65.18 72.52 64.89C72.70 64.61 72.92 63.93 73.02 63.40C73.12 62.86 73.33 62.16 73.50 61.84C73.66 61.51 73.89 60.80 74 60.25C74.11 59.70 74.38 58.84 74.59 58.33C74.80 57.83 75.02 57.04 75.09 56.58C75.16 56.12 75.35 55.38 75.53 54.93C75.70 54.49 75.92 53.59 76.01 52.93C76.18 51.69 76.30 51.07 76.73 49.00C77.06 47.41 77.50 41.68 77.50 38.98C77.50 36.48 76.94 31.24 76.58 30.39C76.44 30.05 76.22 29.26 76.09 28.63C75.95 27.99 75.69 27.23 75.51 26.93C75.32 26.62 75.17 26.27 75.16 26.15C75.16 25.88 74.73 25 73.92 23.58C73.60 23.03 73.14 22.19 72.90 21.71C72.66 21.22 71.62 19.87 70.59 18.71C68.87 16.75 67.99 15.94 66.16 14.58C65.79 14.31 65.24 13.89 64.95 13.66C64.66 13.42 63.74 12.91 62.92 12.51C62.09 12.12 60.97 11.58 60.43 11.32C59.89 11.05 59.35 10.83 59.23 10.83C59.11 10.83 58.54 10.65 57.96 10.43C57.39 10.21 56.39 9.94 55.75 9.83C55.11 9.72 54.32 9.51 54 9.38C52.44 8.73 42.41 8.65 40.17 9.27C39.66 9.41 38.61 9.66 37.83 9.83C37.05 10 36 10.33 35.50 10.57C35 10.80 34.48 11 34.35 11.00C34.22 11 33.51 11.30 32.77 11.68C29.97 13.08 29.64 13.28 28.08 14.57C27.81 14.79 27.28 15.23 26.91 15.53C25.91 16.36 23.32 19.19 22.65 20.20C22.32 20.68 21.91 21.30 21.74 21.56C20.92 22.77 19 26.50 19 26.87C19 27.01 18.82 27.39 18.59 27.72C18.37 28.05 18.11 28.72 18.02 29.20C17.93 29.69 17.70 30.50 17.50 31.00C17.30 31.50 17.07 32.32 16.98 32.83C16.89 33.34 16.64 34.35 16.42 35.08C16.21 35.82 15.98 37.16 15.92 38.07C15.86 38.97 15.71 40.40 15.58 41.23C15.09 44.57 15.13 51.37 15.66 54.50C15.75 55 15.90 56.35 16.01 57.49C16.22 59.90 16.17 60 14.84 60.00C13.41 59.99 13.29 59.84 13.05 57.67C12.93 56.62 12.69 55.30 12.51 54.75C12.34 54.20 12.11 53.01 12 52.10C11.89 51.20 11.69 50.15 11.56 49.77C11.43 49.39 11.17 48.05 10.99 46.79C10.81 45.52 10.55 44.25 10.43 43.95C10.30 43.66 10.11 42.64 10.01 41.70C9.90 40.76 9.67 39.53 9.49 38.97C9.31 38.42 9.09 37.28 8.99 36.44C8.90 35.60 8.68 34.43 8.50 33.83C8.33 33.24 8.11 32.11 8.01 31.33C7.91 30.54 7.72 29.49 7.58 28.99C7.44 28.49 7.22 27.30 7.09 26.33C6.96 25.37 6.70 24.10 6.51 23.50C6.05 22.03 6.07 21.51 6.64 20.73C7.60 19.42 11.20 16.10 13.45 14.45C13.80 14.20 14.36 13.78 14.69 13.53C15.03 13.29 15.51 12.95 15.78 12.80C16.04 12.64 16.73 12.21 17.31 11.84C17.89 11.47 18.42 11.17 18.48 11.17C18.55 11.17 18.93 10.96 19.34 10.70C19.75 10.44 20.33 10.14 20.63 10.04C20.93 9.93 21.38 9.70 21.63 9.53C21.88 9.36 22.38 9.12 22.75 9.00C23.12 8.88 23.62 8.65 23.86 8.48C24.11 8.30 24.56 8.11 24.86 8.05C25.17 7.99 25.87 7.73 26.42 7.47C26.97 7.21 27.57 7 27.75 7.00C27.93 7 28.50 6.80 29 6.57C29.50 6.33 30.34 6.07 30.85 5.99C31.37 5.90 32.12 5.69 32.52 5.51C32.92 5.33 33.66 5.14 34.17 5.07C34.67 5.01 35.83 4.78 36.75 4.56C37.67 4.34 39.35 4.09 40.50 3.99C41.65 3.90 43 3.75 43.50 3.65C46.13 3.16 55.60 3.17 58.04 3.66C58.47 3.75 59.88 3.90 61.17 3.99C62.45 4.08 64.31 4.34 65.30 4.57C66.28 4.79 67.57 5.05 68.17 5.14C68.76 5.23 69.70 5.45 70.25 5.63C70.80 5.81 71.70 6.07 72.25 6.22C72.80 6.36 73.89 6.71 74.67 7.00C75.45 7.29 76.50 7.68 77 7.86C77.50 8.04 78.75 8.60 79.76 9.10C80.78 9.59 81.69 10 81.79 10.00C81.89 10 82.19 10.17 82.45 10.38C82.70 10.59 83.48 11.10 84.17 11.51C84.85 11.91 85.79 12.53 86.25 12.88C86.71 13.24 87.50 13.83 88 14.21C88.95 14.92 90.92 16.87 92.75 18.92C94.37 20.73 96.43 23.91 97.24 25.83C97.37 26.15 97.59 26.60 97.73 26.83C98.16 27.57 98.79 29.23 99 30.17C99.12 30.67 99.35 31.35 99.51 31.68C99.67 32.01 99.89 32.91 100 33.68C100.10 34.45 100.29 35.42 100.42 35.83C101.05 37.85 101.01 45.44 100.35 48.16C100.16 48.93 99.96 50.02 99.90 50.57C99.84 51.13 99.69 51.78 99.57 52.01C99.45 52.25 99.23 53.07 99.07 53.85C98.92 54.62 98.68 55.46 98.55 55.72C98.42 55.98 98.14 56.70 97.93 57.31C96.86 60.37 95.96 62.55 95.37 63.50C95.17 63.82 95 64.16 95 64.25C95 64.34 94.88 64.64 94.73 64.92C94.58 65.19 94.07 66.17 93.59 67.08C93.11 68 92.54 69.03 92.32 69.36C92.10 69.70 91.69 70.36 91.42 70.83C90.10 73.09 88.17 76.04 85.92 79.26C85.16 80.34 83.85 82.08 82.92 83.25C82.46 83.82 81.63 84.88 81.08 85.59C78.75 88.62 72.70 95.54 68.43 100.08C64.70 104.04 48.62 120.03 45.90 122.49C45.05 123.26 39.80 128.26 36.50 131.43C35.45 132.45 33.91 133.91 33.09 134.68C32.27 135.45 30.30 137.36 28.72 138.91C27.14 140.47 25.65 141.84 25.41 141.96C24.87 142.24 24.91 142.86 25.47 142.99C25.68 143.04 36.07 143.05 48.55 143.00C69.77 142.92 71.30 142.90 72 142.62C72.41 142.46 73.52 142.22 74.47 142.09C75.42 141.96 76.47 141.71 76.82 141.53C77.16 141.35 77.88 141.11 78.42 141.00C79.35 140.81 79.84 140.61 82.25 139.50C82.80 139.24 83.44 138.98 83.67 138.91C83.90 138.85 84.20 138.70 84.33 138.58C84.47 138.47 84.96 138.17 85.42 137.92C87.32 136.90 87.95 136.50 90 135.00C90.50 134.64 91.16 134.18 91.46 133.99C91.76 133.79 92 133.58 92 133.51C92 133.44 92.29 133.18 92.65 132.95C93.01 132.71 94.21 131.64 95.32 130.57C98.72 127.29 102.21 123 104.61 119.12C104.83 118.78 105.18 118.22 105.39 117.88C105.61 117.53 106.15 116.62 106.59 115.86C107.46 114.36 107.73 114.17 108.91 114.17C110.44 114.17 110.66 114.54 110.07 116.11C109.83 116.73 109.54 117.43 109.41 117.66C109.09 118.26 108.06 120.67 107.91 121.17C107.85 121.40 107.62 121.88 107.41 122.25C107.20 122.62 106.98 123.10 106.91 123.33C106.84 123.56 106.65 123.95 106.48 124.19C106.31 124.44 106.17 124.75 106.17 124.88C106.17 125.02 105.95 125.54 105.69 126.04C105.42 126.54 105.08 127.34 104.93 127.81C104.77 128.28 104.58 128.70 104.50 128.75C104.42 128.80 104.27 129.12 104.16 129.46C104.06 129.80 103.80 130.46 103.58 130.92C103.37 131.38 102.92 132.39 102.58 133.17C102.24 133.95 101.75 135.03 101.48 135.58C101.22 136.13 101 136.66 101 136.75C101 136.84 100.78 137.33 100.52 137.83C100.26 138.34 99.99 138.97 99.93 139.24C99.86 139.51 99.67 139.93 99.50 140.17C99.33 140.41 99.14 140.82 99.07 141.09C99.01 141.36 98.75 141.96 98.50 142.42C98.25 142.88 97.99 143.47 97.93 143.74C97.86 144.01 97.68 144.42 97.51 144.66C97.35 144.89 97.08 145.48 96.93 145.96C96.77 146.44 96.58 146.87 96.50 146.92C96.42 146.96 96.23 147.40 96.07 147.88C95.92 148.36 95.61 149.09 95.39 149.50C95.18 149.91 95 150.32 95 150.42C95 150.59 94.32 152.05 93.48 153.70C93.22 154.22 93 154.74 93 154.86C93 154.98 92.77 155.53 92.50 156.08C92.23 156.63 92 157.20 92 157.34C92 157.48 91.82 157.85 91.61 158.17C91.39 158.49 91.16 158.94 91.09 159.17C91.02 159.40 90.88 159.68 90.79 159.79C90.66 159.96 81.70 160 46.94 159.99C22.91 159.98 3.16 159.94 3.04 159.89ZM124.08 159.72C123.86 159.50 123.81 159.23 123.87 158.54C123.98 157.28 124.22 157.09 125.71 157.14C126.37 157.15 128 157.10 129.33 157.01C132.27 156.82 134.05 156.30 135.54 155.20C136.78 154.28 137.93 152.41 138.10 151.02C138.16 150.50 138.33 149.78 138.48 149.42C138.73 148.81 138.75 142.92 138.79 82.11L138.84 15.46L138.26 14.52C137.62 13.46 135.61 11.44 134.89 11.12C134.63 11.01 134.08 10.72 133.67 10.48C133.25 10.23 132.09 9.81 131.08 9.52C129.41 9.05 128.88 8.99 125.50 8.84C122.60 8.71 121.72 8.62 121.53 8.43C121.39 8.29 121.25 7.78 121.20 7.28C121.08 5.73 119.25 5.86 140.75 5.84L159.63 5.82L160.15 6.26C160.50 6.56 160.75 6.99 160.93 7.64C161.08 8.16 161.34 8.81 161.50 9.08C161.67 9.36 161.92 10.02 162.06 10.56C162.20 11.09 162.42 11.66 162.56 11.81C162.70 11.96 162.89 12.44 162.99 12.86C163.08 13.29 163.31 13.89 163.48 14.19C163.66 14.50 163.89 15.09 164 15.50C164.11 15.91 164.33 16.48 164.50 16.77C164.66 17.06 164.92 17.69 165.06 18.19C165.20 18.68 165.47 19.38 165.66 19.74C165.85 20.11 166 20.52 166 20.66C166 20.81 166.16 21.22 166.35 21.58C166.54 21.94 166.87 22.72 167.08 23.32C167.29 23.92 167.70 25.02 168 25.75C168.30 26.48 168.72 27.60 168.94 28.23C169.16 28.87 169.41 29.47 169.50 29.58C169.59 29.69 169.86 30.34 170.10 31.02C171.06 33.76 171.26 34.29 171.51 34.68C171.66 34.90 171.87 35.46 172 35.92C172.12 36.38 172.33 36.98 172.47 37.25C172.73 37.76 173.22 39.03 173.92 41.00C174.13 41.60 174.46 42.38 174.65 42.74C174.84 43.11 175 43.51 175 43.65C175 43.78 175.21 44.38 175.48 44.99C176.25 46.76 176.68 47.86 176.99 48.83C177.15 49.34 177.44 50.05 177.64 50.41C177.84 50.78 178 51.19 178 51.33C178 51.47 178.18 51.92 178.40 52.33C178.61 52.75 178.85 53.35 178.91 53.67C178.98 53.99 179.20 54.55 179.41 54.92C179.62 55.28 179.85 55.85 179.91 56.17C179.98 56.49 180.25 57.20 180.52 57.75C180.78 58.30 181 58.89 181 59.07C181 59.24 181.18 59.69 181.40 60.07C181.61 60.44 181.85 61.01 181.92 61.33C181.99 61.65 182.21 62.25 182.42 62.67C182.63 63.08 182.91 63.80 183.05 64.28C183.19 64.75 183.42 65.31 183.56 65.53C183.70 65.74 183.90 66.28 183.99 66.72C184.09 67.16 184.32 67.72 184.50 67.97C184.68 68.22 184.90 68.78 185 69.23C185.10 69.68 185.32 70.25 185.50 70.50C185.68 70.75 185.90 71.32 186 71.76C186.10 72.21 186.32 72.80 186.49 73.08C186.66 73.36 186.89 73.92 187 74.33C187.11 74.74 187.38 75.42 187.60 75.83C187.82 76.24 188 76.73 188 76.92C188 77.10 188.22 77.66 188.49 78.17C188.76 78.67 188.99 79.24 188.99 79.42C189 79.61 189.22 80.21 189.49 80.75C189.77 81.30 189.99 81.86 190 82.00C190 82.14 190.23 82.70 190.50 83.25C190.77 83.80 191 84.38 191 84.55C191 84.71 191.18 85.20 191.40 85.63C191.62 86.07 191.89 86.76 192 87.17C192.11 87.58 192.30 88.09 192.44 88.30C192.58 88.51 192.87 89.21 193.09 89.84C194.04 92.54 194.33 93.29 194.65 93.91C194.84 94.27 195 94.69 195 94.83C195 94.97 195.23 95.53 195.50 96.08C195.77 96.63 196 97.20 196 97.34C196 97.48 196.18 97.97 196.40 98.43C196.63 98.88 196.90 99.59 197.01 100.00C197.11 100.41 197.32 100.98 197.46 101.25C197.61 101.52 197.89 102.20 198.09 102.75C198.90 104.92 199.48 106.36 199.63 106.55C199.72 106.66 199.84 106.98 199.91 107.25C199.97 107.52 200.13 107.98 200.26 108.25C200.48 108.74 201.15 110.51 201.92 112.67C202.13 113.26 202.46 114.05 202.65 114.41C202.84 114.77 203 115.19 203 115.33C203 115.47 203.16 115.88 203.35 116.25C203.55 116.61 203.81 117.27 203.95 117.71C204.08 118.15 204.37 118.86 204.59 119.28C204.82 119.70 205 120.21 205.01 120.40C205.01 120.59 205.24 121.16 205.51 121.67C205.78 122.17 206 122.74 206 122.92C206 123.11 206.15 123.56 206.34 123.92C206.53 124.29 206.76 124.90 206.86 125.29C207.20 126.61 207.82 126.61 208.18 125.27C208.28 124.89 208.51 124.31 208.68 123.97C208.86 123.63 209 123.21 209 123.05C209 122.88 209.23 122.30 209.50 121.75C209.77 121.20 210 120.55 210 120.32C210 120.08 210.18 119.54 210.41 119.11C210.63 118.69 210.90 118.02 211.01 117.63C211.11 117.24 211.33 116.68 211.49 116.40C211.66 116.11 211.88 115.50 211.98 115.04C212.07 114.58 212.34 113.85 212.58 113.41C212.81 112.97 213 112.46 213 112.27C213 112.07 213.18 111.57 213.41 111.15C213.63 110.72 213.91 110.01 214.02 109.56C214.13 109.12 214.39 108.44 214.61 108.07C214.82 107.69 215 107.21 215 106.98C215 106.76 215.18 106.24 215.39 105.83C215.61 105.42 215.87 104.73 215.98 104.30C216.08 103.87 216.31 103.27 216.49 102.97C216.67 102.66 216.90 102.04 217.01 101.58C217.12 101.12 217.34 100.51 217.51 100.21C217.68 99.92 217.87 99.39 217.93 99.05C218 98.70 218.26 98.01 218.52 97.52C218.79 97.02 219 96.46 219 96.27C219 96.07 219.23 95.47 219.50 94.92C219.77 94.37 220 93.76 220 93.57C220 93.37 220.19 92.86 220.42 92.42C220.66 91.98 220.93 91.25 221.03 90.78C221.13 90.32 221.39 89.61 221.60 89.20C221.82 88.79 222 88.32 222 88.17C222 88.01 222.19 87.53 222.42 87.09C222.66 86.65 222.92 85.91 223.02 85.44C223.12 84.97 223.34 84.37 223.53 84.12C223.71 83.86 223.90 83.37 223.95 83.03C224 82.69 224.22 82.08 224.43 81.67C224.64 81.25 224.90 80.58 225.01 80.17C225.11 79.76 225.37 79.08 225.58 78.67C225.79 78.26 226.01 77.60 226.08 77.21C226.14 76.83 226.34 76.33 226.52 76.10C226.69 75.88 226.91 75.32 226.99 74.87C227.08 74.42 227.34 73.69 227.57 73.25C227.81 72.81 228 72.34 228 72.21C228 72.08 228.22 71.46 228.50 70.83C228.78 70.21 229 69.56 229 69.39C229 69.22 229.23 68.63 229.50 68.08C229.77 67.53 230 66.93 230 66.73C230 66.54 230.18 66.05 230.40 65.64C230.61 65.23 230.92 64.46 231.07 63.92C231.23 63.39 231.46 62.80 231.58 62.60C231.71 62.41 231.90 61.88 232.02 61.42C232.13 60.96 232.40 60.25 232.61 59.85C232.83 59.45 233 58.96 233 58.77C233 58.57 233.23 57.97 233.50 57.42C233.77 56.87 234 56.28 234 56.11C234 55.94 234.23 55.29 234.50 54.67C234.78 54.04 235 53.42 235 53.29C235 53.16 235.18 52.70 235.41 52.28C235.63 51.86 235.87 51.23 235.93 50.88C236 50.54 236.27 49.80 236.53 49.25C236.79 48.70 237 48.14 237 48.00C237 47.86 237.22 47.34 237.48 46.83C237.74 46.33 238 45.59 238.07 45.18C238.13 44.78 238.31 44.26 238.48 44.02C238.65 43.78 238.87 43.22 238.98 42.77C239.09 42.32 239.32 41.68 239.49 41.35C239.66 41.02 239.85 40.49 239.91 40.17C239.98 39.85 240.24 39.17 240.49 38.67C240.75 38.16 241.01 37.45 241.07 37.08C241.14 36.72 241.33 36.19 241.49 35.92C241.65 35.64 241.87 35.06 241.98 34.63C242.08 34.20 242.31 33.60 242.49 33.30C242.67 33 242.91 32.38 243.02 31.92C243.13 31.46 243.36 30.86 243.52 30.58C243.68 30.31 243.89 29.75 244 29.33C244.11 28.92 244.33 28.34 244.50 28.05C244.68 27.75 244.87 27.23 244.93 26.88C245 26.54 245.27 25.80 245.53 25.25C245.79 24.70 246 24.10 246.01 23.92C246.01 23.73 246.23 23.14 246.51 22.59C246.78 22.04 247 21.44 247 21.25C247 21.06 247.16 20.61 247.35 20.25C247.55 19.89 247.84 19.14 248.01 18.59C248.29 17.61 248.77 16.39 249.59 14.48C249.82 13.96 250 13.40 250 13.22C250 13.05 250.16 12.61 250.35 12.24C250.54 11.88 250.83 11.13 250.99 10.58C251.16 10.03 251.45 9.21 251.64 8.75C251.82 8.29 252.10 7.56 252.25 7.12C252.74 5.71 251.12 5.81 272.13 5.87L290.75 5.92L290.96 6.36C291.17 6.80 291.09 8.08 290.83 8.51C290.73 8.67 290.05 8.75 288.39 8.78C284.74 8.87 282.64 9.09 281.90 9.46C281.54 9.64 281 9.83 280.68 9.89C280.37 9.95 279.73 10.32 279.25 10.71C278.35 11.44 277 13.33 277 13.87C277 14.03 276.85 14.60 276.67 15.12C276.50 15.65 276.27 16.81 276.17 17.70C276.06 18.80 276 39.82 276 83.29C276.01 151.81 275.96 148.17 276.80 151.25C276.97 151.89 277.38 152.83 277.70 153.33C278.51 154.58 280.09 155.94 280.93 156.09C281.29 156.16 281.78 156.31 282.02 156.43C282.85 156.85 283.92 156.98 287.25 157.08C289.58 157.14 290.64 157.23 290.79 157.38C291.11 157.70 291.14 159.64 290.83 159.84C290.68 159.94 280.71 159.98 264.34 159.96L238.09 159.92L237.89 159.50C237.70 159.08 237.82 157.63 238.07 157.37C238.14 157.31 239.82 157.17 241.81 157.07C245.13 156.91 245.55 156.85 247.08 156.37C248.58 155.90 248.87 155.74 249.88 154.82C250.49 154.26 251 153.71 251 153.58C251 153.46 251.19 153.13 251.42 152.85C251.71 152.51 251.90 152.01 252.02 151.30C252.11 150.72 252.33 149.67 252.51 148.97C252.83 147.71 252.83 146.64 252.79 81.74C252.76 29.16 252.71 15.76 252.54 15.71C252.43 15.67 252.29 15.78 252.23 15.94C252.18 16.11 251.88 16.79 251.57 17.45C251.25 18.11 251 18.78 251 18.95C251 19.11 250.82 19.62 250.61 20.08C250.40 20.54 250.13 21.29 250.02 21.75C249.90 22.21 249.67 22.81 249.50 23.08C249.33 23.36 249.10 23.96 248.98 24.42C248.87 24.88 248.60 25.58 248.39 25.98C248.17 26.39 248 26.87 248 27.07C248 27.26 247.82 27.76 247.60 28.17C247.39 28.58 247.15 29.18 247.08 29.50C247.01 29.82 246.79 30.42 246.59 30.83C246.38 31.25 246.13 31.94 246.02 32.37C245.92 32.80 245.65 33.50 245.42 33.93C245.19 34.36 245 34.88 245 35.07C245 35.26 244.84 35.72 244.65 36.08C244.32 36.70 244.01 37.51 243.16 40.00C242.95 40.60 242.61 41.45 242.39 41.91C242.18 42.36 242 42.87 242 43.04C242 43.21 241.82 43.70 241.61 44.13C241.39 44.56 241.13 45.27 241.02 45.70C240.92 46.13 240.65 46.84 240.42 47.27C240.19 47.70 240 48.21 240 48.40C240 48.60 239.78 49.21 239.51 49.75C239.23 50.30 239.01 50.90 239.01 51.08C239 51.26 238.82 51.79 238.60 52.25C238.38 52.71 238.04 53.57 237.84 54.17C237.14 56.24 236.69 57.42 236.35 58.08C236.16 58.44 236 58.88 236 59.05C236 59.22 235.78 59.87 235.50 60.50C235.23 61.13 235 61.73 235 61.85C235 61.96 234.79 62.55 234.53 63.15C234.06 64.22 233.88 64.72 233.07 67.05C232.85 67.67 232.62 68.27 232.55 68.38C232.42 68.58 231.87 70.09 231.17 72.17C230.96 72.76 230.62 73.63 230.40 74.09C230.18 74.55 230 75.03 230 75.17C230 75.30 229.82 75.79 229.60 76.25C229.38 76.71 229.04 77.57 228.84 78.17C228.02 80.59 227.65 81.59 227.42 81.94C227.28 82.14 227.13 82.63 227.07 83.03C227.01 83.43 226.82 84 226.65 84.29C226.48 84.59 226.22 85.26 226.07 85.78C225.92 86.30 225.61 87.06 225.40 87.47C225.18 87.88 225 88.37 225 88.57C225 88.76 224.77 89.37 224.50 89.92C224.23 90.47 224 91.03 224 91.17C224 91.30 223.82 91.79 223.61 92.25C223.40 92.71 223.13 93.46 223.02 93.92C222.90 94.38 222.67 94.98 222.51 95.25C222.35 95.52 222.13 96.10 222.02 96.53C221.92 96.96 221.65 97.67 221.42 98.10C221.19 98.53 221 99.02 221 99.20C221 99.37 220.82 99.86 220.61 100.30C220.40 100.73 220.12 101.46 220 101.92C219.88 102.38 219.65 102.98 219.48 103.26C219.31 103.54 219.09 104.18 218.98 104.68C218.88 105.18 218.61 105.89 218.40 106.26C218.18 106.64 218 107.07 218 107.23C218 107.38 217.87 107.79 217.72 108.13C217.44 108.76 216.88 110.27 216.09 112.49C215.85 113.18 215.55 113.90 215.43 114.09C215.30 114.28 215.09 114.84 214.95 115.34C214.82 115.84 214.55 116.64 214.35 117.12C214.16 117.61 213.84 118.39 213.65 118.88C213.45 119.36 213.18 120.16 213.04 120.67C212.91 121.17 212.66 121.77 212.50 122.00C212.34 122.23 212.09 122.83 211.95 123.33C211.81 123.84 211.42 124.96 211.08 125.83C210.74 126.70 210.31 127.87 210.13 128.42C209.94 128.97 209.62 129.79 209.42 130.25C209.05 131.05 208.86 131.59 208.13 133.75C207.95 134.30 207.62 135.12 207.40 135.57C207.18 136.03 207 136.56 207 136.75C207 136.94 206.82 137.47 206.59 137.93C206.19 138.74 205.78 139.83 205.14 141.75C204.96 142.30 204.63 143.13 204.40 143.59C204.18 144.05 204 144.57 204 144.75C204 144.93 203.77 145.53 203.50 146.08C203.23 146.63 203 147.23 203 147.42C203 147.60 202.85 148.03 202.68 148.36C202.50 148.69 202.23 149.40 202.08 149.94C201.92 150.48 201.66 151.14 201.50 151.42C201.34 151.69 201.13 152.27 201.02 152.70C200.92 153.13 200.65 153.84 200.42 154.27C200.19 154.70 200 155.21 200 155.40C200 155.59 199.82 156.12 199.61 156.58C199.40 157.04 199.06 157.91 198.86 158.52C198.42 159.83 198.15 160 196.53 160.00C195.39 160 195 159.83 195 159.34C195 159.20 194.77 158.63 194.50 158.08C194.23 157.53 194 156.93 194 156.75C194 156.57 193.84 156.16 193.65 155.84C193.46 155.53 193.19 154.85 193.06 154.35C192.93 153.85 192.68 153.21 192.51 152.93C192.33 152.65 192.10 152.04 191.99 151.58C191.88 151.12 191.65 150.52 191.49 150.24C191.32 149.97 191.10 149.37 191 148.91C190.90 148.46 190.70 147.96 190.56 147.81C190.42 147.66 190.20 147.10 190.06 146.56C189.92 146.03 189.66 145.40 189.49 145.15C189.32 144.91 189.10 144.35 189 143.91C188.90 143.46 188.67 142.83 188.49 142.51C188.31 142.18 188.06 141.54 187.93 141.08C187.67 140.13 187.17 138.86 186.48 137.40C186.22 136.84 186 136.22 186 136.02C186 135.82 185.78 135.24 185.50 134.72C185.22 134.21 185 133.63 185 133.43C185 133.23 184.84 132.77 184.65 132.41C184.33 131.79 184.04 131.04 183.09 128.34C182.87 127.71 182.58 127.01 182.44 126.80C182.30 126.59 182.10 126.04 181.98 125.58C181.87 125.12 181.60 124.42 181.39 124.02C181.17 123.61 181 123.16 181 123.00C181 122.84 180.81 122.36 180.58 121.93C180.35 121.50 180.08 120.80 179.98 120.37C179.87 119.94 179.66 119.36 179.49 119.08C179.33 118.81 179.08 118.18 178.93 117.68C178.79 117.18 178.56 116.62 178.44 116.43C178.31 116.24 178.16 115.82 178.09 115.50C178.02 115.18 177.79 114.59 177.57 114.20C177.36 113.80 177.13 113.20 177.07 112.86C177 112.53 176.79 111.91 176.58 111.50C176.38 111.09 176.08 110.34 175.92 109.83C175.75 109.33 175.48 108.64 175.31 108.30C175.14 107.96 175 107.54 175 107.38C175 107.21 174.84 106.78 174.64 106.41C174.44 106.05 174.15 105.34 173.99 104.83C173.68 103.86 173.25 102.76 172.48 100.99C172.21 100.38 172 99.75 171.99 99.57C171.99 99.39 171.76 98.84 171.49 98.33C171.22 97.83 171 97.27 171 97.08C171 96.90 170.77 96.30 170.50 95.75C170.23 95.20 170 94.64 170 94.50C170 94.36 169.81 93.84 169.58 93.35C169.34 92.85 169.08 92.11 168.99 91.70C168.90 91.29 168.69 90.76 168.52 90.52C168.35 90.28 168.13 89.73 168.02 89.30C167.92 88.87 167.65 88.16 167.42 87.73C167.19 87.30 167 86.82 167 86.67C167 86.51 166.82 86.05 166.60 85.64C166.38 85.22 166.15 84.63 166.09 84.32C166.02 84.01 165.76 83.26 165.51 82.67C164.68 80.72 164.31 79.77 164 78.78C163.83 78.25 163.62 77.72 163.53 77.62C163.38 77.43 163.10 76.70 162.08 73.80C161.86 73.19 161.58 72.51 161.45 72.30C161.32 72.09 161.12 71.56 161.02 71.13C160.92 70.70 160.69 70.10 160.52 69.80C160.34 69.50 160.15 68.99 160.08 68.67C160.02 68.35 159.87 67.93 159.75 67.73C159.62 67.54 159.29 66.71 159 65.90C158.70 65.08 158.29 63.93 158.08 63.33C157.87 62.74 157.54 61.95 157.35 61.59C157.16 61.23 157 60.81 157 60.67C157 60.53 156.85 60.14 156.68 59.81C156.50 59.48 156.23 58.77 156.07 58.24C155.92 57.71 155.61 56.94 155.40 56.53C155.18 56.12 155 55.64 155 55.47C155 55.30 154.78 54.74 154.50 54.22C154.22 53.71 154 53.12 154 52.92C154 52.72 153.82 52.21 153.60 51.80C153.38 51.39 153.15 50.80 153.08 50.49C153.01 50.17 152.79 49.58 152.58 49.16C152.37 48.75 152.11 48.08 152 47.67C151.89 47.26 151.62 46.57 151.40 46.13C151.18 45.70 151 45.20 151 45.03C151 44.86 150.82 44.38 150.60 43.97C150.38 43.56 150.15 42.97 150.08 42.65C150.01 42.34 149.74 41.68 149.48 41.18C149.22 40.69 149 40.13 149 39.93C149 39.74 148.77 39.13 148.50 38.58C148.23 38.03 148 37.43 148 37.25C148 37.07 147.77 36.47 147.50 35.92C147.23 35.37 147 34.80 147 34.66C147 34.52 146.78 33.96 146.51 33.41C146.23 32.86 146.01 32.26 146.01 32.07C146 31.87 145.77 31.29 145.50 30.78C145.22 30.26 145 29.70 145 29.54C145 29.37 144.82 28.86 144.59 28.41C144.14 27.48 143.63 26.09 143.16 24.50C142.98 23.90 142.68 23.28 142.48 23.12C141.62 22.41 141.67 18.57 141.67 84.06C141.67 123.27 141.73 145.91 141.84 147.71C142 150.30 142.05 150.60 142.58 151.92C143.12 153.26 144.07 154.83 144.35 154.83C144.41 154.83 144.78 155.09 145.15 155.40C145.57 155.76 146.15 156.04 146.67 156.15C147.13 156.25 147.78 156.45 148.13 156.60C148.79 156.88 151.82 157.15 154.50 157.16C155.37 157.17 156.19 157.24 156.31 157.32C156.57 157.48 156.87 159.04 156.72 159.44C156.67 159.58 156.44 159.76 156.22 159.85C155.98 159.94 149.30 160 140.08 160.00C125.58 160 124.34 159.98 124.08 159.72Z';
    var LOGO_BOX = { x: 3, y: 3, w: 288, h: 157 };
    var ARROW_PATH = 'M2 2 L2 18 L6.5 14 L9.5 20.5 L12.5 19.2 L9.6 12.8 L15.5 12.6 Z';
    var MAX_PARTICLES = 760;

    // Points that fill the glyph on a hex grid; a grid cell counts when any of 5 probes is
    // inside, so the hairline strokes of the serif "2M" still get cursors.
    function logoTargets(W, cx, cy) {
        var path = new Path2D(LOGO_2M);
        var probe = document.createElement('canvas').getContext('2d');
        var s = W / LOGO_BOX.w, H = LOGO_BOX.h * s;
        var x0 = cx - W / 2, y0 = cy - H / 2;
        var step = clamp(W / 64, 6, 11), pts = [];
        function inside(x, y) {
            return probe.isPointInPath(path, (x - x0) / s + LOGO_BOX.x, (y - y0) / s + LOGO_BOX.y, 'evenodd');
        }
        for (var tries = 0; tries < 8; tries++) {
            pts = [];
            var o = step * .34, row = 0;
            var probes = [[0, 0], [o, 0], [-o, 0], [0, o], [0, -o]];
            for (var y = y0 + step / 2; y < y0 + H; y += step * .87, row++) {
                for (var x = x0 + (row % 2 ? step / 2 : 0); x < x0 + W; x += step) {
                    for (var k = 0; k < probes.length; k++) {
                        var px = x + probes[k][0], py = y + probes[k][1];
                        if (inside(px, py)) { pts.push({ x: px, y: py }); break; }
                    }
                }
            }
            if (pts.length <= MAX_PARTICLES) break;
            step *= 1.1;
        }
        return { pts: pts, step: step, x0: x0, y0: y0, W: W, H: H };
    }

    // Resolves with `keep` positions (taken from the logo) as soon as the logo breaks
    // apart, so the build cursors are born from it; the rest flies off in the background.
    function logoIntro(keep) {
        return new Promise(function (resolve) {
            var resolved = false;
            function done(spawn) { if (!resolved) { resolved = true; resolve(spawn || []); } }
            if (aborted || !window.Path2D) return done();

            var vw = innerWidth, vh = innerHeight;
            var W = Math.min(clamp(vw * .56, 230, 600), vh * .42 * LOGO_BOX.w / LOGO_BOX.h);
            var cx = vw / 2, cy = vh / 2 - 6;
            var g;
            try { g = logoTargets(W, cx, cy); } catch (e) { return done(); }
            if (g.pts.length < 40) return done();

            var dpr = Math.min(window.devicePixelRatio || 1, 2);
            var canvas = el('canvas', 'swarm-logo-canvas', layer);
            canvas.width = Math.round(vw * dpr); canvas.height = Math.round(vh * dpr);
            var ctx = canvas.getContext('2d');
            var arrow = new Path2D(ARROW_PATH);
            var size = clamp(g.step * 1.35 / 19, .38, .75);   // arrow is ~19 units tall

            var ink = '#fbf8f0';   // fundo verde-escuro da página (mesma cor do texto da tela de carregamento)
            var fontPx = Math.round(clamp(W * .05, 11, 26));
            var over = el('div', 'swarm-logo-text swarm-logo-over is-gone', layer);
            over.textContent = 'powered by';
            over.style.color = ink;
            over.style.fontSize = Math.round(fontPx * .8) + 'px';
            over.style.top = (g.y0 - fontPx * 2.4) + 'px';
            var under = el('div', 'swarm-logo-text swarm-logo-under is-gone', layer);
            under.textContent = 'SOFTWARE';
            under.style.color = ink;
            under.style.fontSize = fontPx + 'px';
            under.style.top = (g.y0 + g.H + fontPx * 1.1) + 'px';

            // Each particle flies in from beyond the screen edge, sweeping left to right.
            var R = Math.hypot(vw, vh) * .62;
            var parts = g.pts.map(function (p, i) {
                var a = rand(0, Math.PI * 2);
                var sx = cx + Math.cos(a) * R, sy = cy + Math.sin(a) * R;
                var dx = p.x - sx, dy = p.y - sy, bend = rand(-.3, .3);
                return {
                    tx: p.x, ty: p.y, sx: sx, sy: sy,
                    qx: sx + dx / 2 - dy * bend, qy: sy + dy / 2 + dx * bend,
                    delay: (p.x - g.x0) / g.W * 620 + rand(0, 260),
                    dur: rand(820, 1200),
                    color: i % COLORS.length,
                    phase: rand(0, Math.PI * 2),
                    out: Math.atan2(p.y - cy, p.x - cx) + rand(-.5, .5),
                    outD: R * rand(.55, 1.05),
                    x: sx, y: sy, a: 0, landed: false, gone: false
                };
            });
            var T_ASM = parts.reduce(function (m, p) { return Math.max(m, p.delay + p.dur); }, 0);
            var T_OUT = T_ASM + 1150, OUT_MS = 700;
            var landed = 0, arpeggioDone = false, t0 = performance.now();

            setTimeout(function () { over.classList.remove('is-gone'); }, 120);

            function frame(now) {
                if (aborted) { canvas.remove(); over.remove(); under.remove(); return done(); }
                var t = now - t0;
                ctx.setTransform(1, 0, 0, 1, 0, 0);
                ctx.clearRect(0, 0, canvas.width, canvas.height);

                if (t >= T_ASM - 250) under.classList.remove('is-gone');
                if (!arpeggioDone && t >= T_ASM) { arpeggioDone = true; Sound.arpeggio(); }
                if (t >= T_OUT && !resolved) {
                    over.classList.add('is-gone'); under.classList.add('is-gone');
                    // The build cursors are born from evenly spread particles of the logo.
                    var spawn = [], stride = parts.length / Math.max(1, keep);
                    for (var s = 0; s < keep; s++) {
                        var pick = parts[Math.floor(s * stride + stride / 2)];
                        if (pick) { pick.gone = true; spawn.push({ x: pick.x, y: pick.y }); }
                    }
                    Sound.chord();
                    done(spawn);
                }

                var k = t > T_OUT ? easeInOut(Math.min(1, (t - T_OUT) / OUT_MS)) : 0;
                for (var i = 0; i < parts.length; i++) {
                    var p = parts[i];
                    if (p.gone) continue;
                    var local = (t - p.delay) / p.dur;
                    if (local <= 0) continue;
                    if (local < 1) {
                        var e = easeOut(local), u = 1 - e;
                        p.x = u * u * p.sx + 2 * u * e * p.qx + e * e * p.tx;
                        p.y = u * u * p.sy + 2 * u * e * p.qy + e * e * p.ty;
                        p.a = Math.min(1, local * 3);
                    } else {
                        if (!p.landed) {
                            p.landed = true;
                            if (++landed % 55 === 0) Sound.note((p.tx - g.x0) / g.W, pan(p.tx));
                        }
                        var w = t * .004 + p.phase;   // tiny idle wobble: the logo is "alive"
                        p.x = p.tx + Math.sin(w) * .7 + Math.cos(p.out) * p.outD * k;
                        p.y = p.ty + Math.cos(w * 1.3) * .7 + Math.sin(p.out) * p.outD * k;
                        p.a = 1 - k;
                    }
                }

                // Batch by color: one fillStyle change per palette entry.
                ctx.lineJoin = 'round';
                ctx.strokeStyle = '#fff';
                ctx.lineWidth = 1.5;
                for (var col = 0; col < COLORS.length; col++) {
                    ctx.fillStyle = COLORS[col];
                    for (var j = col; j < parts.length; j += COLORS.length) {
                        var q = parts[j];
                        if (q.gone || q.a <= 0) continue;
                        ctx.globalAlpha = q.a;
                        ctx.setTransform(dpr * size, 0, 0, dpr * size, dpr * (q.x - 2 * size), dpr * (q.y - 2 * size));
                        ctx.stroke(arrow);
                        ctx.fill(arrow);
                    }
                }
                ctx.globalAlpha = 1;

                if (t < T_OUT + OUT_MS) requestAnimationFrame(frame);
                else { canvas.remove(); over.remove(); under.remove(); done(); }
            }
            requestAnimationFrame(frame);
        });
    }

    /* ---------- finale ---------- */

    async function finale() {
        Sound.chord();
        await Promise.all(cursors.map(function (c) {
            c.node.dataset.mode = 'arrow';
            var a = Math.atan2(c.y - innerHeight / 2, c.x - innerWidth / 2) + rand(-.4, .4);
            var dist = Math.max(innerWidth, innerHeight);
            c.node.style.opacity = '0';
            return moveTo(c, c.x + Math.cos(a) * dist * .35, c.y + Math.sin(a) * dist * .35, 450);
        }));
    }

    /* ---------- lifecycle ---------- */

    function finish() {
        if (finished) return;
        finished = true;
        aborted = true;
        document.querySelectorAll('.swarm-hide, .swarm-show').forEach(function (n) {
            n.classList.remove('swarm-hide', 'swarm-show', 'swarm-fade', 'swarm-wipe', 'swarm-sweep');
            n.style.removeProperty('--swarm-wipe-ms');
        });
        root.classList.remove('swarm-active', 'swarm-pending');
        document.removeEventListener('keydown', onKey, true);
        if (layer) {
            layer.classList.add('is-leaving');
            setTimeout(function () { layer.remove(); }, 500);
        }
        if (Sound.ctx) setTimeout(function () { Sound.ctx.close().catch(function () {}); }, 2600);
        document.dispatchEvent(new CustomEvent('terraview:intro-fim'));
    }
    function onKey(e) { if (e.key === 'Escape') finish(); }

    function buildToolbar() {
        var bar = el('div', 'swarm-toolbar', layer);
        var sound = el('button', '', bar);
        sound.type = 'button';
        function label() { sound.textContent = Sound.muted ? '🔇 Som' : '🔊 Som'; }
        label();
        sound.addEventListener('click', function () {
            Sound.muted = !Sound.muted;
            store('swarmIntroMuted', Sound.muted ? '1' : '0');
            if (Sound.ctx && Sound.ctx.state === 'suspended') Sound.ctx.resume().catch(function () {});
            label();
        });
        var skip = el('button', '', bar);
        skip.type = 'button';
        skip.textContent = 'Pular (Esc)';
        skip.addEventListener('click', finish);
        var off = el('button', '', bar);
        off.type = 'button';
        off.textContent = 'Não mostrar mais';
        off.addEventListener('click', function () {
            store('swarmIntroOff', '1');
            finish();
        });
    }

    async function start() {
        layer = el('div', 'swarm-layer', document.body);
        layer.setAttribute('aria-hidden', 'true');

        // Read the real page with nothing hidden; no paint happens between these steps.
        root.classList.remove('swarm-pending');
        items = snapshot();
        if (!items.length) { finish(); return; }
        for (var n = document.body.firstElementChild; n; n = n.nextElementSibling) {
            if (n !== layer && n.id !== 'boot-splash' && !SKIP_TAGS[n.tagName]) n.classList.add('swarm-hide');
        }
        items.forEach(function (it) { it.el.classList.add('swarm-hide'); });
        root.classList.add('swarm-active');

        buildToolbar();
        document.addEventListener('keydown', onKey, true);
        setTimeout(finish, WATCHDOG_MS);

        Sound.init();
        var count = clamp(Math.round(items.length / 10), 5, 8);   // TerraView: menos cursores, dá para ver cada painel se formar
        var spawn = await logoIntro(count);
        if (aborted) return;
        for (var i = 0; i < count; i++) {
            var c = makeCursor(i);
            if (spawn[i]) place(c, spawn[i].x, spawn[i].y);
            cursors.push(c);
        }
        // Velocidade de cada cursor fixa (~0,45 s por peça): mais peças, mais tempo, sem correria.
        var T = clamp(BUILD_MS * count / items.length, 420, 560);

        await Promise.all(cursors.map(function (c, i) {
            return wait(i * 70).then(function () { return worker(c, T); });
        }));
        if (aborted) return;
        await finale();
        finish();
    }

    function boot() {
        // Começa quando a tela de carregamento do TerraView sai (o mapa já está na
        // tela); ela some sozinha em até 20 s, então a espera tem limite.
        var started = false;
        function go() {
            if (started) return;
            started = true;
            if (observer) observer.disconnect();
            start().catch(function (e) { console.error('[swarm-intro]', e); finish(); });
        }
        var splash = document.getElementById('boot-splash');
        function splashGone() {
            return !splash || !splash.isConnected || splash.hidden || splash.classList.contains('is-leaving');
        }
        var observer = null;
        if (splashGone()) {
            if (document.readyState === 'complete') requestAnimationFrame(go);
            else {
                window.addEventListener('load', function () { requestAnimationFrame(go); }, { once: true });
                setTimeout(go, 1200);
            }
            return;
        }
        // Síncrono no MutationObserver: a página é lida e escondida antes da próxima
        // pintura, enquanto a tela de carregamento ainda está saindo por cima.
        observer = new MutationObserver(function () { if (splashGone()) go(); });
        observer.observe(splash, { attributes: true, attributeFilter: ['class', 'hidden'] });
        observer.observe(splash.parentNode, { childList: true });
        setTimeout(go, 22000);
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot, { once: true });
    else boot();
})();
