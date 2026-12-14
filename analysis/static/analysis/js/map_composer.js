/**
 * Compositor de mapa (página "Compor mapa"): monta uma folha de mapa no
 * estilo dos layouts de impressão do QGIS/ArcGIS — moldura com grade de
 * coordenadas, legenda, norte, barra de escala, mapa de localização e
 * quadro de informações — e exporta em PDF, PNG ou JPG.
 *
 * Tudo é desenhado em milímetros da folha por `renderPage`, a mesma função
 * na pré-visualização e no arquivo final: na tela, um canvas transparente
 * fica por cima do Leaflet (que só mostra o fundo e recebe o arrasto); na
 * exportação, o fundo vem de um mosaico de tiles montado aqui mesmo.
 *
 * O mapa é desenhado em Pseudo-Mercator (o mesmo dos tiles). A escala vale
 * no centro do mapa; a grade UTM é desenhada pela projeção UTM de verdade
 * (SIRGAS 2000/GRS80), por isso as linhas podem sair levemente inclinadas.
 */
(function (global) {
    'use strict';

    var R = 6378137;
    var HALF = Math.PI * R;
    var TILE = 256;
    var DEG = Math.PI / 180;
    // Retrato (largura × altura), em mm.
    var PAPERS = { A4: [210, 297], A3: [297, 420], A2: [420, 594], A1: [594, 841] };
    var PROPERTY_FONTE = 'Área da Propriedade';
    var POINT_FONTE = 'Ponto informado';
    var FONT = 'Inter, "Segoe UI", Arial, sans-serif';
    var MAX_PIXELS = 50e6;      // folha exportada
    var MAX_MOSAIC = 40e6;      // fundo montado com os tiles
    var MAX_TILES = 2500;
    var MIN_SCALE = 250, MAX_SCALE = 20000000;
    var PREFS_KEY = 'terraview:compositor';
    var STYLES_KEY = 'terraview:compositor:estilos';

    // ------------------------------------------------------------------
    // Projeções
    // ------------------------------------------------------------------

    function merc(lon, lat) {
        var la = Math.max(Math.min(lat, 85.0511), -85.0511);
        return [R * lon * DEG, R * Math.log(Math.tan(Math.PI / 4 + la * DEG / 2))];
    }

    function unmerc(x, y) {
        return [x / R / DEG, (2 * Math.atan(Math.exp(y / R)) - Math.PI / 2) / DEG];
    }

    // UTM no elipsoide GRS80 (SIRGAS 2000), fórmulas de Snyder (USGS PP 1395):
    // erro milimétrico dentro do fuso.
    var GRS80_A = 6378137, GRS80_F = 1 / 298.257222101, K0 = 0.9996;
    var E2 = GRS80_F * (2 - GRS80_F), EP2 = E2 / (1 - E2), E4 = E2 * E2, E6 = E4 * E2;
    var M1 = 1 - E2 / 4 - 3 * E4 / 64 - 5 * E6 / 256;
    var M2 = 3 * E2 / 8 + 3 * E4 / 32 + 45 * E6 / 1024;
    var M3 = 15 * E4 / 256 + 45 * E6 / 1024;
    var M4 = 35 * E6 / 3072;

    function meridianArc(phi) {
        return GRS80_A * (M1 * phi - M2 * Math.sin(2 * phi) + M3 * Math.sin(4 * phi) - M4 * Math.sin(6 * phi));
    }

    function zoneOf(lon) {
        return Math.min(60, Math.max(1, Math.floor((lon + 180) / 6) + 1));
    }

    function centralMeridian(zone) {
        return (zone - 1) * 6 - 180 + 3;
    }

    function utmForward(lon, lat, zone, south) {
        var phi = lat * DEG, lam = (lon - centralMeridian(zone)) * DEG;
        var s = Math.sin(phi), c = Math.cos(phi), t = Math.tan(phi);
        var N = GRS80_A / Math.sqrt(1 - E2 * s * s), T = t * t, C = EP2 * c * c, A = lam * c;
        var A2 = A * A, A3 = A2 * A, A4 = A3 * A, A5 = A4 * A, A6 = A5 * A;
        var x = K0 * N * (A + (1 - T + C) * A3 / 6 + (5 - 18 * T + T * T + 72 * C - 58 * EP2) * A5 / 120);
        var y = K0 * (meridianArc(phi) + N * t * (A2 / 2 + (5 - T + 9 * C + 4 * C * C) * A4 / 24 +
            (61 - 58 * T + T * T + 600 * C - 330 * EP2) * A6 / 720));
        return [x + 500000, y + (south ? 10000000 : 0)];
    }

    function utmInverse(E, N, zone, south) {
        var x = E - 500000, y = N - (south ? 10000000 : 0);
        var mu = y / K0 / (GRS80_A * M1);
        var r = Math.sqrt(1 - E2), e1 = (1 - r) / (1 + r);
        var phi1 = mu + (3 * e1 / 2 - 27 * Math.pow(e1, 3) / 32) * Math.sin(2 * mu) +
            (21 * e1 * e1 / 16 - 55 * Math.pow(e1, 4) / 32) * Math.sin(4 * mu) +
            (151 * Math.pow(e1, 3) / 96) * Math.sin(6 * mu) +
            (1097 * Math.pow(e1, 4) / 512) * Math.sin(8 * mu);
        var s = Math.sin(phi1), c = Math.cos(phi1), t = Math.tan(phi1);
        var C1 = EP2 * c * c, T1 = t * t;
        var N1 = GRS80_A / Math.sqrt(1 - E2 * s * s);
        var R1 = GRS80_A * (1 - E2) / Math.pow(1 - E2 * s * s, 1.5);
        var D = x / (N1 * K0), D2 = D * D, D3 = D2 * D, D4 = D3 * D, D5 = D4 * D, D6 = D5 * D;
        var phi = phi1 - (N1 * t / R1) * (D2 / 2 - (5 + 3 * T1 + 10 * C1 - 4 * C1 * C1 - 9 * EP2) * D4 / 24 +
            (61 + 90 * T1 + 298 * C1 + 45 * T1 * T1 - 252 * EP2 - 3 * C1 * C1) * D6 / 720);
        var lam = (D - (1 + 2 * T1 + C1) * D3 / 6 +
            (5 - 2 * C1 + 28 * T1 - 3 * C1 * C1 + 8 * EP2 + 24 * T1 * T1) * D5 / 120) / c;
        return [centralMeridian(zone) + lam / DEG, phi / DEG];
    }

    // ------------------------------------------------------------------
    // Números
    // ------------------------------------------------------------------

    // Escalas "redondas" oferecidas pelo zoom: 1:1.000, 1:1.250, 1:1.500...
    var SCALE_MANTISSAS = [1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 7.5];
    var NICE_SCALES = (function () {
        var out = [];
        for (var k = 2; k <= 7; k++) {
            SCALE_MANTISSAS.forEach(function (m) {
                var v = Math.round(m * Math.pow(10, k));
                if (v >= MIN_SCALE && v <= MAX_SCALE) out.push(v);
            });
        }
        return out;
    })();

    function niceScaleUp(n) {
        for (var i = 0; i < NICE_SCALES.length; i++) if (NICE_SCALES[i] >= n * 0.999) return NICE_SCALES[i];
        return MAX_SCALE;
    }

    // Próxima escala redonda: dir < 0 aproxima (denominador menor), dir > 0 afasta.
    function stepScale(n, dir) {
        var i;
        if (dir < 0) {
            for (i = NICE_SCALES.length - 1; i >= 0; i--) if (NICE_SCALES[i] < n * 0.999) return NICE_SCALES[i];
            return NICE_SCALES[0];
        }
        for (i = 0; i < NICE_SCALES.length; i++) if (NICE_SCALES[i] > n * 1.001) return NICE_SCALES[i];
        return NICE_SCALES[NICE_SCALES.length - 1];
    }

    // Menor valor m·10^k (m em `mantissas`, crescente) que é >= v.
    function niceCeil(v, mantissas) {
        var p = Math.pow(10, Math.floor(Math.log10(v)));
        for (var i = 0; i < mantissas.length; i++) if (mantissas[i] * p >= v * 0.9999) return mantissas[i] * p;
        return 10 * p;
    }

    // Maior valor m·10^k (m em `mantissas`, crescente) que é <= v.
    function niceFloor(v, mantissas) {
        var p = Math.pow(10, Math.floor(Math.log10(v)));
        for (var i = mantissas.length - 1; i >= 0; i--) if (mantissas[i] * p <= v * 1.0001) return mantissas[i] * p;
        return p;
    }

    function fmt(n, decimals) {
        decimals = decimals || 0;
        return Number(n).toLocaleString('pt-BR', { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
    }

    // Até 2 casas, sem zeros à direita: 1,25 · 2,5 · 3.
    function fmtShort(n) {
        return Number(n).toLocaleString('pt-BR', { maximumFractionDigits: 2 });
    }

    function pad2(n) { return (n < 10 ? '0' : '') + n; }

    // Graus, minutos e segundos com o hemisfério em português (O/L, N/S).
    // Só mostra minutos/segundos se o intervalo da grade precisar deles.
    function dms(v, isLon, step) {
        var hemi = isLon ? (v < 0 ? 'O' : 'L') : (v < 0 ? 'S' : 'N');
        var t = Math.round(Math.abs(v) * 3600);
        var d = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = t % 60;
        var stepSec = Math.round(step * 3600);
        var showSec = stepSec % 60 !== 0, showMin = showSec || stepSec % 3600 !== 0;
        return d + '°' + (showMin ? pad2(m) + '\'' : '') + (showSec ? pad2(s) + '"' : '') + ' ' + hemi;
    }

    function plainText(html) {
        if (!html) return '';
        var doc = new DOMParser().parseFromString(String(html).replace(/<br\s*\/?>/gi, ' '), 'text/html');
        return (doc.body.textContent || '').replace(/\s+/g, ' ').trim();
    }

    // ------------------------------------------------------------------
    // Camadas (uma por base) e feições, já em Web Mercator
    // ------------------------------------------------------------------

    function grow(bbox, p) {
        if (p[0] < bbox[0]) bbox[0] = p[0];
        if (p[1] < bbox[1]) bbox[1] = p[1];
        if (p[0] > bbox[2]) bbox[2] = p[0];
        if (p[1] > bbox[3]) bbox[3] = p[1];
    }

    function emptyBbox() { return [Infinity, Infinity, -Infinity, -Infinity]; }

    function ringArea(r) {
        var a = 0;
        for (var i = 0, j = r.length - 1; i < r.length; j = i++) a += (r[j][0] + r[i][0]) * (r[j][1] - r[i][1]);
        return a / 2;
    }

    function inRing(p, r) {
        var inside = false;
        for (var i = 0, j = r.length - 1; i < r.length; j = i++) {
            if ((r[i][1] > p[1]) !== (r[j][1] > p[1]) &&
                p[0] < (r[j][0] - r[i][0]) * (p[1] - r[i][1]) / (r[j][1] - r[i][1]) + r[i][0]) inside = !inside;
        }
        return inside;
    }

    // Onde vai o rótulo: centroide do maior polígono (ou o centro do
    // retângulo dele, se o centroide cair fora, como num "U").
    function anchorOf(f) {
        if (f.outer) {
            var r = f.outer, a = 0, cx = 0, cy = 0;
            for (var i = 0, j = r.length - 1; i < r.length; j = i++) {
                var k = r[j][0] * r[i][1] - r[i][0] * r[j][1];
                a += k;
                cx += (r[j][0] + r[i][0]) * k;
                cy += (r[j][1] + r[i][1]) * k;
            }
            if (Math.abs(a) > 1e-9) {
                var c = [cx / (3 * a), cy / (3 * a)];
                if (inRing(c, r)) return c;
            }
            var b = emptyBbox();
            r.forEach(function (p) { grow(b, p); });
            return [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2];
        }
        if (f.lines.length) {
            var longest = f.lines.reduce(function (x, y) { return y.length > x.length ? y : x; });
            return longest[Math.floor(longest.length / 2)];
        }
        return f.points[0];
    }

    // "31.2000 ha" (formato do mapa do resultado) → "31,20 ha".
    function areaText(value) {
        var text = plainText(value), m = /^(-?\d+(?:\.\d+)?)\s*ha$/.exec(text);
        return m ? fmt(Number(m[1]), 2) + ' ha' : text;
    }

    function parseFeature(item) {
        var g = item.gj;
        if (typeof g === 'string') {
            try { g = JSON.parse(g); } catch (e) { return null; }
        }
        var f = { rings: [], lines: [], points: [], bbox: emptyBbox(), outer: null, outerArea: 0,
            label: plainText(item.label), area: areaText(item.area) };
        function pt(c) {
            var m = merc(c[0], c[1]);
            grow(f.bbox, m);
            return m;
        }
        function polygon(rings) {
            rings.forEach(function (ring, i) {
                if (!ring || ring.length < 3) return;
                var r = ring.map(pt);
                f.rings.push(r);
                if (i === 0) {
                    var a = Math.abs(ringArea(r));
                    if (!f.outer || a > f.outerArea) { f.outer = r; f.outerArea = a; }
                }
            });
        }
        (function walk(x) {
            if (!x) return;
            switch (x.type) {
                case 'FeatureCollection': (x.features || []).forEach(walk); break;
                case 'Feature': walk(x.geometry); break;
                case 'GeometryCollection': (x.geometries || []).forEach(walk); break;
                case 'Polygon': polygon(x.coordinates || []); break;
                case 'MultiPolygon': (x.coordinates || []).forEach(polygon); break;
                case 'LineString': f.lines.push((x.coordinates || []).map(pt)); break;
                case 'MultiLineString': (x.coordinates || []).forEach(function (l) { f.lines.push(l.map(pt)); }); break;
                case 'Point': f.points.push(pt(x.coordinates)); break;
                case 'MultiPoint': (x.coordinates || []).forEach(function (c) { f.points.push(pt(c)); }); break;
            }
        })(g);
        if (!f.rings.length && !f.lines.length && !f.points.length) return null;
        f.geo = g;  // GeoJSON original (lon/lat), para a vista 3D
        f.anchor = anchorOf(f);
        return f;
    }

    function defaultName(fonte) {
        if (fonte === PROPERTY_FONTE) return 'Imóvel analisado';
        return fonte.replace(/^Base de Dados\s+(d[aeo]s?\s+)?/i, '').replace(/^./, function (c) { return c.toUpperCase(); });
    }

    function defaultStyle(layer) {
        var isProperty = layer.fonte === PROPERTY_FONTE;
        var color = isProperty ? '#ff2a1f' : (layer.color || '#3388ff');
        var outlineOnly = isProperty || layer.fonte === 'Base de Dados Sicar' || layer.kind === 'line';
        return {
            visible: true,
            name: defaultName(layer.fonte),
            stroke: color,
            width: isProperty ? 0.6 : (layer.kind === 'line' ? 0.4 : 0.3),
            dash: 'solid',
            fill: outlineOnly ? 'none' : 'solid',
            fillColor: color,
            opacity: layer.kind === 'point' ? 100 : 35,
            size: 1.6,
            labels: 'none'
        };
    }

    function buildLayers(items, savedStyles) {
        var byFonte = {}, order = [];
        (items || []).forEach(function (item) {
            var fonte = item.fonte || 'Camada';
            if (!byFonte[fonte]) {
                byFonte[fonte] = { fonte: fonte, color: item.color, features: [], bbox: emptyBbox() };
                order.push(fonte);
            }
            var feat = parseFeature(item);
            if (!feat) return;
            byFonte[fonte].features.push(feat);
            grow(byFonte[fonte].bbox, [feat.bbox[0], feat.bbox[1]]);
            grow(byFonte[fonte].bbox, [feat.bbox[2], feat.bbox[3]]);
        });
        // O imóvel (ou o ponto) por cima de tudo; as bases na ordem da análise.
        order.sort(function (a, b) {
            var pa = a === PROPERTY_FONTE || a === POINT_FONTE, pb = b === PROPERTY_FONTE || b === POINT_FONTE;
            return pa === pb ? 0 : (pa ? -1 : 1);
        });
        return order.map(function (fonte) {
            var layer = byFonte[fonte];
            if (!layer.features.length) return null;
            var hasPoly = layer.features.some(function (f) { return f.rings.length; });
            var hasLine = layer.features.some(function (f) { return f.lines.length; });
            layer.kind = hasPoly ? 'poly' : (hasLine ? 'line' : 'point');
            layer.defaults = defaultStyle(layer);
            layer.style = Object.assign({}, layer.defaults, (savedStyles || {})[fonte] || {});
            return layer;
        }).filter(Boolean);
    }

    // ------------------------------------------------------------------
    // Layout da folha (tudo em mm)
    // ------------------------------------------------------------------

    function rect(x, y, w, h) { return { x: x, y: y, w: w, h: h }; }

    function shrink(r, d) { return rect(r.x + d, r.y + d, r.w - 2 * d, r.h - 2 * d); }

    function computeLayout(st) {
        var dims = PAPERS[st.paper] || PAPERS.A4;
        var land = st.orientation === 'landscape';
        var W = land ? dims[1] : dims[0], H = land ? dims[0] : dims[1];
        // Unidade do layout: 1 mm numa A4, maior nas folhas maiores, para
        // que a folha toda cresça na mesma proporção.
        var u = Math.min(W, H) / 210;
        var inner = rect(7 * u, 7 * u, W - 14 * u, H - 14 * u);
        var gutter = (st.grid.type !== 'none' && st.grid.labels) ? 6.5 * u : 0;
        var show = st.show;
        var hasInset = show.inset !== 'none';
        var lay = { W: W, H: H, u: u, inner: inner, landscape: land, blocks: {} };

        if (land) {
            var pw = 72 * u;
            lay.mapOuter = rect(inner.x, inner.y, inner.w - pw, inner.h);
            lay.panel = rect(inner.x + inner.w - pw, inner.y, pw, inner.h);
            var titleH = 30 * u, infoH = show.info ? 56 * u : 0, insetH = hasInset ? 56 * u : 0;
            var y = lay.panel.y;
            lay.blocks.title = rect(lay.panel.x, y, pw, titleH);
            y += titleH;
            var legendH = lay.panel.h - titleH - infoH - insetH;
            if (show.legend) lay.blocks.legend = rect(lay.panel.x, y, pw, legendH);
            y += legendH;
            if (hasInset) { lay.blocks.inset = rect(lay.panel.x, y, pw, insetH); y += insetH; }
            if (show.info) lay.blocks.info = rect(lay.panel.x, y, pw, infoH);
        } else {
            var tH = 17 * u;
            lay.blocks.title = rect(inner.x, inner.y, inner.w, tH);
            var cols = [];
            if (show.legend) cols.push(['legend', 0.38]);
            if (hasInset) cols.push(['inset', 0.26]);
            if (show.info) cols.push(['info', 0.36]);
            var bandH = cols.length ? 64 * u : 0;
            lay.mapOuter = rect(inner.x, inner.y + tH, inner.w, inner.h - tH - bandH);
            lay.panel = rect(inner.x, inner.y + inner.h - bandH, inner.w, bandH);
            var total = cols.reduce(function (s, c) { return s + c[1]; }, 0), x = inner.x;
            cols.forEach(function (c) {
                var w = inner.w * c[1] / total;
                lay.blocks[c[0]] = rect(x, lay.panel.y, w, bandH);
                x += w;
            });
        }
        lay.map = gutter ? shrink(lay.mapOuter, gutter) : lay.mapOuter;
        return lay;
    }

    // ------------------------------------------------------------------
    // Desenho
    // ------------------------------------------------------------------

    // Mercator (m) ↔ folha (mm), com o centro do mapa no centro da moldura.
    function makeProjector(lay, view, mpm) {
        var fx = lay.map.x + lay.map.w / 2, fy = lay.map.y + lay.map.h / 2;
        var P = {
            cx: view.cx, cy: view.cy, mpm: mpm, fx: fx, fy: fy,
            toMm: function (mx, my) { return [fx + (mx - view.cx) / mpm, fy - (my - view.cy) / mpm]; },
            toMerc: function (x, y) { return [view.cx + (x - fx) * mpm, view.cy - (y - fy) * mpm]; },
            toLonLat: function (x, y) { return unmerc(view.cx + (x - fx) * mpm, view.cy - (y - fy) * mpm); }
        };
        var a = P.toMerc(lay.map.x, lay.map.y + lay.map.h), b = P.toMerc(lay.map.x + lay.map.w, lay.map.y);
        P.bounds = [a[0], a[1], b[0], b[1]];
        return P;
    }

    function setFont(ctx, size, weight) {
        ctx.font = (weight || 400) + ' ' + size + 'px ' + FONT;
    }

    // Quebra `text` em linhas de até `maxW` (mm); a 1ª pode ser mais curta
    // (`firstW`, ao lado de um rótulo). Palavras compridas demais (número do
    // CAR) quebram depois dos hífens. Com `maxLines`, a última ganha "…".
    function wrapText(ctx, text, maxW, maxLines, firstW) {
        var tokens = [];
        String(text || '').split(/\s+/).filter(Boolean).forEach(function (word) {
            var pieces = ctx.measureText(word).width > Math.min(maxW, firstW == null ? maxW : firstW)
                ? word.split(/(?<=-)/) : [word];
            pieces.forEach(function (p, i) { tokens.push({ t: p, glue: i > 0 }); });
        });
        var lines = [], line = '';
        function limit() { return lines.length || firstW == null ? maxW : firstW; }
        tokens.forEach(function (tok) {
            var test = line ? line + (tok.glue ? '' : ' ') + tok.t : tok.t;
            if (ctx.measureText(test).width <= limit() || !line) {
                line = test;
            } else {
                lines.push(line);
                line = tok.t;
            }
        });
        if (line) lines.push(line);
        var cut = maxLines && lines.length > maxLines;
        if (cut) lines = lines.slice(0, maxLines);
        // Corta o que não couber (pedaço longo demais ou texto que sobrou).
        return lines.map(function (l, k) {
            var w = k || firstW == null ? maxW : firstW;
            var last = cut && k === lines.length - 1;
            if (!last && ctx.measureText(l).width <= w) return l;
            while (l.length > 1 && ctx.measureText(l + '…').width > w) l = l.slice(0, -1);
            return l.replace(/\s+$/, '') + '…';
        });
    }

    // Um ladrilho da hachura, em pixels da saída.
    function hatchTile(type, color, pxPerMm) {
        var p = Math.max(4, Math.round(1.8 * pxPerMm));
        var c = document.createElement('canvas');
        c.width = c.height = p;
        var g = c.getContext('2d');
        g.strokeStyle = color;
        g.fillStyle = color;
        g.lineWidth = Math.max(1, 0.2 * pxPerMm);
        g.beginPath();
        var o;
        if (type === 'hatch' || type === 'cross') {
            for (o = -p; o <= p; o += p) { g.moveTo(o, p); g.lineTo(o + p, 0); }
        }
        if (type === 'backhatch' || type === 'cross') {
            for (o = -p; o <= p; o += p) { g.moveTo(o, 0); g.lineTo(o + p, p); }
        }
        if (type === 'horizontal') { g.moveTo(0, p / 2); g.lineTo(p, p / 2); }
        if (type === 'vertical') { g.moveTo(p / 2, 0); g.lineTo(p / 2, p); }
        g.stroke();
        if (type === 'dots') {
            g.beginPath();
            g.arc(p / 2, p / 2, Math.max(0.8, 0.28 * pxPerMm), 0, 2 * Math.PI);
            g.fill();
        }
        return c;
    }

    function hatchPattern(ctx, type, color, pxPerMm) {
        var pattern = ctx.createPattern(hatchTile(type, color, pxPerMm), 'repeat');
        // Um pixel do padrão = um pixel da saída, qualquer que seja a escala do contexto.
        if (pattern.setTransform) pattern.setTransform(new DOMMatrix([1 / pxPerMm, 0, 0, 1 / pxPerMm, 0, 0]));
        return pattern;
    }

    function dashFor(style) {
        var w = Math.max(style.width, 0.1);
        if (style.dash === 'dashed') return [Math.max(1.6, 4 * w), Math.max(1, 2.4 * w)];
        if (style.dash === 'dotted') return [0.001, Math.max(0.7, 2.6 * w)];
        if (style.dash === 'dashdot') return [Math.max(1.6, 4 * w), Math.max(0.8, 2 * w), 0.001, Math.max(0.8, 2 * w)];
        return [];
    }

    function strokeStyled(ctx, style) {
        if (!(style.width > 0)) return;
        ctx.setLineDash(dashFor(style));
        ctx.lineCap = style.dash === 'dotted' || style.dash === 'dashdot' ? 'round' : 'butt';
        ctx.lineJoin = 'round';
        ctx.lineWidth = style.width;
        ctx.strokeStyle = style.stroke;
        ctx.stroke();
        ctx.setLineDash([]);
    }

    function fillStyled(ctx, style, pxPerMm) {
        if (style.fill === 'none') return;
        ctx.globalAlpha = Math.max(0, Math.min(1, style.opacity / 100));
        ctx.fillStyle = style.fill === 'solid' ? style.fillColor : hatchPattern(ctx, style.fill, style.fillColor, pxPerMm);
        ctx.fill('evenodd');
        ctx.globalAlpha = 1;
    }

    // Caminho das partes em mm, pulando vértices a menos de `tol` mm do
    // anterior (detalhe que não aparece na saída).
    function tracePath(ctx, P, parts, close, tol) {
        for (var k = 0; k < parts.length; k++) {
            var ring = parts[k], lx = 0, ly = 0;
            for (var i = 0; i < ring.length; i++) {
                var x = P.fx + (ring[i][0] - P.cx) / P.mpm, y = P.fy - (ring[i][1] - P.cy) / P.mpm;
                if (i === 0) {
                    ctx.moveTo(x, y);
                } else if (i === ring.length - 1 || Math.abs(x - lx) > tol || Math.abs(y - ly) > tol) {
                    ctx.lineTo(x, y);
                } else {
                    continue;
                }
                lx = x; ly = y;
            }
            if (close) ctx.closePath();
        }
    }

    function intersects(a, b) {
        return a[0] <= b[2] && a[2] >= b[0] && a[1] <= b[3] && a[3] >= b[1];
    }

    function drawLayers(ctx, layers, P, pxPerMm) {
        var tol = 0.6 / pxPerMm;
        for (var i = layers.length - 1; i >= 0; i--) {
            var layer = layers[i], st = layer.style;
            if (!st.visible || !intersects(layer.bbox, P.bounds)) continue;
            layer.features.forEach(function (f) {
                if (!intersects(f.bbox, P.bounds)) return;
                if (f.rings.length) {
                    ctx.beginPath();
                    tracePath(ctx, P, f.rings, true, tol);
                    fillStyled(ctx, st, pxPerMm);
                    strokeStyled(ctx, st);
                }
                if (f.lines.length) {
                    ctx.beginPath();
                    tracePath(ctx, P, f.lines, false, tol);
                    strokeStyled(ctx, st);
                }
                f.points.forEach(function (p) {
                    var m = P.toMm(p[0], p[1]);
                    ctx.beginPath();
                    ctx.arc(m[0], m[1], st.size, 0, 2 * Math.PI);
                    ctx.globalAlpha = Math.max(0.05, st.opacity / 100);
                    ctx.fillStyle = st.fillColor;
                    ctx.fill();
                    ctx.globalAlpha = 1;
                    ctx.lineWidth = Math.max(0.15, st.width);
                    ctx.strokeStyle = st.fill === 'none' ? st.stroke : '#ffffff';
                    ctx.stroke();
                });
            });
        }
    }

    function labelText(f, mode) {
        if (mode === 'label') return f.label;
        if (mode === 'area') return f.area;
        if (mode === 'both') return [f.label, f.area].filter(Boolean).join(' · ');
        return '';
    }

    function drawFeatureLabels(ctx, layers, P, lay) {
        var u = lay.u, size = 2.3 * u;
        setFont(ctx, size, 600);
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.lineJoin = 'round';
        for (var i = layers.length - 1; i >= 0; i--) {
            var layer = layers[i];
            if (!layer.style.visible || layer.style.labels === 'none') continue;
            layer.features.forEach(function (f) {
                var text = labelText(f, layer.style.labels);
                if (!text || !f.anchor) return;
                var m = P.toMm(f.anchor[0], f.anchor[1]);
                if (m[0] < lay.map.x || m[0] > lay.map.x + lay.map.w || m[1] < lay.map.y || m[1] > lay.map.y + lay.map.h) return;
                var lines = wrapText(ctx, text, 34 * u, 2), lh = size * 1.18;
                lines.forEach(function (line, k) {
                    var y = m[1] + (k - (lines.length - 1) / 2) * lh;
                    ctx.lineWidth = 0.7 * u;
                    ctx.strokeStyle = 'rgba(255,255,255,0.92)';
                    ctx.strokeText(line, m[0], y);
                    ctx.fillStyle = '#141414';
                    ctx.fillText(line, m[0], y);
                });
            });
        }
    }

    // --- Grade de coordenadas -------------------------------------------

    var UTM_STEPS = [1, 2, 2.5, 5];
    // Segundos de arco.
    var GEO_STEPS = [1, 2, 5, 10, 15, 20, 30, 60, 120, 300, 600, 900, 1200, 1800, 3600, 7200, 18000, 36000];

    function gridSystem(type, P) {
        if (type === 'utm') {
            var c = unmerc(P.cx, P.cy), zone = zoneOf(c[0]), south = c[1] < 0;
            return {
                type: 'utm', zone: zone, south: south,
                fwd: function (lon, lat) { return utmForward(lon, lat, zone, south); },
                inv: function (a, b) { return utmInverse(a, b, zone, south); }
            };
        }
        return { type: 'geo', fwd: function (lon, lat) { return [lon, lat]; }, inv: function (a, b) { return [a, b]; } };
    }

    function gridStep(grid, sys, span) {
        if (grid.interval > 0) return sys.type === 'utm' ? grid.interval : grid.interval / 3600;
        if (sys.type === 'utm') return niceCeil(span / 5, UTM_STEPS);
        var target = span * 3600 / 5;
        for (var i = 0; i < GEO_STEPS.length; i++) if (GEO_STEPS[i] >= target) return GEO_STEPS[i] / 3600;
        return GEO_STEPS[GEO_STEPS.length - 1] / 3600;
    }

    function gridExtent(sys, P, map) {
        var ext = emptyBbox(), n = 24;
        for (var i = 0; i <= n; i++) {
            [[map.x + map.w * i / n, map.y], [map.x + map.w * i / n, map.y + map.h],
                [map.x, map.y + map.h * i / n], [map.x + map.w, map.y + map.h * i / n]].forEach(function (p) {
                var ll = P.toLonLat(p[0], p[1]);
                grow(ext, sys.fwd(ll[0], ll[1]));
            });
        }
        return ext;
    }

    function gridInfo(st, P, lay) {
        if (st.grid.type === 'none') return null;
        var sys = gridSystem(st.grid.type, P);
        var ext = gridExtent(sys, P, lay.map);
        var step = gridStep(st.grid, sys, Math.max(ext[2] - ext[0], ext[3] - ext[1]));
        var a0 = Math.ceil(ext[0] / step), a1 = Math.floor(ext[2] / step);
        var b0 = Math.ceil(ext[1] / step), b1 = Math.floor(ext[3] / step);
        // Intervalo pequeno demais para a escala: a grade viraria um borrão.
        if ((a1 - a0) + (b1 - b0) > 160) return { sys: sys, step: step, tooDense: true };
        return { sys: sys, step: step, ext: ext, a0: a0, a1: a1, b0: b0, b1: b1 };
    }

    function drawGridLines(ctx, st, P, lay, g) {
        if (!g || g.tooDense) return;
        var u = lay.u, sys = g.sys, ext = g.ext;
        ctx.save();
        ctx.strokeStyle = st.grid.color;
        ctx.lineWidth = 0.14 * u;
        ctx.globalAlpha = 0.85;
        function lonlatToMm(ll) {
            var m = merc(ll[0], ll[1]);
            return P.toMm(m[0], m[1]);
        }
        if (st.grid.style === 'crosses') {
            var arm = 1.8 * u;
            ctx.lineWidth = 0.2 * u;
            ctx.beginPath();
            for (var i = g.a0; i <= g.a1; i++) {
                for (var j = g.b0; j <= g.b1; j++) {
                    var p = lonlatToMm(sys.inv(i * g.step, j * g.step));
                    if (p[0] < lay.map.x || p[0] > lay.map.x + lay.map.w || p[1] < lay.map.y || p[1] > lay.map.y + lay.map.h) continue;
                    ctx.moveTo(p[0] - arm, p[1]); ctx.lineTo(p[0] + arm, p[1]);
                    ctx.moveTo(p[0], p[1] - arm); ctx.lineTo(p[0], p[1] + arm);
                }
            }
            ctx.stroke();
        } else {
            var n = 32;
            ctx.beginPath();
            var k, v, t, q;
            for (k = g.a0; k <= g.a1; k++) {
                v = k * g.step;
                for (t = 0; t <= n; t++) {
                    q = lonlatToMm(sys.inv(v, ext[1] + (ext[3] - ext[1]) * t / n));
                    if (t) ctx.lineTo(q[0], q[1]); else ctx.moveTo(q[0], q[1]);
                }
            }
            for (k = g.b0; k <= g.b1; k++) {
                v = k * g.step;
                for (t = 0; t <= n; t++) {
                    q = lonlatToMm(sys.inv(ext[0] + (ext[2] - ext[0]) * t / n, v));
                    if (t) ctx.lineTo(q[0], q[1]); else ctx.moveTo(q[0], q[1]);
                }
            }
            ctx.stroke();
        }
        ctx.restore();
    }

    function gridLabel(g, value, isA) {
        if (g.sys.type === 'utm') return fmt(Math.round(value)) + (isA ? ' E' : ' N');
        return dms(value, isA, g.step);
    }

    // Rótulos na margem da moldura, onde cada linha da grade cruza a borda:
    // percorre cada lado e marca onde a coordenada passa por um múltiplo do intervalo.
    function drawGridLabels(ctx, st, P, lay, g) {
        if (!g || g.tooDense || !st.grid.labels) return;
        var u = lay.u, map = lay.map, size = 2.1 * u, off = 1.6 * u, tick = 1.2 * u, corner = 4 * u;
        setFont(ctx, size, 500);
        ctx.fillStyle = '#1b1b1b';
        ctx.strokeStyle = '#1b1b1b';
        ctx.lineWidth = 0.15 * u;
        var edges = [
            { side: 'top', x0: map.x, y0: map.y, x1: map.x + map.w, y1: map.y, coord: 0 },
            { side: 'bottom', x0: map.x, y0: map.y + map.h, x1: map.x + map.w, y1: map.y + map.h, coord: 0 },
            { side: 'left', x0: map.x, y0: map.y, x1: map.x, y1: map.y + map.h, coord: 1 },
            { side: 'right', x0: map.x + map.w, y0: map.y, x1: map.x + map.w, y1: map.y + map.h, coord: 1 }
        ];
        var n = 480;
        edges.forEach(function (e) {
            var prev = null;
            for (var i = 0; i <= n; i++) {
                var x = e.x0 + (e.x1 - e.x0) * i / n, y = e.y0 + (e.y1 - e.y0) * i / n;
                var ll = P.toLonLat(x, y), v = g.sys.fwd(ll[0], ll[1])[e.coord];
                var k = Math.floor(v / g.step);
                if (prev && k !== prev.k) {
                    var value = Math.max(k, prev.k) * g.step;
                    var t = (value - prev.v) / (v - prev.v);
                    var px = prev.x + (x - prev.x) * t, py = prev.y + (y - prev.y) * t;
                    var along = e.coord === 0 ? px - map.x : py - map.y, len = e.coord === 0 ? map.w : map.h;
                    if (along > corner && along < len - corner) label(e, px, py, gridLabel(g, value, e.coord === 0));
                }
                prev = { k: k, v: v, x: x, y: y };
            }
        });
        function label(e, x, y, text) {
            ctx.beginPath();
            if (e.side === 'top') { ctx.moveTo(x, y); ctx.lineTo(x, y - tick); }
            if (e.side === 'bottom') { ctx.moveTo(x, y); ctx.lineTo(x, y + tick); }
            if (e.side === 'left') { ctx.moveTo(x, y); ctx.lineTo(x - tick, y); }
            if (e.side === 'right') { ctx.moveTo(x, y); ctx.lineTo(x + tick, y); }
            ctx.stroke();
            ctx.save();
            ctx.textAlign = 'center';
            if (e.side === 'top') { ctx.textBaseline = 'bottom'; ctx.fillText(text, x, y - off); }
            if (e.side === 'bottom') { ctx.textBaseline = 'top'; ctx.fillText(text, x, y + off); }
            if (e.side === 'left' || e.side === 'right') {
                ctx.translate(e.side === 'left' ? x - off : x + off, y);
                ctx.rotate(-Math.PI / 2);
                ctx.textBaseline = e.side === 'left' ? 'bottom' : 'top';
                ctx.fillText(text, 0, 0);
            }
            ctx.restore();
        }
    }

    // --- Elementos dentro da moldura --------------------------------------

    function roundRect(ctx, x, y, w, h, r) {
        ctx.beginPath();
        ctx.moveTo(x + r, y);
        ctx.arcTo(x + w, y, x + w, y + h, r);
        ctx.arcTo(x + w, y + h, x, y + h, r);
        ctx.arcTo(x, y + h, x, y, r);
        ctx.arcTo(x, y, x + w, y, r);
        ctx.closePath();
    }

    function backing(ctx, x, y, w, h, u) {
        roundRect(ctx, x, y, w, h, 1.2 * u);
        ctx.fillStyle = 'rgba(255,255,255,0.9)';
        ctx.fill();
        ctx.lineWidth = 0.12 * u;
        ctx.strokeStyle = 'rgba(0,0,0,0.35)';
        ctx.stroke();
    }

    // Na vista 3D (`bearing` ≠ 0) a seta gira junto com o mapa, num disco.
    function drawNorth(ctx, lay, bearing) {
        var u = lay.u, w = 10 * u, h = 15 * u;
        var x = lay.map.x + lay.map.w - 3 * u - w, y = lay.map.y + 3 * u;
        if (bearing) {
            var r = 7 * u, ox = lay.map.x + lay.map.w - 3 * u - r, oy = lay.map.y + 3 * u + r;
            ctx.beginPath();
            ctx.arc(ox, oy, r, 0, 2 * Math.PI);
            ctx.fillStyle = 'rgba(255,255,255,0.9)';
            ctx.fill();
            ctx.lineWidth = 0.12 * u;
            ctx.strokeStyle = 'rgba(0,0,0,0.35)';
            ctx.stroke();
            var a = -bearing * DEG, nR = 5.1 * u;
            ctx.save();
            ctx.translate(ox, oy);
            ctx.rotate(a);
            var t = -3.2 * u, b = 2.9 * u, hw = 2.1 * u, nt = b - 1.8 * u;
            ctx.lineJoin = 'miter';
            ctx.lineWidth = 0.18 * u;
            ctx.strokeStyle = '#141414';
            ctx.beginPath();
            ctx.moveTo(0, t); ctx.lineTo(-hw, b); ctx.lineTo(0, nt); ctx.closePath();
            ctx.fillStyle = '#141414';
            ctx.fill();
            ctx.stroke();
            ctx.beginPath();
            ctx.moveTo(0, t); ctx.lineTo(hw, b); ctx.lineTo(0, nt); ctx.closePath();
            ctx.fillStyle = '#ffffff';
            ctx.fill();
            ctx.stroke();
            ctx.restore();
            // O "N" na ponta da seta, sempre de pé.
            setFont(ctx, 2.6 * u, 700);
            ctx.fillStyle = '#141414';
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            ctx.fillText('N', ox + Math.sin(a) * nR, oy - Math.cos(a) * nR);
            return;
        }
        backing(ctx, x, y, w, h, u);
        var cx = x + w / 2, top = y + 5.6 * u, bottom = y + h - 1.8 * u, half = 2.7 * u, notch = bottom - 2.4 * u;
        setFont(ctx, 3.3 * u, 700);
        ctx.fillStyle = '#141414';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'top';
        ctx.fillText('N', cx, y + 1.3 * u);
        ctx.lineJoin = 'miter';
        ctx.lineWidth = 0.18 * u;
        ctx.strokeStyle = '#141414';
        ctx.beginPath();
        ctx.moveTo(cx, top); ctx.lineTo(cx - half, bottom); ctx.lineTo(cx, notch); ctx.closePath();
        ctx.fillStyle = '#141414';
        ctx.fill();
        ctx.stroke();
        ctx.beginPath();
        ctx.moveTo(cx, top); ctx.lineTo(cx + half, bottom); ctx.lineTo(cx, notch); ctx.closePath();
        ctx.fillStyle = '#ffffff';
        ctx.fill();
        ctx.stroke();
    }

    function drawScaleBar(ctx, st, lay) {
        var u = lay.u, metersPerMm = st.scale / 1000;
        var total = niceFloor(lay.map.w * 0.24 * metersPerMm, [1, 2, 2.5, 5]);
        var len = total / metersPerMm;
        var km = total >= 1000, div = km ? 1000 : 1, unit = km ? 'km' : 'm';
        var segs = 4, size = 2.1 * u, barH = 1.3 * u, pad = 2.2 * u;
        setFont(ctx, size, 500);
        var lastLabel = fmtShort(total / div) + ' ' + unit;
        var caption = 'Escala 1:' + fmt(st.scale);
        setFont(ctx, 2.3 * u, 600);
        var capW = ctx.measureText(caption).width;
        setFont(ctx, size, 500);
        var w = Math.max(len + ctx.measureText(lastLabel).width / 2 + ctx.measureText('0').width / 2, capW) + 2 * pad;
        var h = pad + size + 0.9 * u + barH + 1.3 * u + 2.3 * u + pad * 0.8;
        var x = lay.map.x + 3 * u, y = lay.map.y + lay.map.h - 3 * u - h;
        backing(ctx, x, y, w, h, u);
        var bx = x + pad + ctx.measureText('0').width / 2, by = y + pad + size + 0.9 * u;
        ctx.fillStyle = '#141414';
        ctx.textBaseline = 'bottom';
        ctx.textAlign = 'center';
        ctx.fillText('0', bx, by - 0.5 * u);
        ctx.fillText(fmtShort(total / 2 / div), bx + len / 2, by - 0.5 * u);
        ctx.fillText(lastLabel, bx + len, by - 0.5 * u);
        for (var i = 0; i < segs; i++) {
            ctx.fillStyle = i % 2 ? '#ffffff' : '#141414';
            ctx.fillRect(bx + len * i / segs, by, len / segs, barH);
        }
        ctx.lineWidth = 0.14 * u;
        ctx.strokeStyle = '#141414';
        ctx.strokeRect(bx, by, len, barH);
        setFont(ctx, 2.3 * u, 600);
        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        ctx.fillStyle = '#141414';
        ctx.fillText(caption, x + pad, by + barH + 1.3 * u);
    }

    // --- Painel (título, legenda, localização, informações) ----------------

    function blockHeading(ctx, text, r, u) {
        setFont(ctx, 2.2 * u, 700);
        ctx.fillStyle = '#5c5443';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        ctx.fillText(text.toUpperCase(), r.x + 3.2 * u, r.y + 3 * u);
    }

    function drawTitle(ctx, st, lay) {
        var r = lay.blocks.title, u = lay.u, pad = 3.2 * u;
        ctx.fillStyle = '#141414';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        var title = st.title || 'Mapa';
        if (lay.landscape) {
            setFont(ctx, 4.4 * u, 700);
            var lines = wrapText(ctx, title, r.w - 2 * pad, 3), y = r.y + pad;
            lines.forEach(function (l) { ctx.fillText(l, r.x + pad, y); y += 5.2 * u; });
            if (st.subtitle) {
                setFont(ctx, 2.6 * u, 400);
                ctx.fillStyle = '#4a4436';
                wrapText(ctx, st.subtitle, r.w - 2 * pad, 3).forEach(function (l) {
                    ctx.fillText(l, r.x + pad, y + 0.6 * u);
                    y += 3.3 * u;
                });
            }
        } else {
            setFont(ctx, 5 * u, 700);
            ctx.fillText(wrapText(ctx, title, r.w - 2 * pad, 1)[0] || '', r.x + pad, r.y + 2.6 * u);
            if (st.subtitle) {
                setFont(ctx, 2.8 * u, 400);
                ctx.fillStyle = '#4a4436';
                ctx.fillText(wrapText(ctx, st.subtitle, r.w - 2 * pad, 1)[0] || '', r.x + pad, r.y + 9.4 * u);
            }
        }
    }

    function drawSwatch(ctx, layer, x, y, w, h, pxPerMm) {
        var s = layer.style;
        ctx.save();
        if (layer.kind === 'point') {
            var p = { fill: s.fill, fillColor: s.fillColor, stroke: s.stroke, opacity: s.opacity, width: s.width, size: Math.min(s.size, h / 2) };
            ctx.beginPath();
            ctx.arc(x + w / 2, y + h / 2, p.size, 0, 2 * Math.PI);
            ctx.globalAlpha = Math.max(0.05, p.opacity / 100);
            ctx.fillStyle = p.fillColor;
            ctx.fill();
            ctx.globalAlpha = 1;
            ctx.lineWidth = Math.max(0.15, p.width);
            ctx.strokeStyle = p.fill === 'none' ? p.stroke : '#ffffff';
            ctx.stroke();
        } else if (layer.kind === 'line') {
            ctx.beginPath();
            ctx.moveTo(x, y + h / 2);
            ctx.lineTo(x + w, y + h / 2);
            strokeStyled(ctx, s);
        } else {
            var inset = Math.min(s.width, h / 3) / 2;
            ctx.beginPath();
            ctx.rect(x + inset, y + inset, w - 2 * inset, h - 2 * inset);
            fillStyled(ctx, s, pxPerMm);
            strokeStyled(ctx, s);
        }
        ctx.restore();
    }

    function drawLegend(ctx, st, layers, lay, pxPerMm) {
        var r = lay.blocks.legend;
        if (!r) return;
        var u = lay.u;
        blockHeading(ctx, 'Legenda', r, u);
        var visible = layers.filter(function (l) { return l.style.visible; });
        var top = r.y + 8.4 * u, avail = r.y + r.h - 2.5 * u - top;
        var x = r.x + 3.2 * u, textX = x + 9 * u, maxW = r.x + r.w - 3 * u - textX;
        // Encolhe até 70% antes de cortar a lista.
        var f = 1, rows;
        function measure(scale) {
            setFont(ctx, 2.5 * u * scale, 400);
            return visible.map(function (l) {
                var lines = wrapText(ctx, l.style.name || l.fonte, maxW, 2);
                return { layer: l, lines: lines, h: Math.max(4.4 * u * scale, lines.length * 3.1 * u * scale) + 1.6 * u * scale };
            });
        }
        for (; f >= 0.7; f -= 0.05) {
            rows = measure(f);
            if (rows.reduce(function (s, row) { return s + row.h; }, 0) <= avail) break;
        }
        f = Math.max(f, 0.7);
        rows = measure(f);
        var y = top, shown = 0;
        for (var i = 0; i < rows.length; i++) {
            var row = rows[i];
            var rest = rows.length - i - 1;
            if (y + row.h > top + avail || (rest && y + row.h + 3.5 * u > top + avail && y + row.h + rows[i + 1].h > top + avail)) {
                if (y + 3.5 * u <= top + avail + 1.6 * u) {
                    setFont(ctx, 2.3 * u * f, 400);
                    ctx.fillStyle = '#5c5443';
                    ctx.textBaseline = 'top';
                    ctx.fillText('+ ' + (rows.length - shown) + ' camada' + (rows.length - shown > 1 ? 's' : '') + ' (sem espaço)', x, y);
                }
                break;
            }
            var swH = 4.4 * u * f, swW = 7 * u * f;
            drawSwatch(ctx, row.layer, x, y, swW, swH, pxPerMm);
            setFont(ctx, 2.5 * u * f, 400);
            ctx.fillStyle = '#141414';
            ctx.textAlign = 'left';
            ctx.textBaseline = 'middle';
            var textTop = y + swH / 2 - (row.lines.length - 1) * 3.1 * u * f / 2;
            row.lines.forEach(function (l, k) { ctx.fillText(l, x + swW + 2 * u * f, textTop + k * 3.1 * u * f); });
            y += row.h;
            shown++;
        }
        if (!visible.length) {
            setFont(ctx, 2.4 * u, 400);
            ctx.fillStyle = '#75694f';
            ctx.textBaseline = 'top';
            ctx.fillText('Nenhuma camada visível.', x, top);
        }
    }

    function insetGeometry(ufs) {
        return (ufs && ufs.features || []).map(function (feat) {
            var rings = [], bbox = emptyBbox();
            (function walk(g) {
                if (!g) return;
                if (g.type === 'Polygon') g.coordinates.forEach(function (r) { rings.push(r); r.forEach(function (p) { grow(bbox, p); }); });
                else if (g.type === 'MultiPolygon') g.coordinates.forEach(function (c) { walk({ type: 'Polygon', coordinates: c }); });
            })(feat.geometry);
            return { sigla: (feat.properties || {}).sigla || '', nome: (feat.properties || {}).nome || '', rings: rings, bbox: bbox };
        }).filter(function (u) { return u.rings.length; });
    }

    function ufAt(ufs, p) {
        for (var i = 0; i < ufs.length; i++) {
            var inside = false;
            ufs[i].rings.forEach(function (r) { if (inRing(p, r)) inside = !inside; });
            if (inside) return ufs[i];
        }
        return null;
    }

    function drawInset(ctx, st, lay, P, ufs, focus, perspective) {
        var r = lay.blocks.inset;
        if (!r) return;
        var u = lay.u;
        blockHeading(ctx, 'Localização', r, u);
        var box = rect(r.x + 3.2 * u, r.y + 8.4 * u, r.w - 6.4 * u, r.h - 14 * u);
        if (!ufs || !ufs.length) {
            setFont(ctx, 2.3 * u, 400);
            ctx.fillStyle = '#75694f';
            ctx.textBaseline = 'top';
            ctx.fillText('Carregando o mapa do Brasil…', box.x, box.y);
            return;
        }
        var here = focus || P.toLonLat(P.fx, P.fy);
        var uf = ufAt(ufs, here);
        var bbox;
        if (st.show.inset === 'estado' && uf) {
            var dx = (uf.bbox[2] - uf.bbox[0]) * 0.12, dy = (uf.bbox[3] - uf.bbox[1]) * 0.12;
            bbox = [uf.bbox[0] - dx, uf.bbox[1] - dy, uf.bbox[2] + dx, uf.bbox[3] + dy];
        } else {
            bbox = emptyBbox();
            ufs.forEach(function (f) { grow(bbox, [f.bbox[0], f.bbox[1]]); grow(bbox, [f.bbox[2], f.bbox[3]]); });
        }
        // Equiretangular com o cosseno da latitude média.
        var k = Math.cos((bbox[1] + bbox[3]) / 2 * DEG);
        var gw = (bbox[2] - bbox[0]) * k, gh = bbox[3] - bbox[1];
        var s = Math.min(box.w / gw, box.h / gh);
        var ox = box.x + (box.w - gw * s) / 2, oy = box.y + (box.h - gh * s) / 2;
        function pt(lon, lat) { return [ox + (lon - bbox[0]) * k * s, oy + (bbox[3] - lat) * s]; }
        ctx.save();
        ctx.beginPath();
        ctx.rect(box.x, box.y, box.w, box.h);
        ctx.clip();
        ctx.fillStyle = '#eef3f6';
        ctx.fillRect(box.x, box.y, box.w, box.h);
        ufs.forEach(function (f) {
            if (f.bbox[2] < bbox[0] || f.bbox[0] > bbox[2] || f.bbox[3] < bbox[1] || f.bbox[1] > bbox[3]) return;
            ctx.beginPath();
            f.rings.forEach(function (ring) {
                ring.forEach(function (c, i) {
                    var p = pt(c[0], c[1]);
                    if (i) ctx.lineTo(p[0], p[1]); else ctx.moveTo(p[0], p[1]);
                });
                ctx.closePath();
            });
            ctx.fillStyle = f === uf ? '#f3e3bc' : '#f7f5ef';
            ctx.fill('evenodd');
            ctx.lineWidth = f === uf ? 0.22 * u : 0.1 * u;
            ctx.strokeStyle = f === uf ? '#b9622f' : '#9c9688';
            ctx.stroke();
        });
        // No modo "estado", o retângulo da área do mapa (se couber); senão, um ponto.
        // Na perspectiva a área do mapa não é um retângulo: só o ponto.
        var a = P.toLonLat(lay.map.x, lay.map.y), b = P.toLonLat(lay.map.x + lay.map.w, lay.map.y + lay.map.h);
        var pa = pt(a[0], a[1]), pb = pt(b[0], b[1]);
        if (!perspective && pb[0] - pa[0] > 2 * u && pb[1] - pa[1] > 2 * u) {
            ctx.lineWidth = 0.3 * u;
            ctx.strokeStyle = '#d61f1f';
            ctx.strokeRect(pa[0], pa[1], pb[0] - pa[0], pb[1] - pa[1]);
        } else {
            var c = pt(here[0], here[1]);
            ctx.beginPath();
            ctx.arc(c[0], c[1], 1.1 * u, 0, 2 * Math.PI);
            ctx.fillStyle = '#d61f1f';
            ctx.fill();
            ctx.lineWidth = 0.25 * u;
            ctx.strokeStyle = '#ffffff';
            ctx.stroke();
        }
        ctx.restore();
        ctx.lineWidth = 0.12 * u;
        ctx.strokeStyle = '#8a8474';
        ctx.strokeRect(box.x, box.y, box.w, box.h);
        setFont(ctx, 2.1 * u, 400);
        ctx.fillStyle = '#5c5443';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        var caption = st.show.inset === 'estado' && uf ? uf.nome : ('Brasil' + (uf ? ' · ' + uf.nome : ''));
        ctx.fillText(caption, box.x, box.y + box.h + 1.2 * u);
    }

    function referenceRows(st, P, g, basemap, d3) {
        var rows = [];
        var c = unmerc(P.cx, P.cy);
        if (d3) {
            rows.push(['Datum', 'SIRGAS 2000']);
            rows.push(['Relevo', 'exagerado ' + fmtShort(d3.exaggeration) + '× · ' + TERRAIN_CREDIT]);
            if (basemap && basemap.credit) rows.push(['Fundo', basemap.credit]);
            return rows;
        }
        if (st.grid.type === 'utm') {
            var zone = g ? g.sys.zone : zoneOf(c[0]), south = g ? g.sys.south : c[1] < 0;
            rows.push(['Coordenadas', 'UTM, fuso ' + zone + (south ? 'S' : 'N') + ' · SIRGAS 2000']);
        } else if (st.grid.type === 'geo') {
            rows.push(['Coordenadas', 'Geográficas · SIRGAS 2000']);
        } else {
            rows.push(['Datum', 'SIRGAS 2000']);
        }
        rows.push(['Projeção do mapa', 'Pseudo-Mercator (EPSG:3857)']);
        if (basemap && basemap.credit) rows.push(['Fundo', basemap.credit]);
        return rows;
    }

    function drawInfo(ctx, st, lay, P, g, basemap, d3) {
        var r = lay.blocks.info;
        if (!r) return;
        var u = lay.u, info = st.info;
        blockHeading(ctx, 'Informações', r, u);
        var rows = [];
        if (info.imovel) rows.push(['Imóvel', info.imovel]);
        if (info.municipio) rows.push(['Município', info.municipio]);
        if (info.area) rows.push(['Área', info.area]);
        if (d3) rows.push(['Vista', 'perspectiva 3D, sem escala (inclinação ' + Math.round(d3.pitch) + '°)']);
        else rows.push(['Escala', '1:' + fmt(st.scale) + (st.paper ? ' (folha ' + st.paper + ')' : '')]);
        rows = rows.concat(referenceRows(st, P, g, basemap, d3));
        if (info.responsavel) rows.push(['Responsável técnico', info.responsavel + (info.registro ? ' · ' + info.registro : '')]);
        else if (info.registro) rows.push(['Registro', info.registro]);
        if (info.data) rows.push(['Data', info.data]);
        if (info.obs) rows.push(['Observações', info.obs]);
        var x = r.x + 3.2 * u, maxW = r.w - 6.4 * u, top = r.y + 8.4 * u, bottom = r.y + r.h - 6 * u;
        var f = 1, laid;
        function layout(scale) {
            var out = [], h = 0;
            rows.forEach(function (row) {
                setFont(ctx, 2.35 * u * scale, 700);
                var label = row[0] + ': ';
                var lw = ctx.measureText(label).width;
                setFont(ctx, 2.35 * u * scale, 400);
                var lines = wrapText(ctx, row[1], maxW, 3, maxW - lw);
                out.push({ label: label, lw: lw, lines: lines });
                h += lines.length * 3.15 * u * scale + 0.6 * u * scale;
            });
            return { rows: out, h: h };
        }
        for (; f >= 0.72; f -= 0.04) {
            laid = layout(f);
            if (laid.h <= bottom - top) break;
        }
        f = Math.max(f, 0.72);
        laid = layout(f);
        var y = top;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        laid.rows.forEach(function (row) {
            if (y + 3 * u * f > bottom) return;
            setFont(ctx, 2.35 * u * f, 700);
            ctx.fillStyle = '#3f382a';
            ctx.fillText(row.label, x, y);
            setFont(ctx, 2.35 * u * f, 400);
            ctx.fillStyle = '#141414';
            row.lines.forEach(function (l, k) {
                if (y + 3 * u * f > bottom) return;
                ctx.fillText(l, k ? x : x + row.lw, y);
                y += 3.15 * u * f;
            });
            y += 0.6 * u * f;
        });
        setFont(ctx, 1.9 * u, 400);
        ctx.fillStyle = '#8a8474';
        ctx.textBaseline = 'bottom';
        ctx.fillText('Elaborado no TerraView', x, r.y + r.h - 2.2 * u);
    }

    function drawPanelFrame(ctx, lay) {
        var u = lay.u;
        ctx.strokeStyle = '#1b1b1b';
        ctx.lineWidth = 0.22 * u;
        ctx.beginPath();
        var inner = lay.inner;
        if (lay.landscape) {
            ctx.moveTo(lay.panel.x, inner.y);
            ctx.lineTo(lay.panel.x, inner.y + inner.h);
            ['legend', 'inset', 'info'].forEach(function (k) {
                var b = lay.blocks[k];
                if (b) { ctx.moveTo(b.x, b.y); ctx.lineTo(b.x + b.w, b.y); }
            });
            if (!lay.blocks.legend) {
                var t = lay.blocks.title;
                ctx.moveTo(t.x, t.y + t.h); ctx.lineTo(t.x + t.w, t.y + t.h);
            }
        } else {
            var t2 = lay.blocks.title;
            ctx.moveTo(t2.x, t2.y + t2.h); ctx.lineTo(t2.x + t2.w, t2.y + t2.h);
            if (lay.panel.h) {
                ctx.moveTo(inner.x, lay.panel.y); ctx.lineTo(inner.x + inner.w, lay.panel.y);
                ['inset', 'info'].forEach(function (k) {
                    var b = lay.blocks[k];
                    if (b && b.x > inner.x + 0.1) { ctx.moveTo(b.x, b.y); ctx.lineTo(b.x, b.y + b.h); }
                });
            }
        }
        ctx.stroke();
        ctx.lineWidth = 0.4 * u;
        ctx.strokeRect(inner.x, inner.y, inner.w, inner.h);
    }

    /**
     * Desenha a folha inteira num contexto já escalado para mm.
     * opts: `preview` (não pinta o fundo da moldura: o Leaflet está por
     * baixo), `pxPerMm`, `mosaic` (fundo exportado), `ufs`, `focus`
     * (lon/lat do imóvel, para o mapa de localização) e `basemap`.
     * Na vista 3D, `d3` ({pitch, bearing, exaggeration, image}): o MapLibre
     * desenha fundo e camadas (`image` é a foto dele, na exportação), `P`
     * projeta pela câmera 3D e a folha fica sem grade e sem barra de escala.
     */
    function renderPage(ctx, st, layers, lay, P, opts) {
        var u = lay.u, d3 = opts.d3 || null;
        if (!opts.preview) {
            ctx.fillStyle = '#ffffff';
            ctx.fillRect(0, 0, lay.W, lay.H);
        }
        var g = d3 ? null : gridInfo(st, P, lay);
        ctx.save();
        ctx.beginPath();
        ctx.rect(lay.map.x, lay.map.y, lay.map.w, lay.map.h);
        ctx.clip();
        ctx.imageSmoothingEnabled = true;
        ctx.imageSmoothingQuality = 'high';
        if (d3) {
            if (d3.image) ctx.drawImage(d3.image, lay.map.x, lay.map.y, lay.map.w, lay.map.h);
        } else {
            if (opts.mosaic) {
                var m = opts.mosaic, tl = P.toMm(m.x0, m.y0);
                ctx.drawImage(m.canvas, tl[0], tl[1], m.canvas.width * m.res / P.mpm, m.canvas.height * m.res / P.mpm);
            }
            drawLayers(ctx, layers, P, opts.pxPerMm);
            drawGridLines(ctx, st, P, lay, g);
        }
        drawFeatureLabels(ctx, layers, P, lay);
        ctx.restore();
        ctx.lineWidth = 0.3 * u;
        ctx.strokeStyle = '#1b1b1b';
        ctx.strokeRect(lay.map.x, lay.map.y, lay.map.w, lay.map.h);
        if (!d3) drawGridLabels(ctx, st, P, lay, g);
        if (st.show.north) drawNorth(ctx, lay, d3 ? d3.bearing : 0);
        if (st.show.scalebar && !d3) drawScaleBar(ctx, st, lay);
        drawPanelFrame(ctx, lay);
        drawTitle(ctx, st, lay);
        drawLegend(ctx, st, layers, lay, opts.pxPerMm);
        drawInset(ctx, st, lay, P, opts.ufs, opts.focus, !!d3);
        drawInfo(ctx, st, lay, P, g, opts.basemap, d3);
        return g;
    }

    // ------------------------------------------------------------------
    // Exportação
    // ------------------------------------------------------------------

    function tileUrl(bm, x, y, z) {
        var sub = 'abc'[Math.abs(x + y) % 3];
        return bm.url.replace('{s}', sub).replace('{z}', z).replace('{x}', x).replace('{y}', y).replace('{r}', '');
    }

    function loadImage(url) {
        return fetch(url, { credentials: 'same-origin' })
            .then(function (r) { return r.ok ? r.blob().then(function (b) { return createImageBitmap(b); }) : null; })
            .catch(function () { return null; });
    }

    // Mosaico dos tiles do fundo que cobrem a moldura, no zoom cuja
    // resolução mais se aproxima da saída (sem passar do zoom nativo).
    function buildMosaic(bm, P, lay, pxPerMm, onProgress) {
        var mppxOut = P.mpm / pxPerMm;
        var z = Math.min(bm.maxNative, Math.max(1, Math.round(Math.log2(2 * HALF / (TILE * mppxOut)))));
        var b = P.bounds, res, px0, px1, py0, py1, tx0, tx1, ty0, ty1;
        for (; z >= 1; z--) {
            res = 2 * HALF / (TILE * Math.pow(2, z));
            px0 = Math.floor((b[0] + HALF) / res); px1 = Math.ceil((b[2] + HALF) / res);
            py0 = Math.floor((HALF - b[3]) / res); py1 = Math.ceil((HALF - b[1]) / res);
            tx0 = Math.floor(px0 / TILE); tx1 = Math.floor((px1 - 1) / TILE);
            ty0 = Math.floor(py0 / TILE); ty1 = Math.floor((py1 - 1) / TILE);
            if ((px1 - px0) * (py1 - py0) <= MAX_MOSAIC && (tx1 - tx0 + 1) * (ty1 - ty0 + 1) <= MAX_TILES) break;
        }
        var canvas = document.createElement('canvas');
        canvas.width = px1 - px0;
        canvas.height = py1 - py0;
        var ctx = canvas.getContext('2d');
        if (!ctx) return Promise.reject(new Error('Memória insuficiente para montar a imagem de fundo. Escolha uma resolução menor.'));
        var n = Math.pow(2, z), jobs = [];
        for (var tx = tx0; tx <= tx1; tx++) {
            for (var ty = ty0; ty <= ty1; ty++) {
                if (ty >= 0 && ty < n) jobs.push({ x: tx, y: ty, url: tileUrl(bm, ((tx % n) + n) % n, ty, z) });
            }
        }
        var done = 0, failed = 0, next = 0;
        function worker() {
            if (next >= jobs.length) return Promise.resolve();
            var job = jobs[next++];
            return loadImage(job.url).then(function (img) {
                if (img) ctx.drawImage(img, job.x * TILE - px0, job.y * TILE - py0, TILE, TILE);
                else failed++;
                done++;
                onProgress('Baixando a imagem de fundo… ' + Math.round(done / jobs.length * 100) + '%');
                return worker();
            });
        }
        var pool = [];
        for (var i = 0; i < 8; i++) pool.push(worker());
        return Promise.all(pool).then(function () {
            if (jobs.length && failed === jobs.length) throw new Error('O servidor do mapa de fundo não respondeu. Tente de novo ou escolha outro fundo.');
            return { canvas: canvas, x0: px0 * res - HALF, y0: HALF - py0 * res, res: res, failed: failed };
        });
    }

    function canvasBlob(canvas, type, quality) {
        return new Promise(function (resolve, reject) {
            canvas.toBlob(function (b) {
                if (b) resolve(b);
                else reject(new Error('O navegador não conseguiu gerar a imagem (memória). Escolha uma resolução menor.'));
            }, type, quality);
        });
    }

    function utf16Hex(text) {
        var hex = 'FEFF';
        for (var i = 0; i < text.length; i++) hex += ('0000' + text.charCodeAt(i).toString(16).toUpperCase()).slice(-4);
        return '<' + hex + '>';
    }

    /** PDF de uma página com a imagem JPEG ocupando a folha inteira. */
    function jpegToPdf(jpeg, pxW, pxH, wMm, hMm, title) {
        var wPt = (wMm / 25.4 * 72).toFixed(2), hPt = (hMm / 25.4 * 72).toFixed(2);
        var enc = new TextEncoder(), chunks = [], offsets = [], length = 0;
        function push(part) {
            var bytes = typeof part === 'string' ? enc.encode(part) : part;
            chunks.push(bytes);
            length += bytes.length;
        }
        function obj(n, body) {
            offsets[n] = length;
            push(n + ' 0 obj\n' + body + '\nendobj\n');
        }
        push('%PDF-1.4\n');
        push(new Uint8Array([0x25, 0xE2, 0xE3, 0xCF, 0xD3, 0x0A]));
        obj(1, '<< /Type /Catalog /Pages 2 0 R >>');
        obj(2, '<< /Type /Pages /Kids [3 0 R] /Count 1 >>');
        obj(3, '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ' + wPt + ' ' + hPt + '] ' +
            '/Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>');
        offsets[4] = length;
        push('4 0 obj\n<< /Type /XObject /Subtype /Image /Width ' + pxW + ' /Height ' + pxH +
            ' /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ' + jpeg.length + ' >>\nstream\n');
        push(jpeg);
        push('\nendstream\nendobj\n');
        var content = 'q ' + wPt + ' 0 0 ' + hPt + ' 0 0 cm /Im0 Do Q';
        obj(5, '<< /Length ' + content.length + ' >>\nstream\n' + content + '\nendstream');
        var d = new Date(), stamp = 'D:' + d.getFullYear() + pad2(d.getMonth() + 1) + pad2(d.getDate()) +
            pad2(d.getHours()) + pad2(d.getMinutes()) + pad2(d.getSeconds());
        obj(6, '<< /Title ' + utf16Hex(title || 'Mapa') + ' /Producer (TerraView) /CreationDate (' + stamp + ') >>');
        var xref = length;
        var table = 'xref\n0 7\n0000000000 65535 f \n';
        for (var i = 1; i <= 6; i++) table += ('0000000000' + offsets[i]).slice(-10) + ' 00000 n \n';
        push(table + 'trailer\n<< /Size 7 /Root 1 0 R /Info 6 0 R >>\nstartxref\n' + xref + '\n%%EOF\n');
        return new Blob(chunks, { type: 'application/pdf' });
    }

    function saveBlob(blob, filename) {
        var a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 2000);
    }

    function slugify(text) {
        return String(text || 'mapa').normalize('NFD').replace(/[̀-ͯ]/g, '')
            .replace(/[^A-Za-z0-9]+/g, '-').replace(/^-+|-+$/g, '').toLowerCase().slice(0, 60) || 'mapa';
    }

    // ------------------------------------------------------------------
    // Fundos
    // ------------------------------------------------------------------

    function basemapList(imagery) {
        var list = [{
            key: 'esri', name: 'Satélite (Esri)', dark: true, maxNative: 17,
            url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
            credit: 'Esri World Imagery (Esri, Maxar, Earthstar Geographics)'
        }];
        if (imagery && imagery.google_tile_url) {
            list.push({ key: 'google', name: 'Satélite (Google)', dark: true, maxNative: 19, url: imagery.google_tile_url, credit: 'Imagens © Google' });
        }
        list.push(
            { key: 'osm', name: 'Ruas (OpenStreetMap)', maxNative: 19, url: 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', credit: '© colaboradores do OpenStreetMap' },
            { key: 'carto', name: 'Claro (Carto)', maxNative: 19, url: 'https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png', credit: '© CARTO, © OpenStreetMap' },
            { key: 'topo', name: 'Topográfico (OpenTopoMap)', maxNative: 17, url: 'https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png', credit: '© OpenTopoMap (CC-BY-SA), © OpenStreetMap' },
            { key: 'none', name: 'Sem fundo (branco)', url: null, credit: '' }
        );
        return list;
    }

    // ------------------------------------------------------------------
    // Vista 3D (MapLibre): fundo sobre o relevo, em perspectiva
    // ------------------------------------------------------------------

    var MAPLIBRE_BASE = 'https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl';
    // Relevo: Terrain Tiles da AWS (Mapzen), os mesmos do mapa 3D e do relatório.
    var TERRAIN_URL = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png';
    var TERRAIN_MAX_ZOOM = 14;
    var TERRAIN_CREDIT = 'Terrain Tiles (AWS/Mapzen)';
    var MAX_3D_SIDE = 8192;         // lado máximo da foto 3D exportada (px)
    var MAX_3D_PIXELS = 40e6;
    var EXPORT_3D_CSS = 2560;       // lado maior do mapa fora da tela, em px CSS
    var EXPORT_3D_TIMEOUT = 60000;  // depois disso sai como estiver
    var maplibrePromise = null;

    function loadMaplibre() {
        if (global.maplibregl) return Promise.resolve(global.maplibregl);
        if (maplibrePromise) return maplibrePromise;
        maplibrePromise = new Promise(function (resolve, reject) {
            if (!document.querySelector('link[data-maplibre]')) {
                var css = document.createElement('link');
                css.rel = 'stylesheet';
                css.href = MAPLIBRE_BASE + '.css';
                css.setAttribute('data-maplibre', '');
                document.head.appendChild(css);
            }
            var s = document.createElement('script');
            s.src = MAPLIBRE_BASE + '.js';
            s.async = true;
            s.onload = function () {
                if (global.maplibregl) resolve(global.maplibregl);
                else reject(new Error('O mapa 3D não carregou.'));
            };
            s.onerror = function () {
                maplibrePromise = null;  // deixa tentar de novo
                s.remove();
                reject(new Error('Não foi possível baixar o mapa 3D. Confira a internet e tente de novo.'));
            };
            document.head.appendChild(s);
        });
        return maplibrePromise;
    }

    // Maior lado de imagem que a placa de vídeo desenha (0 = sem WebGL).
    function webglMaxSide() {
        try {
            var c = document.createElement('canvas');
            var gl = c.getContext('webgl2') || c.getContext('webgl');
            if (!gl) return 0;
            var dims = gl.getParameter(gl.MAX_VIEWPORT_DIMS);
            var side = Math.min(gl.getParameter(gl.MAX_RENDERBUFFER_SIZE), dims[0], dims[1], MAX_3D_SIDE);
            var lose = gl.getExtension('WEBGL_lose_context');
            if (lose) lose.loseContext();
            return side;
        } catch (e) {
            return 0;
        }
    }

    function tileList(url) {
        url = url.replace('{r}', '');
        return url.indexOf('{s}') < 0 ? [url] : ['a', 'b', 'c'].map(function (s) { return url.replace('{s}', s); });
    }

    function style3d(bm, exaggeration) {
        var dem = { type: 'raster-dem', tiles: [TERRAIN_URL], tileSize: 256, maxzoom: TERRAIN_MAX_ZOOM, encoding: 'terrarium' };
        var sources = { terrain: dem };
        var layers = [{ id: 'bg', type: 'background', paint: { 'background-color': bm.url ? '#dcdcd6' : '#f7f5ef' } }];
        if (bm.url) {
            sources.base = { type: 'raster', tiles: tileList(bm.url), tileSize: 256, maxzoom: bm.maxNative || 19 };
            layers.push({ id: 'base', type: 'raster', source: 'base', paint: { 'raster-fade-duration': 0 } });
        } else {
            // Sem fundo: o relevo sombreado mostra os morros.
            sources.shade = Object.assign({}, dem);
            layers.push({
                id: 'shade', type: 'hillshade', source: 'shade',
                paint: { 'hillshade-exaggeration': 0.4, 'hillshade-shadow-color': '#6f6858', 'hillshade-highlight-color': '#ffffff' }
            });
        }
        return {
            version: 8,
            sources: sources,
            layers: layers,
            terrain: { source: 'terrain', exaggeration: exaggeration },
            sky: {
                'sky-color': '#9cc3d5',
                'horizon-color': '#f3e3bc',
                'fog-color': '#dcead8',
                'sky-horizon-blend': 0.5,
                'horizon-fog-blend': 0.6,
                'fog-ground-blend': 0.35
            }
        };
    }

    function toFeatures(gj) {
        if (!gj) return [];
        if (gj.type === 'FeatureCollection') return gj.features || [];
        if (gj.type === 'Feature') return [gj];
        return [{ type: 'Feature', properties: {}, geometry: gj }];
    }

    function layerGeojson(layer) {
        if (!layer.geojson) {
            var feats = [];
            layer.features.forEach(function (f) { feats = feats.concat(toFeatures(f.geo)); });
            layer.geojson = { type: 'FeatureCollection', features: feats };
        }
        return layer.geojson;
    }

    var GEOM_POLY = ['match', ['geometry-type'], ['Polygon', 'MultiPolygon'], true, false];
    var GEOM_POINT = ['match', ['geometry-type'], ['Point', 'MultiPoint'], true, false];
    var GEOM_NOT_POINT = ['match', ['geometry-type'], ['Point', 'MultiPoint'], false, true];

    /**
     * Põe as camadas da folha no mapa 3D com os mesmos estilos do 2D:
     * `ppm` = px CSS por mm da folha (espessuras e tamanhos em mm).
     * Apaga as que já estavam, para refazer depois de qualquer mudança.
     */
    function setOverlays3d(map, layers, ppm) {
        var old = map.__mc || { layers: [], sources: [], images: [] };
        old.layers.forEach(function (id) { if (map.getLayer(id)) map.removeLayer(id); });
        old.sources.forEach(function (id) { if (map.getSource(id)) map.removeSource(id); });
        old.images.forEach(function (id) { if (map.hasImage(id)) map.removeImage(id); });
        var now = { layers: [], sources: [], images: [] };
        map.__mc = now;
        var pr = map.getPixelRatio ? map.getPixelRatio() : (global.devicePixelRatio || 1);
        // A primeira da lista fica por cima: adiciona de baixo para cima.
        for (var i = layers.length - 1; i >= 0; i--) {
            var layer = layers[i], stl = layer.style, src = 'mc-' + i;
            if (!stl.visible) continue;
            map.addSource(src, { type: 'geojson', data: layerGeojson(layer) });
            now.sources.push(src);
            var opacity = Math.max(0, Math.min(1, stl.opacity / 100));
            if (layer.kind === 'poly' && stl.fill !== 'none') {
                var fillPaint = { 'fill-opacity': opacity };
                if (stl.fill === 'solid') {
                    fillPaint['fill-color'] = stl.fillColor;
                } else {
                    var tile = hatchTile(stl.fill, stl.fillColor, ppm * pr);
                    var img = src + '-pat';
                    map.addImage(img, tile.getContext('2d').getImageData(0, 0, tile.width, tile.height), { pixelRatio: pr });
                    now.images.push(img);
                    fillPaint['fill-pattern'] = img;
                }
                map.addLayer({ id: src + '-fill', type: 'fill', source: src, filter: GEOM_POLY, paint: fillPaint });
                now.layers.push(src + '-fill');
            }
            if (layer.kind !== 'point' && stl.width > 0) {
                var linePaint = { 'line-color': stl.stroke, 'line-width': stl.width * ppm };
                var dash = dashFor(stl);
                if (dash.length) linePaint['line-dasharray'] = dash.map(function (d) { return d / stl.width; });
                var round = stl.dash === 'dotted' || stl.dash === 'dashdot';
                map.addLayer({
                    id: src + '-line', type: 'line', source: src, filter: GEOM_NOT_POINT,
                    layout: { 'line-join': 'round', 'line-cap': round ? 'round' : 'butt' },
                    paint: linePaint
                });
                now.layers.push(src + '-line');
            }
            if (layer.features.some(function (f) { return f.points.length; })) {
                map.addLayer({
                    id: src + '-pt', type: 'circle', source: src, filter: GEOM_POINT,
                    paint: {
                        'circle-radius': stl.size * ppm,
                        'circle-color': stl.fillColor,
                        'circle-opacity': Math.max(0.05, opacity),
                        'circle-stroke-color': stl.fill === 'none' ? stl.stroke : '#ffffff',
                        'circle-stroke-width': Math.max(0.15, stl.width) * ppm
                    }
                });
                now.layers.push(src + '-pt');
            }
        }
    }

    /**
     * Enquadra os pontos (lon/lat) na câmera inclinada: o `fitBounds` olha de
     * cima, e na perspectiva o fundo encolhe e a frente cresce. Projeta,
     * mede o que sobra e corrige zoom e centro algumas vezes.
     */
    function frame3d(map, pts, padFrac) {
        if (!pts.length) return;
        var c = map.getContainer(), W = c.clientWidth, H = c.clientHeight;
        if (!W || !H) return;
        var pad = Math.max(10, Math.min(W, H) * (padFrac == null ? 0.08 : padFrac));
        var b = emptyBbox();
        pts.forEach(function (p) { grow(b, merc(p[0], p[1])); });
        var span = Math.max((b[2] - b[0]) / W, (b[3] - b[1]) / H, 1e-3);
        var mid = unmerc((b[0] + b[2]) / 2, (b[1] + b[3]) / 2);
        map.jumpTo({ center: mid, zoom: Math.max(1, Math.min(19, Math.log2(2 * HALF / (512 * span)))) });
        for (var i = 0; i < 8; i++) {
            var x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
            pts.forEach(function (p) {
                var s = map.project(p);
                if (!isFinite(s.x) || !isFinite(s.y)) return;
                x0 = Math.min(x0, s.x); x1 = Math.max(x1, s.x);
                y0 = Math.min(y0, s.y); y1 = Math.max(y1, s.y);
            });
            if (!isFinite(x0)) return;
            var scale = Math.min((W - 2 * pad) / Math.max(x1 - x0, 1), (H - 2 * pad) / Math.max(y1 - y0, 1));
            var zoom = Math.max(1, Math.min(map.getZoom() + Math.log2(scale), 19));
            map.jumpTo({ center: map.unproject([(x0 + x1) / 2, (y0 + y1) / 2]), zoom: zoom });
            if (Math.abs(scale - 1) < 0.02) break;
        }
    }

    // Retângulo (Mercator) → cantos e meios dos lados em lon/lat.
    function bboxOutline(b) {
        var out = [];
        [0, 0.5, 1].forEach(function (fx) {
            [0, 0.5, 1].forEach(function (fy) {
                if (fx === 0.5 && fy === 0.5) return;
                out.push(unmerc(b[0] + (b[2] - b[0]) * fx, b[1] + (b[3] - b[1]) * fy));
            });
        });
        return out;
    }

    /** Projeção da câmera 3D para a folha: px CSS do mapa → mm. */
    function projector3d(map, cssW, cssH, lay) {
        var c = map.getCenter(), m = merc(c.lng, c.lat);
        var kx = lay.map.w / cssW, ky = lay.map.h / cssH;
        return {
            cx: m[0], cy: m[1], fx: lay.map.x + lay.map.w / 2, fy: lay.map.y + lay.map.h / 2,
            bounds: [-Infinity, -Infinity, Infinity, Infinity],
            toMm: function (mx, my) {
                var p = map.project(unmerc(mx, my));
                return [lay.map.x + p.x * kx, lay.map.y + p.y * ky];
            },
            toLonLat: function () { return [c.lng, c.lat]; }
        };
    }

    // Espera um mapa recém-criado carregar tudo (e um quadro a mais: o
    // relevo assenta no último tile); `onLoad` roda no `load`, antes disso.
    // No fim do prazo sai como estiver, se ao menos o estilo carregou.
    function waitMapIdle(map, timeout, onLoad) {
        return new Promise(function (resolve, reject) {
            var done = false, loaded = false;
            function finish(ok, err) {
                if (done) return;
                done = true;
                clearTimeout(timer);
                if (ok) resolve();
                else reject(err || new Error('O mapa 3D demorou demais para carregar. Tente de novo.'));
            }
            var timer = setTimeout(function () { finish(loaded); }, timeout);
            map.once('load', function () {
                loaded = true;
                try {
                    if (onLoad) onLoad();
                } catch (e) {
                    finish(false, e);
                    return;
                }
                map.once('idle', function () {
                    map.once('render', function () { finish(true); });
                    map.triggerRepaint();
                });
                map.triggerRepaint();  // o `idle` vem no fim do próximo quadro
            });
        });
    }

    // ------------------------------------------------------------------
    // Página
    // ------------------------------------------------------------------

    function readJson(key) {
        try { return JSON.parse(localStorage.getItem(key) || 'null'); } catch (e) { return null; }
    }

    function writeJson(key, value) {
        try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* modo privado */ }
    }

    function getPath(obj, path) {
        return path.split('.').reduce(function (o, k) { return o == null ? undefined : o[k]; }, obj);
    }

    function setPath(obj, path, value) {
        var keys = path.split('.'), last = keys.pop();
        keys.reduce(function (o, k) { return o[k]; }, obj)[last] = value;
    }

    var GRID_INTERVALS = {
        utm: [[0, 'Automático'], [50, '50 m'], [100, '100 m'], [200, '200 m'], [250, '250 m'], [500, '500 m'],
            [1000, '1 km'], [2000, '2 km'], [2500, '2,5 km'], [5000, '5 km'], [10000, '10 km'], [20000, '20 km'], [50000, '50 km']],
        geo: [[0, 'Automático'], [5, '5"'], [10, '10"'], [15, '15"'], [30, '30"'], [60, '1\''], [120, '2\''],
            [300, '5\''], [600, '10\''], [900, '15\''], [1800, '30\''], [3600, '1°']]
    };

    function init(cfg) {
        var meta = cfg.meta || {};
        var savedStyles = readJson(STYLES_KEY) || {};
        var layers = buildLayers(cfg.items, savedStyles);
        var basemaps = basemapList(meta.imagery);
        var prefs = readJson(PREFS_KEY) || {};
        var today = new Date();

        var st = {
            paper: 'A4', orientation: 'landscape', dpi: 300, format: 'pdf', basemap: 'esri',
            title: meta.titulo || 'Mapa', subtitle: meta.subtitulo || '',
            scale: 10000,
            view: '2d',
            d3: { pitch: 55, bearing: 0, exaggeration: 2 },
            grid: { type: 'utm', interval: 0, style: 'lines', color: '#ffffff', labels: true },
            show: { legend: true, north: true, scalebar: true, inset: 'brasil', info: true },
            info: {
                imovel: meta.imovel || '', municipio: meta.municipio || '', area: meta.area || '',
                responsavel: '', registro: '', obs: '',
                data: pad2(today.getDate()) + '/' + pad2(today.getMonth() + 1) + '/' + today.getFullYear()
            }
        };
        // Preferências da última vez (folha, grade, elementos, responsável técnico).
        ['paper', 'orientation', 'dpi', 'format', 'basemap', 'view'].forEach(function (k) { if (prefs[k] != null) st[k] = prefs[k]; });
        if (prefs.d3) Object.assign(st.d3, prefs.d3);
        if (prefs.grid) Object.assign(st.grid, prefs.grid);
        if (prefs.show) Object.assign(st.show, prefs.show);
        if (prefs.info) {
            st.info.responsavel = prefs.info.responsavel || '';
            st.info.registro = prefs.info.registro || '';
        }
        if (!basemaps.some(function (b) { return b.key === st.basemap; })) st.basemap = 'esri';
        // Cor da grade: segue o fundo (branca no satélite, cinza no mapa claro)
        // até a pessoa escolher uma.
        var gridColorTouched = !!prefs.gridColorChosen;
        if (!gridColorTouched) st.grid.color = basemapList(meta.imagery).some(function (b) { return b.key === st.basemap && b.dark; }) ? '#ffffff' : '#4a4a4a';

        function savePrefs() {
            writeJson(PREFS_KEY, {
                paper: st.paper, orientation: st.orientation, dpi: st.dpi, format: st.format, basemap: st.basemap,
                view: st.view, d3: st.d3,
                grid: st.grid, gridColorChosen: gridColorTouched, show: st.show,
                info: { responsavel: st.info.responsavel, registro: st.info.registro }
            });
        }

        function saveStyles() {
            var all = readJson(STYLES_KEY) || {};
            layers.forEach(function (l) { all[l.fonte] = l.style; });
            writeJson(STYLES_KEY, all);
        }

        var stage = document.getElementById('mc_stage');
        var paperEl = document.getElementById('mc_paper');
        var mapEl = document.getElementById('mc_map');
        var map3dEl = document.getElementById('mc_map3d');
        var overlay = document.getElementById('mc_overlay');
        var statusEl = document.getElementById('mc_status');
        var exportBtn = document.getElementById('mc_export');
        var scaleInput = document.getElementById('mc_scale');

        var lay = computeLayout(st);
        var s = 1;                      // px de tela por mm da folha
        var view = { cx: 0, cy: 0, live: null };
        var syncing = false;
        var ufs = null;
        var busy = false;
        var can3d = webglMaxSide() > 0;
        var m3 = null;                  // { map, ready, ppm } da vista 3D
        if (!can3d) st.view = '2d';

        var property = layers.find(function (l) { return l.fonte === PROPERTY_FONTE || l.fonte === POINT_FONTE; });
        var focus = property ? unmerc(property.features[0].anchor[0], property.features[0].anchor[1]) : null;

        var map = L.map(mapEl, {
            zoomControl: false, attributionControl: false, zoomSnap: 0, zoomDelta: 0.25,
            scrollWheelZoom: false, doubleClickZoom: false, boxZoom: false, keyboard: false,
            touchZoom: false, inertia: false, fadeAnimation: false, zoomAnimation: false,
            minZoom: 1, maxZoom: 24
        });
        var tileLayer = null;

        function basemap() {
            return basemaps.find(function (b) { return b.key === st.basemap; }) || basemaps[0];
        }

        function applyBasemap() {
            if (tileLayer) map.removeLayer(tileLayer);
            tileLayer = null;
            var bm = basemap();
            if (bm.url) {
                tileLayer = L.tileLayer(bm.url, { maxNativeZoom: bm.maxNative, maxZoom: 24, subdomains: 'abc' }).addTo(map);
            }
        }

        function mpm() {
            if (view.live) return view.live;
            var lat = unmerc(view.cx, view.cy)[1];
            return st.scale / (1000 * Math.cos(lat * DEG));
        }

        function projector() { return makeProjector(lay, view, mpm()); }

        // O Leaflet mostra a moldura com o mesmo centro e a mesma escala.
        function pushView() {
            if (!s) return;
            var z = Math.log2(2 * HALF * s / (TILE * mpm()));
            var ll = unmerc(view.cx, view.cy);
            syncing = true;
            map.setView([ll[1], ll[0]], z, { animate: false });
            syncing = false;
        }

        map.on('move', function () {
            if (syncing) return;
            var c = map.getCenter(), m = merc(c.lng, c.lat);
            view.cx = m[0];
            view.cy = m[1];
            // Durante o arrasto, a escala do Leaflet (zoom fixo) manda, para
            // os desenhos não escorregarem sobre a imagem.
            view.live = 2 * HALF / (TILE * Math.pow(2, map.getZoom())) * s;
            scheduleDraw();
        });
        map.on('moveend', function () {
            if (syncing) return;
            view.live = null;
            pushView();
            scheduleDraw();
        });

        var drawPending = false;
        function scheduleDraw() {
            if (drawPending) return;
            drawPending = true;
            requestAnimationFrame(function () {
                drawPending = false;
                draw();
            });
        }

        function draw() {
            var dpr = window.devicePixelRatio || 1, k = s * dpr;
            var ctx = overlay.getContext('2d');
            ctx.setTransform(1, 0, 0, 1, 0, 0);
            ctx.clearRect(0, 0, overlay.width, overlay.height);
            ctx.setTransform(k, 0, 0, k, 0, 0);
            var three = is3d(), P = projector(), d3 = null;
            if (three) {
                d3 = { pitch: st.d3.pitch, bearing: st.d3.bearing, exaggeration: st.d3.exaggeration };
                if (m3 && m3.map && map3dEl.clientWidth) {
                    P = projector3d(m3.map, map3dEl.clientWidth, map3dEl.clientHeight, lay);
                } else {
                    P.toMm = function () { return [-1e9, -1e9]; };  // rótulos só com a câmera 3D pronta
                }
            }
            var g = renderPage(ctx, st, layers, lay, P, {
                preview: true, pxPerMm: k, ufs: ufs, focus: focus, basemap: basemap(), d3: d3
            });
            var warn = document.getElementById('mc_grid_warning');
            if (warn) warn.hidden = !(g && g.tooDense);
            updateScaleUi();
        }

        function relayout() {
            lay = computeLayout(st);
            var availW = stage.clientWidth - 48, availH = stage.clientHeight - 96;
            s = Math.max(0.5, Math.min(availW / lay.W, availH / lay.H));
            paperEl.style.width = (lay.W * s) + 'px';
            paperEl.style.height = (lay.H * s) + 'px';
            mapEl.style.left = (lay.map.x * s) + 'px';
            mapEl.style.top = (lay.map.y * s) + 'px';
            mapEl.style.width = (lay.map.w * s) + 'px';
            mapEl.style.height = (lay.map.h * s) + 'px';
            mapEl.style.background = basemap().url ? '#dcdcd6' : '#ffffff';
            ['left', 'top', 'width', 'height'].forEach(function (k) { map3dEl.style[k] = mapEl.style[k]; });
            var dpr = window.devicePixelRatio || 1;
            overlay.width = Math.round(lay.W * s * dpr);
            overlay.height = Math.round(lay.H * s * dpr);
            overlay.style.width = (lay.W * s) + 'px';
            overlay.style.height = (lay.H * s) + 'px';
            // O Leaflet avisa "move" ao mudar de tamanho (o canto fica parado
            // e o centro anda): não é arrasto, o centro continua o nosso.
            syncing = true;
            map.invalidateSize({ animate: false, pan: false });
            syncing = false;
            pushView();
            if (is3d() && m3 && m3.map) {
                m3.map.resize();
                refreshOverlays3d();
            }
            draw();
        }

        var relayoutPending = false;
        function scheduleRelayout() {
            if (relayoutPending) return;
            relayoutPending = true;
            requestAnimationFrame(function () {
                relayoutPending = false;
                relayout();
            });
        }

        function setScale(n) {
            n = Math.round(Math.max(MIN_SCALE, Math.min(MAX_SCALE, n)));
            if (!isFinite(n)) return;
            st.scale = n;
            pushView();
            draw();
        }

        // Muda a escala mantendo parado o ponto (mm da folha) sob o cursor.
        function zoomAt(n, mmX, mmY) {
            var P = projector();
            var here = P.toMerc(mmX, mmY);
            st.scale = Math.round(Math.max(MIN_SCALE, Math.min(MAX_SCALE, n)));
            var m2 = mpm();
            view.cx = here[0] - (mmX - P.fx) * m2;
            view.cy = here[1] + (mmY - P.fy) * m2;
            pushView();
            draw();
        }

        // `only2d`: mexe só na área do 2D, mesmo com a vista 3D aberta.
        function fitTo(bbox, only2d) {
            if (!bbox || !isFinite(bbox[0])) return;
            if (is3d() && !only2d) {
                if (m3 && m3.map) frame3d(m3.map, bboxOutline(bbox));
                return;
            }
            view.cx = (bbox[0] + bbox[2]) / 2;
            view.cy = (bbox[1] + bbox[3]) / 2;
            view.live = null;
            var need = Math.max((bbox[2] - bbox[0]) / (lay.map.w * 0.84), (bbox[3] - bbox[1]) / (lay.map.h * 0.84));
            var lat = unmerc(view.cx, view.cy)[1];
            var n = need > 0 ? need * 1000 * Math.cos(lat * DEG) : 5000;
            st.scale = niceScaleUp(Math.max(n, MIN_SCALE));
            pushView();
            draw();
        }

        function layersBbox(onlyVisible) {
            var b = emptyBbox();
            layers.forEach(function (l) {
                if (onlyVisible && !l.style.visible) return;
                grow(b, [l.bbox[0], l.bbox[1]]);
                grow(b, [l.bbox[2], l.bbox[3]]);
            });
            return b;
        }

        function updateScaleUi() {
            if (document.activeElement !== scaleInput) scaleInput.value = fmt(st.scale);
        }

        // --- Controles simples (data-bind="caminho.no.estado") -------------

        function fillIntervals() {
            var sel = document.getElementById('mc_grid_interval');
            var list = GRID_INTERVALS[st.grid.type] || GRID_INTERVALS.utm;
            sel.innerHTML = '';
            list.forEach(function (o) {
                var opt = document.createElement('option');
                opt.value = o[0];
                opt.textContent = o[1];
                sel.appendChild(opt);
            });
            if (!list.some(function (o) { return o[0] === st.grid.interval; })) st.grid.interval = 0;
            sel.value = String(st.grid.interval);
            document.querySelectorAll('[data-grid-only]').forEach(function (el) { el.hidden = st.grid.type === 'none'; });
        }

        var basemapSel = document.getElementById('mc_basemap');
        basemaps.forEach(function (b) {
            var opt = document.createElement('option');
            opt.value = b.key;
            opt.textContent = b.name;
            basemapSel.appendChild(opt);
        });

        document.querySelectorAll('[data-bind]').forEach(function (el) {
            var path = el.getAttribute('data-bind');
            var kind = el.getAttribute('data-kind') || '';
            var value = getPath(st, path);
            if (el.type === 'checkbox') el.checked = !!value;
            else if (el.type === 'radio') el.checked = String(value) === el.value;
            else el.value = value == null ? '' : value;
            el.addEventListener(el.tagName === 'SELECT' || el.type === 'checkbox' || el.type === 'radio' || el.type === 'color' ? 'change' : 'input', function () {
                if (el.type === 'radio' && !el.checked) return;
                var v = el.type === 'checkbox' ? el.checked : el.value;
                if (kind === 'number') v = Number(v) || 0;
                var before = path === 'grid.type' ? st.grid.type : null;
                setPath(st, path, v);
                if (path === 'grid.type' && before !== v) {
                    st.grid.interval = 0;
                    fillIntervals();
                }
                if (path === 'basemap') {
                    applyBasemap();
                    // A cor da grade acompanha o fundo enquanto a pessoa não escolher outra.
                    if (!gridColorTouched) {
                        st.grid.color = basemap().dark ? '#ffffff' : '#4a4a4a';
                        document.getElementById('mc_grid_color').value = st.grid.color;
                    }
                }
                if (path === 'grid.color') gridColorTouched = true;
                if (path === 'view') applyView();
                if (path === 'basemap' && m3 && m3.map) restyle3d();
                if (path.indexOf('d3.') === 0) apply3dControls(path);
                savePrefs();
                scheduleRelayout();
            });
        });
        fillIntervals();

        // --- Escala ----------------------------------------------------------

        scaleInput.addEventListener('change', function () {
            var n = parseInt(String(scaleInput.value).replace(/\D/g, ''), 10);
            if (n) setScale(n);
            scaleInput.value = fmt(st.scale);
        });
        scaleInput.addEventListener('keydown', function (e) {
            if (e.key === 'Enter') { e.preventDefault(); scaleInput.blur(); }
        });
        document.querySelectorAll('[data-scale-step]').forEach(function (b) {
            b.addEventListener('click', function () {
                var dir = Number(b.getAttribute('data-scale-step'));
                if (is3d()) {
                    if (m3 && m3.map) m3.map.easeTo({ zoom: m3.map.getZoom() - dir * 0.5, duration: 250 });
                    return;
                }
                zoomAt(stepScale(st.scale, dir), lay.map.x + lay.map.w / 2, lay.map.y + lay.map.h / 2);
            });
        });
        var presets = document.getElementById('mc_scale_presets');
        presets.addEventListener('change', function () {
            if (presets.value) setScale(Number(presets.value));
            presets.value = '';
        });
        document.getElementById('mc_fit_property').addEventListener('click', function () {
            fitTo(property ? property.bbox : layersBbox(false));
        });
        document.getElementById('mc_fit_all').addEventListener('click', function () { fitTo(layersBbox(true)); });

        var lastWheel = 0;
        mapEl.addEventListener('wheel', function (e) {
            e.preventDefault();
            var now = Date.now();
            if (now - lastWheel < 110 || !e.deltaY) return;
            lastWheel = now;
            var r = mapEl.getBoundingClientRect();
            zoomAt(stepScale(st.scale, e.deltaY > 0 ? 1 : -1),
                lay.map.x + (e.clientX - r.left) / s, lay.map.y + (e.clientY - r.top) / s);
        }, { passive: false });

        // --- Camadas ---------------------------------------------------------

        var layerList = document.getElementById('mc_layers');
        var FILLS = [['none', 'Sem preenchimento'], ['solid', 'Sólido'], ['hatch', 'Hachura ////'], ['backhatch', 'Hachura \\\\\\\\'],
            ['cross', 'Hachura cruzada'], ['horizontal', 'Linhas horizontais'], ['vertical', 'Linhas verticais'], ['dots', 'Pontilhado']];
        var DASHES = [['solid', 'Contínua'], ['dashed', 'Tracejada'], ['dotted', 'Pontilhada'], ['dashdot', 'Traço e ponto']];
        var LABELS = [['none', 'Sem rótulo'], ['label', 'Nome'], ['area', 'Área'], ['both', 'Nome e área']];

        function options(list, value) {
            return list.map(function (o) {
                return '<option value="' + o[0] + '"' + (o[0] === value ? ' selected' : '') + '>' + o[1] + '</option>';
            }).join('');
        }

        function escapeAttr(t) {
            return String(t).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');
        }

        function drawListSwatch(canvas, layer) {
            var dpr = window.devicePixelRatio || 1, k = 3.2 * dpr;
            canvas.width = Math.round(9 * k);
            canvas.height = Math.round(6 * k);
            var ctx = canvas.getContext('2d');
            ctx.setTransform(k, 0, 0, k, 0, 0);
            ctx.clearRect(0, 0, 9, 6);
            drawSwatch(ctx, layer, 0.6, 0.6, 7.8, 4.8, k);
        }

        function renderLayerList() {
            layerList.innerHTML = '';
            layers.forEach(function (layer, idx) {
                var stl = layer.style;
                var li = document.createElement('li');
                li.className = 'mc-layer' + (stl.visible ? '' : ' is-off');
                li.innerHTML =
                    '<div class="mc-layer__row">' +
                    '<input type="checkbox" class="mc-layer__vis" title="Mostrar no mapa"' + (stl.visible ? ' checked' : '') + '>' +
                    '<canvas class="mc-layer__swatch" aria-hidden="true"></canvas>' +
                    '<input type="text" class="mc-layer__name" value="' + escapeAttr(stl.name) + '" title="Nome na legenda (' + escapeAttr(layer.fonte) + ')">' +
                    '<button type="button" class="mc-icon-btn" data-act="up" title="Subir (desenhar por cima)"' + (idx ? '' : ' disabled') + '>↑</button>' +
                    '<button type="button" class="mc-icon-btn" data-act="down" title="Descer (desenhar por baixo)"' + (idx < layers.length - 1 ? '' : ' disabled') + '>↓</button>' +
                    '<button type="button" class="mc-icon-btn mc-layer__toggle" data-act="style" aria-expanded="false" title="Estilo">Estilo</button>' +
                    '</div>' +
                    '<div class="mc-layer__style" hidden>' +
                    (layer.kind === 'point'
                        ? '<label>Tamanho <input type="number" data-k="size" min="0.4" max="8" step="0.2" value="' + stl.size + '"> mm</label>'
                        : '') +
                    '<div class="mc-grid2">' +
                    '<label>Cor da linha <input type="color" data-k="stroke" value="' + stl.stroke + '"></label>' +
                    '<label>Espessura <span class="mc-unit"><input type="number" data-k="width" min="0" max="3" step="0.05" value="' + stl.width + '"> mm</span></label>' +
                    '</div>' +
                    '<label>Tipo de linha <select data-k="dash">' + options(DASHES, stl.dash) + '</select></label>' +
                    (layer.kind === 'line' ? '' :
                        '<label>Preenchimento <select data-k="fill">' + options(layer.kind === 'point' ? FILLS.slice(0, 2) : FILLS, stl.fill) + '</select></label>' +
                        '<div class="mc-grid2">' +
                        '<label>Cor do preenchimento <input type="color" data-k="fillColor" value="' + stl.fillColor + '"></label>' +
                        '<label>Opacidade <span class="mc-unit"><input type="range" data-k="opacity" min="0" max="100" step="5" value="' + stl.opacity + '"><output>' + stl.opacity + '%</output></span></label>' +
                        '</div>') +
                    '<label>Rótulos <select data-k="labels">' + options(LABELS, stl.labels) + '</select></label>' +
                    '<button type="button" class="mc-link" data-act="reset">Voltar ao estilo padrão</button>' +
                    '</div>';
                var swatch = li.querySelector('canvas');
                drawListSwatch(swatch, layer);
                li.querySelector('.mc-layer__vis').addEventListener('change', function (e) {
                    stl.visible = e.target.checked;
                    li.classList.toggle('is-off', !stl.visible);
                    changed();
                });
                li.querySelector('.mc-layer__name').addEventListener('input', function (e) {
                    stl.name = e.target.value;
                    changed();
                });
                li.querySelectorAll('[data-k]').forEach(function (input) {
                    input.addEventListener(input.type === 'range' || input.type === 'number' || input.type === 'color' ? 'input' : 'change', function () {
                        var k = input.getAttribute('data-k');
                        var v = input.type === 'number' || input.type === 'range' ? Number(input.value) : input.value;
                        if (input.type === 'number' && !isFinite(v)) return;
                        stl[k] = v;
                        if (input.type === 'range') input.nextElementSibling.textContent = v + '%';
                        // Hachura costuma ser opaca: ao trocar de sólido para hachura, sobe a opacidade.
                        if (k === 'fill' && v !== 'none' && v !== 'solid' && stl.opacity < 60) {
                            stl.opacity = 100;
                            var range = li.querySelector('[data-k="opacity"]');
                            if (range) { range.value = 100; range.nextElementSibling.textContent = '100%'; }
                        }
                        drawListSwatch(swatch, layer);
                        changed();
                    });
                });
                li.querySelector('[data-act="style"]').addEventListener('click', function (e) {
                    var panel = li.querySelector('.mc-layer__style');
                    panel.hidden = !panel.hidden;
                    e.currentTarget.setAttribute('aria-expanded', String(!panel.hidden));
                    li.classList.toggle('is-open', !panel.hidden);
                });
                li.querySelector('[data-act="up"]').addEventListener('click', function () { move(idx, -1); });
                li.querySelector('[data-act="down"]').addEventListener('click', function () { move(idx, 1); });
                li.querySelector('[data-act="reset"]').addEventListener('click', function () {
                    layer.style = Object.assign({}, layer.defaults);
                    renderLayerList();
                    var again = layerList.children[idx];
                    if (again) again.querySelector('[data-act="style"]').click();
                    changed();
                });
                layerList.appendChild(li);
            });
        }

        function move(idx, dir) {
            var j = idx + dir;
            if (j < 0 || j >= layers.length) return;
            var tmp = layers[idx];
            layers[idx] = layers[j];
            layers[j] = tmp;
            renderLayerList();
            changed();
        }

        function changed() {
            saveStyles();
            if (m3 && m3.map && is3d()) refreshOverlays3d(true);
            scheduleDraw();
        }

        document.getElementById('mc_layers_all').addEventListener('click', function () {
            var anyOff = layers.some(function (l) { return !l.style.visible; });
            layers.forEach(function (l) { l.style.visible = anyOff; });
            renderLayerList();
            changed();
        });

        renderLayerList();

        // --- Vista 3D ---------------------------------------------------------

        var hintEl = document.getElementById('mc_toolbar_hint');
        var HINT_2D = hintEl ? hintEl.textContent : '';
        var HINT_3D = 'Arraste para mover · botão direito ou Ctrl para girar e inclinar · roda do mouse aproxima';

        function is3d() { return can3d && st.view === '3d'; }

        function syncD3Inputs() {
            document.querySelectorAll('[data-bind^="d3."]').forEach(function (el) {
                el.value = String(getPath(st, el.getAttribute('data-bind')));
            });
            var po = document.getElementById('mc_pitch_out'), bo = document.getElementById('mc_bearing_out');
            if (po) po.textContent = Math.round(st.d3.pitch) + '°';
            if (bo) bo.textContent = Math.round(st.d3.bearing) + '°';
        }

        // Camadas no mapa 3D; refaz se o tamanho na tela mudou (ou `force`).
        function refreshOverlays3d(force) {
            if (!m3 || !m3.map || !m3.styleReady || !map3dEl.clientWidth) return;
            var ppm = map3dEl.clientWidth / lay.map.w;
            if (!force && Math.abs(ppm - m3.ppm) < 1e-6) return;
            m3.ppm = ppm;
            setOverlays3d(m3.map, layers, ppm);
        }

        // Chave da área do 2D: mudou, a vista 3D volta a enquadrá-la.
        function area2dKey() {
            return [Math.round(view.cx), Math.round(view.cy), st.scale, st.paper, st.orientation].join('|');
        }

        function frameFrom2d() {
            frame3d(m3.map, bboxOutline(projector().bounds), 0.02);
            m3.area = area2dKey();
        }

        function ensure3d() {
            if (m3) return m3.ready;
            var state = m3 = { map: null, ppm: 0, styleReady: false, area: null };
            state.ready = loadMaplibre().then(function (maplibregl) {
                var mp = new maplibregl.Map({
                    container: map3dEl,
                    style: style3d(basemap(), st.d3.exaggeration),
                    center: unmerc(view.cx, view.cy), zoom: 12,
                    pitch: st.d3.pitch, bearing: st.d3.bearing, maxPitch: 80,
                    attributionControl: false, keyboard: false, doubleClickZoom: false, fadeDuration: 0
                });
                state.map = mp;
                mp.on('error', function (e) {
                    if (global.console) console.warn('[compor mapa 3D]', (e && e.sourceId) || '', e && e.error);
                });
                frameFrom2d();
                mp.on('style.load', function () {
                    state.styleReady = true;
                    refreshOverlays3d(true);
                    scheduleDraw();
                });
                mp.on('move', function () {
                    st.d3.pitch = Math.round(mp.getPitch());
                    st.d3.bearing = Math.round(mp.getBearing());
                    syncD3Inputs();
                    scheduleDraw();
                });
                mp.on('moveend', savePrefs);
                mp.on('idle', scheduleDraw);
                return new Promise(function (resolve) { mp.once('load', resolve); });
            }).catch(function (err) {
                if (state.map) state.map.remove();
                if (m3 === state) m3 = null;
                throw err;
            });
            return state.ready;
        }

        function applyView() {
            var three = is3d();
            mapEl.style.visibility = three ? 'hidden' : '';
            map3dEl.hidden = !three;
            document.querySelectorAll('[data-2d-only]').forEach(function (el) { el.hidden = three; });
            document.querySelectorAll('[data-3d-only]').forEach(function (el) { el.hidden = !three; });
            if (hintEl) hintEl.textContent = three ? HINT_3D : HINT_2D;
            syncD3Inputs();
            if (three) {
                setStatus(m3 ? '' : 'Abrindo a vista 3D…');
                ensure3d().then(function () {
                    setStatus('');
                    if (!is3d()) return;
                    m3.map.resize();
                    if (m3.area !== area2dKey()) frameFrom2d();
                    refreshOverlays3d(true);
                    scheduleDraw();
                }, function (err) {
                    st.view = '2d';
                    document.querySelectorAll('[data-bind="view"]').forEach(function (r) { r.checked = r.value === '2d'; });
                    savePrefs();
                    applyView();
                    setStatus((err && err.message) || 'Não foi possível abrir a vista 3D.', 'error');
                });
            }
            scheduleDraw();
        }

        // Novo fundo: o MapLibre troca o estilo inteiro e as camadas voltam no `style.load`.
        function restyle3d() {
            m3.styleReady = false;
            m3.map.setStyle(style3d(basemap(), st.d3.exaggeration), { diff: false });
        }

        function apply3dControls(path) {
            syncD3Inputs();
            if (!m3 || !m3.map) return;
            if (path === 'd3.exaggeration') {
                if (m3.styleReady) m3.map.setTerrain({ source: 'terrain', exaggeration: st.d3.exaggeration });
            } else {
                m3.map.jumpTo({ pitch: st.d3.pitch, bearing: st.d3.bearing });
            }
        }

        document.getElementById('mc_3d_north').addEventListener('click', function () {
            if (m3 && m3.map) m3.map.easeTo({ bearing: 0, duration: 400 });
        });

        /**
         * Foto da vista 3D para a folha exportada. Um segundo mapa, fora da
         * tela, com a mesma câmera: o mapa e o mundo crescem na mesma
         * proporção (zoom + log2 do aumento), então o enquadramento é o mesmo
         * da tela, com mais detalhe. O lado da foto respeita o limite da
         * placa de vídeo; acima dele a foto sai menor e é ampliada na folha.
         */
        function render3dShot(pxPerMm) {
            var src = m3.map, cssW = map3dEl.clientWidth, cssH = map3dEl.clientHeight;
            var tw = lay.map.w * pxPerMm, th = lay.map.h * pxPerMm;
            var side = webglMaxSide() || 4096;
            var k = Math.min(1, side / Math.max(tw, th), Math.sqrt(MAX_3D_PIXELS / (tw * th)));
            var outW = Math.max(1, Math.round(tw * k));
            var f = Math.min(outW / cssW, EXPORT_3D_CSS / Math.max(cssW, cssH));
            var boxW = Math.max(1, Math.round(cssW * f)), boxH = Math.max(1, Math.round(cssH * f));
            var box = document.createElement('div');
            box.setAttribute('aria-hidden', 'true');
            box.style.cssText = 'position:fixed;left:-30000px;top:0;pointer-events:none;width:' + boxW + 'px;height:' + boxH + 'px';
            document.body.appendChild(box);
            var mp = new global.maplibregl.Map({
                container: box,
                style: style3d(basemap(), st.d3.exaggeration),
                center: src.getCenter(), zoom: src.getZoom() + Math.log2(boxW / cssW),
                bearing: src.getBearing(), pitch: src.getPitch(), maxPitch: 80,
                interactive: false, attributionControl: false, fadeDuration: 0,
                pixelRatio: outW / boxW, maxCanvasSize: [side, side], preserveDrawingBuffer: true
            });
            function dispose() {
                try { mp.remove(); } catch (e) { /* já removido */ }
                box.remove();
            }
            return waitMapIdle(mp, EXPORT_3D_TIMEOUT, function () {
                setOverlays3d(mp, layers, boxW / lay.map.w);
            }).then(function () {
                return { image: mp.getCanvas(), P: projector3d(mp, boxW, boxH, lay), reduced: k < 1, dispose: dispose };
            }, function (err) {
                dispose();
                throw err;
            });
        }

        // --- Exportação ------------------------------------------------------

        function setStatus(text, kind) {
            statusEl.textContent = text || '';
            statusEl.className = 'mc-status' + (kind ? ' is-' + kind : '');
        }

        exportBtn.addEventListener('click', function () {
            if (busy) return;
            busy = true;
            exportBtn.disabled = true;
            document.body.classList.add('is-exporting');
            var dpi = Number(st.dpi) || 300;
            var maxDpi = Math.floor(Math.sqrt(MAX_PIXELS / (lay.W * lay.H)) * 25.4);
            var note = '';
            if (dpi > maxDpi) {
                note = ' (resolução reduzida para ' + maxDpi + ' dpi nesta folha)';
                dpi = maxDpi;
            }
            var pxPerMm = dpi / 25.4;
            var P = projector();
            var bm = basemap();
            var exportLay = lay;
            var format = st.format;
            var three = is3d(), shot = null;
            var filename = 'mapa-' + slugify(st.info.imovel || st.title) + (three ? '-3d' : '') + '.' + (format === 'jpg' ? 'jpg' : format);
            var failedTiles = 0;
            setStatus('Preparando…');
            document.fonts.ready.then(function () {
                if (three) {
                    setStatus('Montando a vista 3D em alta resolução…');
                    return ensure3d().then(function () { return render3dShot(pxPerMm); }).then(function (r) {
                        shot = r;
                        return null;
                    });
                }
                return bm.url ? buildMosaic(bm, P, exportLay, pxPerMm, function (t) { setStatus(t); }) : null;
            }).then(function (mosaic) {
                if (mosaic) failedTiles = mosaic.failed;
                setStatus('Desenhando a folha…');
                var canvas = document.createElement('canvas');
                canvas.width = Math.round(exportLay.W * pxPerMm);
                canvas.height = Math.round(exportLay.H * pxPerMm);
                var ctx = canvas.getContext('2d');
                if (!ctx) throw new Error('Memória insuficiente para esta folha. Escolha uma resolução menor.');
                ctx.setTransform(pxPerMm, 0, 0, pxPerMm, 0, 0);
                renderPage(ctx, st, layers, exportLay, shot ? shot.P : P, {
                    preview: false, pxPerMm: pxPerMm, mosaic: mosaic, ufs: ufs, focus: focus, basemap: bm,
                    d3: shot ? {
                        pitch: st.d3.pitch, bearing: st.d3.bearing, exaggeration: st.d3.exaggeration, image: shot.image
                    } : null
                });
                if (mosaic) { mosaic.canvas.width = mosaic.canvas.height = 0; }
                if (shot) {
                    if (shot.reduced) note += ' (vista 3D com menos detalhe nesta folha: limite da placa de vídeo)';
                    shot.dispose();
                    shot = null;
                }
                setStatus('Gerando o arquivo…');
                if (format === 'png') return canvasBlob(canvas, 'image/png');
                return canvasBlob(canvas, 'image/jpeg', 0.92).then(function (jpeg) {
                    if (format === 'jpg') return jpeg;
                    return jpeg.arrayBuffer().then(function (buf) {
                        return jpegToPdf(new Uint8Array(buf), canvas.width, canvas.height, exportLay.W, exportLay.H, st.title);
                    });
                });
            }).then(function (blob) {
                saveBlob(blob, filename);
                var warn = failedTiles ? ' Atenção: ' + failedTiles + ' pedaço(s) da imagem de fundo não vieram.' : '';
                setStatus('Mapa baixado: ' + filename + note + '.' + warn, failedTiles ? 'warn' : 'ok');
            }).catch(function (err) {
                setStatus((err && err.message) || 'Não foi possível gerar o mapa.', 'error');
            }).then(function () {
                if (shot) shot.dispose();
                busy = false;
                exportBtn.disabled = false;
                document.body.classList.remove('is-exporting');
            });
        });

        document.getElementById('mc_reset_view').addEventListener('click', function () {
            fitTo(property ? property.bbox : layersBbox(false));
        });

        // --- Início ----------------------------------------------------------

        applyBasemap();
        var first = property ? property.bbox : layersBbox(false);
        view.cx = (first[0] + first[2]) / 2;
        view.cy = (first[1] + first[3]) / 2;
        relayout();
        fitTo(first, true);
        if (!can3d) {
            var r3 = document.getElementById('mc_view_3d');
            if (r3) r3.disabled = true;
            document.getElementById('mc_3d_unavailable').hidden = false;
        }
        applyView();
        if (window.ResizeObserver) new ResizeObserver(scheduleRelayout).observe(stage);
        else window.addEventListener('resize', scheduleRelayout);

        if (meta.ufs_url) {
            fetch(meta.ufs_url).then(function (r) { return r.json(); }).then(function (json) {
                ufs = insetGeometry(json);
                scheduleDraw();
            }).catch(function () { ufs = []; });
        }
        if (document.fonts) {
            Promise.all(['400', '500', '600', '700'].map(function (w) {
                return document.fonts.load(w + ' 12px Inter');
            })).then(scheduleDraw, scheduleDraw);
        }
    }

    global.MapComposer = {
        init: init,
        // Expostos para teste.
        _utmForward: utmForward,
        _utmInverse: utmInverse,
        _niceScaleUp: niceScaleUp,
        _stepScale: stepScale,
        _niceCeil: niceCeil,
        _niceFloor: niceFloor,
        _dms: dms,
        _computeLayout: computeLayout,
        _jpegToPdf: jpegToPdf
    };
})(window);
