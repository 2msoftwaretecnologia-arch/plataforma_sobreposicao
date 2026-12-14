/*
 * Tour guiado da plataforma.
 *
 * Cada tela carrega este arquivo pela tag {% tour_guiado 'chave' %}
 * (authentication/templatetags/tour_guiado.py), que entrega em #tg-config:
 *   chave  qual tour é o desta tela (ver TOURS abaixo)
 *   auto   se ele deve abrir sozinho (usuário novo que ainda não o viu)
 *   url    para onde avisar que o tour foi visto ou recusado
 *   csrf   token do Django para esse aviso
 *
 * Um elemento com o atributo data-tour-replay em qualquer lugar da página
 * abre o tour de novo (o item "Como usar" dos menus).
 *
 * Os passos apontam para elementos que já existem nas telas. Um passo cujo
 * elemento não está na tela (outra largura, função ausente, resultado sem
 * mapa...) é pulado. `antes` prepara a tela (abre uma aba, uma gaveta) e
 * registra com ctx.desfazer() o que deve voltar ao normal ao sair do grupo
 * de passos (ou do tour).
 */
(function () {
    'use strict';

    var doc = document;
    var cfgEl = doc.getElementById('tg-config');
    if (!cfgEl || window.TerraTour) return;
    var cfg;
    try { cfg = JSON.parse(cfgEl.textContent); } catch (e) { return; }

    var MOBILE = '(max-width: 640px)';
    var reduzMovimento = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    // ------------------------------------------------------------------
    // Utilidades
    // ------------------------------------------------------------------

    function ehCelular() { return window.matchMedia ? window.matchMedia(MOBILE).matches : janela().w <= 640; }

    // Área visível da janela. innerWidth/innerHeight crescem quando a página é
    // mais larga que o celular (ex.: uma tabela larga) e jogariam o cartão
    // para fora da tela; o clientWidth/Height da raiz não.
    function janela() {
        var raizDoc = doc.documentElement;
        return { w: raizDoc.clientWidth || window.innerWidth, h: raizDoc.clientHeight || window.innerHeight };
    }

    function espera(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

    function visivel(el) {
        if (!el || !el.isConnected) return false;
        if (el.closest('[hidden]')) return false;
        var r = el.getBoundingClientRect();
        if (r.width < 2 || r.height < 2) return false;
        var st = getComputedStyle(el);
        return st.visibility !== 'hidden' && st.display !== 'none' && Number(st.opacity) > 0.05;
    }

    // Elementos visíveis que casam com o seletor (string ou lista).
    function achar(alvo) {
        var lista = Array.isArray(alvo) ? alvo : [alvo];
        var achados = [];
        lista.forEach(function (sel) {
            doc.querySelectorAll(sel).forEach(function (el) { if (visivel(el)) achados.push(el); });
        });
        return achados;
    }

    function aguardar(fn, limite) {
        var fim = Date.now() + (limite || 1500);
        return new Promise(function (resolve) {
            (function tenta() {
                var v = fn();
                if (v || Date.now() > fim) return resolve(v);
                setTimeout(tenta, 100);
            })();
        });
    }

    function clicar(sel) {
        var el = typeof sel === 'string' ? doc.querySelector(sel) : sel;
        if (el) el.click();
        return !!el;
    }

    function icone(nome) {
        var d = {
            bussola: '<circle cx="12" cy="12" r="9"/><path d="m15.5 8.5-2 5-5 2 2-5z"/>',
            check: '<circle cx="12" cy="12" r="9"/><path d="m8.2 12.4 2.5 2.5 5-5.4"/>',
            mapa: '<path d="M9 4.5 3.5 6.5v13L9 17.5l6 2 5.5-2v-13L15 6.5z"/><path d="M9 4.5v13M15 6.5v13"/>',
            fechar: '<path d="m6.5 6.5 11 11M17.5 6.5l-11 11"/>'
        }[nome] || '';
        return '<svg viewBox="0 0 24 24" aria-hidden="true">' + d + '</svg>';
    }

    // ------------------------------------------------------------------
    // Ajudantes das telas
    // ------------------------------------------------------------------

    // Painel de camadas do mapa (maps.js): abre na aba pedida. No celular ele
    // começa fechado; o tour fecha de novo e volta para a primeira aba no fim.
    function abrirPainel(ctx, aba) {
        var painel = doc.querySelector('.map-panel');
        if (!painel) return Promise.resolve();
        if (!painel.classList.contains('is-open')) {
            clicar(painel.querySelector('.map-panel-open'));
            ctx.desfazer(function () { clicar('.map-panel.is-open .map-panel-close'); });
        }
        var botao = doc.getElementById('map-panel-tab-' + aba);
        if (botao && !botao.classList.contains('is-active')) {
            var ativa = painel.querySelector('.map-panel-tab.is-active');
            botao.click();
            if (ativa) ctx.desfazer(function () { if (!ativa.classList.contains('is-active')) ativa.click(); });
        }
        return espera(250);
    }

    // Gaveta "Analisar propriedade" da tela inicial (explorar.js).
    function abrirGaveta(ctx) {
        var gaveta = doc.getElementById('ex_drawer');
        if (gaveta && gaveta.hidden) {
            clicar('#ex_analyze_open');
            ctx.desfazer(function () { if (!gaveta.hidden) clicar('#ex_drawer_close'); });
        }
        return espera(250);
    }

    function abrirDetails(ctx, sel) {
        var el = doc.querySelector(sel);
        if (el && !el.open) {
            el.open = true;
            ctx.desfazer(function () { el.open = false; });
        }
        return espera(120);
    }

    // ------------------------------------------------------------------
    // Os tours de cada tela
    // ------------------------------------------------------------------

    var BOAS_VINDAS = {
        centro: true,
        inicio: true,
        icone: 'bussola',
        titulo: 'Bem-vindo ao TerraView',
        texto: '<p>Em cerca de um minuto, mostramos o essencial: como achar um lugar, ver imagens de satélite, desenhar no mapa e <strong>analisar uma propriedade</strong>.</p>' +
            '<p>Você pode rever este tour quando quiser pelo <strong>Como usar</strong>, no alto da tela.</p>'
    };

    var TOURS = {
        explorar: {
            requer: '#map-imoveis',
            passos: [
                BOAS_VINDAS,
                {
                    alvo: '#ex_search',
                    titulo: 'Vá direto a um lugar',
                    texto: '<p>Digite um <strong>município</strong>, um <strong>número do CAR</strong> ou uma <strong>coordenada</strong> (graus decimais, graus/minutos/segundos ou UTM) e clique em <strong>Ir</strong>. O mapa voa até lá.</p>' +
                        '<p>No município, o mapa desenha o <strong>limite oficial do IBGE</strong> (qualquer estado), que você pode guardar nos desenhos ou analisar.</p>'
                },
                {
                    alvo: '.ex-tools',
                    titulo: 'Desenhe e meça',
                    texto: '<p><strong>Polígono</strong> mostra área e perímetro, <strong>Linha</strong> mede distâncias e <strong>Ponto</strong> marca um local. Clique no mapa para marcar os vértices e no primeiro ponto para fechar o polígono.</p>' +
                        '<p><strong>Editar</strong> ajusta os vértices depois. Clique num desenho para renomear, mudar a cor ou <strong>analisar aquela área</strong>.</p>'
                },
                {
                    grupo: 'painel',
                    alvo: '.map-panel',
                    antes: function (ctx) { return abrirPainel(ctx, 'lugares'); },
                    lado: 'left',
                    titulo: 'Seus desenhos e camadas',
                    texto: '<p>Na aba <strong>Desenhos</strong> ficam os seus desenhos, guardados neste navegador. Dá para <strong>importar</strong> e <strong>baixar em KML</strong>.</p>' +
                        '<p>Ligue <strong>Imóveis do CAR (SICAR)</strong> e aproxime o mapa no Tocantins: clique num imóvel para ver os dados dele e analisá-lo.</p>'
                },
                {
                    grupo: 'painel',
                    alvo: '.map-panel',
                    antes: function (ctx) { return abrirPainel(ctx, 'imagem'); },
                    lado: 'left',
                    titulo: 'Imagens de satélite',
                    texto: '<p>Escolha a imagem do fundo: <strong>Esri</strong> em alta resolução (com imagens antigas por data), <strong>Sentinel-2</strong> mês a mês, <strong>Landsat</strong> desde 1984 e <strong>CBERS</strong>, além de mapas de ruas e topográfico.</p>' +
                        '<p>No fim da aba, baixe a imagem da área em <strong>GeoTIFF</strong> para usar no QGIS ou ArcGIS.</p>'
                },
                {
                    grupo: 'painel',
                    alvo: '.map-panel',
                    antes: function (ctx) { return abrirPainel(ctx, 'imagem'); },
                    lado: 'left',
                    titulo: 'NDVI e outras composições',
                    texto: '<p>No <strong>Sentinel-2</strong> e no <strong>Landsat</strong>, o campo <strong>Composição</strong> troca a forma de ver a mesma cena:</p>' +
                        '<ul><li><strong>NDVI</strong>: vigor da vegetação, do vermelho (sem vegetação) ao verde (mata densa);</li>' +
                        '<li><strong>Falsa-cor</strong>: vegetação em vermelho, boa para separar mata, pasto e lavoura;</li>' +
                        '<li><strong>SWIR</strong> e <strong>Agricultura</strong>: destacam solo exposto, desmate e queimada;</li>' +
                        '<li><strong>Temperatura da superfície</strong> (Landsat 8/9) e <strong>uso do solo</strong> do MapBiomas, ano a ano.</li></ul>'
                },
                {
                    grupo: 'painel',
                    alvo: '.map-panel',
                    antes: function (ctx) { return abrirPainel(ctx, 'tematicas'); },
                    lado: 'left',
                    titulo: 'Camadas temáticas',
                    texto: '<p>Sobreponha <strong>MapBiomas</strong> (uso do solo), área queimada, alertas de desmatamento do <strong>DETER</strong>, focos de calor, <strong>declividade</strong> e relevo. Marque uma camada para escolher o período e a transparência.</p>'
                },
                {
                    alvo: ['.map-download-shortcut', '.compare-toggle'],
                    uniao: true,
                    lado: 'right',
                    titulo: 'Compare e baixe imagens',
                    texto: '<p><strong>Comparar</strong> põe duas imagens lado a lado, com uma cortina para ver o antes e o depois. <strong>Só imagem</strong> esconde desenhos e rótulos, e <strong>Baixar imagem</strong> salva o que está na tela.</p>'
                },
                {
                    alvo: '#map_view_switch',
                    titulo: 'Veja em 3D',
                    texto: '<p>Mostra a imagem de satélite sobre o <strong>relevo</strong>: só em 3D ou em <strong>2D + 3D</strong>, lado a lado e andando juntos.</p>'
                },
                {
                    alvo: '#ex_analyze_open',
                    titulo: 'Analisar propriedade',
                    texto: '<p>O coração da plataforma: cruza um imóvel com as <strong>bases ambientais e fundiárias</strong> do Tocantins (APP, reserva legal, embargos, desmatamento, unidades de conservação, terras indígenas e outras) e mostra cada sobreposição.</p>'
                },
                {
                    grupo: 'gaveta',
                    alvo: '#ex_drawer .mode-switch',
                    antes: abrirGaveta,
                    lado: 'left',
                    titulo: 'Escolha como informar a área',
                    texto: '<ul>' +
                        '<li><strong>ZIP</strong>: o shapefile do imóvel compactado.</li>' +
                        '<li><strong>KML</strong>: arquivo do Google Earth (KML ou KMZ).</li>' +
                        '<li><strong>Coordenadas</strong>: 1 ponto acha o imóvel do CAR; 3 ou mais formam a área.</li>' +
                        '<li><strong>CAR</strong>: o número do Recibo Federal.</li>' +
                        '<li><strong>Demonstrativo</strong> ou <strong>Recibo</strong>: o PDF do CAR.</li>' +
                        '</ul><p>Depois é só clicar em <strong>Analisar propriedade</strong>.</p>'
                },
                {
                    grupo: 'menu',
                    alvo: ['#ex_menu > summary', '#ex_menu .ex-menu-list'],
                    uniao: true,
                    antes: function (ctx) { return abrirDetails(ctx, '#ex_menu'); },
                    lado: 'left',
                    titulo: 'Menu',
                    texto: function () {
                        return '<p>Aqui ficam o <strong>Meu histórico</strong> (todas as suas análises), <strong>Localizações (KMZ)</strong> e outras formas de ver o mapa' +
                            (ehCelular() ? ', além do <strong>Como usar</strong>, que abre este tour de novo.</p>' : '.</p>');
                    }
                },
                {
                    alvo: '.ex-help-btn',
                    lado: 'bottom',
                    titulo: 'Como usar',
                    texto: '<p>Ficou alguma dúvida? Clique aqui a qualquer momento para ver este tour de novo.</p>'
                },
                {
                    centro: true,
                    fim: true,
                    icone: 'check',
                    titulo: 'Tudo pronto!',
                    texto: '<p>Uma boa forma de começar: busque o seu município ou um número do CAR lá em cima e clique em <strong>Analisar propriedade</strong>.</p>' +
                        '<p>Nas outras telas, mostramos uma dica rápida na primeira visita.</p>'
                }
            ]
        },

        resultado: {
            requer: '#ws',
            passos: [
                {
                    alvo: '.rh-inner',
                    titulo: 'O resumo da análise',
                    texto: '<p>Onde fica a área, o tamanho dela e <strong>em quantas bases</strong> houve sobreposição. É o primeiro olhar sobre o imóvel.</p>'
                },
                {
                    alvo: '.ov-seg',
                    titulo: 'Filtre por gravidade',
                    texto: '<p>As bases com sobreposição são agrupadas em <strong>Críticas</strong>, de <strong>Atenção</strong> e <strong>Informativas</strong>. Clique num grupo para ver só ele, ou use a busca para achar uma base, um nome ou um número.</p>'
                },
                {
                    alvo: '.ov-base__sum',
                    lado: 'right',
                    titulo: 'Cada base sobreposta',
                    texto: '<p>Clique numa base para abrir os detalhes: a área e o percentual sobrepostos, os itens encontrados, <strong>Ver no mapa</strong> e o botão para <strong>baixar os recortes</strong>.</p>'
                },
                {
                    alvo: '#ws_map',
                    lado: 'left',
                    titulo: 'O mapa do resultado',
                    texto: '<p>A propriedade e as bases sobrepostas. No painel <strong>Camadas</strong> você liga e desliga as bases, troca a imagem de satélite e põe camadas temáticas.</p>' +
                        '<p>O botão <strong>Lista</strong> esconde a lista para o mapa usar a tela toda.</p>'
                },
                {
                    alvo: '.rh-actions',
                    titulo: 'Relatório e arquivos',
                    texto: '<p>Gere o <strong>relatório</strong> para imprimir ou salvar em PDF e baixe o polígono da propriedade em <strong>Shapefile</strong> ou <strong>KML</strong>.</p>'
                },
                {
                    alvo: '.nav-actions',
                    titulo: 'Tudo fica salvo',
                    texto: '<p>Esta análise já está no <strong>Meu histórico</strong>: dá para abri-la de novo depois, sem refazer. <strong>Nova análise</strong> volta ao mapa.</p>',
                    fim: true
                }
            ]
        },

        historico: {
            requer: '.historico-table, .panel',
            passos: [
                {
                    alvo: '.historico-filtros',
                    titulo: 'Ache uma análise antiga',
                    texto: '<p>Busque pelo <strong>número do CAR</strong> ou pelo <strong>município</strong> e filtre pelo tipo de busca.</p>'
                },
                {
                    alvo: '.historico-table',
                    titulo: 'Suas análises',
                    texto: '<p>Cada linha é uma análise que você fez, com a área, os conflitos encontrados e a data. Clique em <strong>Ver resultado</strong> para abrir tudo de novo, <strong>sem refazer a análise</strong>.</p>',
                    fim: true
                }
            ]
        },

        localizacoes: {
            requer: '#loc_form',
            passos: [
                {
                    alvo: '#loc_form',
                    titulo: 'Em qual imóvel cada ponto está',
                    texto: '<p>Envie um <strong>KMZ ou KML</strong> com vários pontos (por exemplo, marcados no Google Earth ou no celular). A plataforma descobre em qual <strong>imóvel do CAR</strong> e em qual <strong>parcela do SIGEF</strong> cada um cai.</p>' +
                        '<p>Depois do envio aparecem o mapa, a lista dos imóveis encontrados e o <strong>cruzamento em lote</strong>, que analisa todos eles de uma vez.</p>'
                },
                {
                    alvo: '.loc-stats, .loc-stat--main',
                    titulo: 'O resumo',
                    texto: '<p>Quantos pontos caíram dentro de um imóvel, quantos ficaram fora e quantos estão fora do Tocantins.</p>'
                },
                {
                    alvo: '#loc_lote_form',
                    titulo: 'Cruzamento em lote',
                    texto: '<p>Analise de uma vez <strong>todos os imóveis</strong> encontrados. O lote roda em segundo plano e fica em <strong>Meus lotes</strong>.</p>'
                },
                {
                    alvo: '#loc_points',
                    titulo: 'Todas as localizações',
                    texto: '<p>A lista completa, com busca, filtro e o botão para baixar em <strong>CSV</strong>.</p>',
                    fim: true
                }
            ]
        },

        sicar3d: {
            requer: '.panel',
            passos: [
                {
                    alvo: '.panel h1',
                    titulo: 'O SICAR em 3D',
                    texto: '<p>Os imóveis do CAR sobre o relevo do Tocantins. O mapa passeia sozinho de cidade em cidade; clique num imóvel para ver os detalhes.</p>'
                },
                {
                    alvo: '.tour-controls, #tour_play',
                    titulo: 'Controle o passeio',
                    texto: '<p>Pause o passeio automático ou vá para a cidade anterior ou a próxima.</p>'
                },
                {
                    alvo: '#base_list',
                    titulo: 'Bases no mapa',
                    texto: '<p>Ligue e desligue as bases mostradas sobre o relevo.</p>'
                },
                {
                    alvo: '#entry_dock',
                    lado: 'left',
                    titulo: 'Analisar propriedade',
                    texto: '<p>Informe o imóvel (ZIP, KML, coordenadas, número do CAR ou o PDF do demonstrativo/recibo) para cruzá-lo com as bases ambientais e fundiárias.</p>'
                },
                {
                    alvo: '.panel-view-switch',
                    titulo: 'Outras formas de ver',
                    texto: '<p><strong>Explorar</strong> é a tela completa, com imagens de satélite e desenho. <strong>2D simples</strong> é um mapa leve do CAR.</p>',
                    fim: true
                }
            ]
        },

        simples: {
            requer: '#map',
            passos: [
                {
                    alvo: '#s_search',
                    titulo: 'Vá direto a um lugar',
                    texto: '<p>Busque um <strong>município</strong> ou um <strong>número do CAR</strong> e clique em <strong>Buscar</strong>: o mapa vai até lá.</p>'
                },
                {
                    alvo: '.s-side',
                    lado: 'right',
                    titulo: 'Analisar imóvel',
                    texto: '<p>Informe o imóvel (ZIP, KML, coordenadas, número do CAR ou o PDF do demonstrativo/recibo) e clique em <strong>Analisar</strong> para cruzá-lo com as bases ambientais e fundiárias.</p>'
                },
                {
                    alvo: ['.s-legend', '.s-basemap'],
                    uniao: true,
                    titulo: 'O mapa',
                    texto: '<p>Troque entre <strong>Satélite</strong> e <strong>Mapa</strong> e ligue ou desligue os <strong>Imóveis do CAR</strong>. Aproxime e clique num imóvel para ver os dados dele e analisá-lo.</p>'
                },
                {
                    alvo: ['.s-top .view-switch', '.s-nav'],
                    uniao: true,
                    titulo: 'Mais opções',
                    texto: '<p>Seu <strong>histórico</strong>, as <strong>Localizações (KMZ)</strong> e as outras formas de ver o mapa, como a tela <strong>Explorar</strong>, a mais completa.</p>',
                    fim: true
                }
            ]
        }
    };

    var definicao = TOURS[cfg.chave];
    if (!definicao) return;

    // ------------------------------------------------------------------
    // Interface
    // ------------------------------------------------------------------

    var raiz, bloco, luz, cartao, seta, elPasso, elFechar, elIcone, elTitulo, elTexto, elPontos, btVoltar, btProximo;

    function montar() {
        raiz = doc.createElement('div');
        raiz.className = 'tg-root';
        raiz.hidden = true;
        raiz.innerHTML =
            '<div class="tg-block"></div>' +
            '<div class="tg-spot" aria-hidden="true"></div>' +
            '<div class="tg-card" role="dialog" aria-modal="true" aria-labelledby="tg-title" aria-describedby="tg-text" tabindex="-1">' +
            '  <span class="tg-arrow" aria-hidden="true"></span>' +
            '  <div class="tg-head"><span class="tg-step"></span>' +
            '    <button type="button" class="tg-close" aria-label="Fechar o tour">' + icone('fechar') + '</button></div>' +
            '  <div class="tg-badge" aria-hidden="true"></div>' +
            '  <h2 class="tg-title" id="tg-title" tabindex="-1"></h2>' +
            '  <div class="tg-text" id="tg-text"></div>' +
            '  <div class="tg-foot"><div class="tg-dots" aria-hidden="true"></div>' +
            '    <div class="tg-actions">' +
            '      <button type="button" class="tg-btn tg-btn-ghost" data-tg="voltar">Voltar</button>' +
            '      <button type="button" class="tg-btn tg-btn-primary" data-tg="proximo">Próximo</button>' +
            '    </div></div>' +
            '</div>';
        doc.body.appendChild(raiz);
        bloco = raiz.querySelector('.tg-block');
        luz = raiz.querySelector('.tg-spot');
        cartao = raiz.querySelector('.tg-card');
        seta = raiz.querySelector('.tg-arrow');
        elPasso = raiz.querySelector('.tg-step');
        elFechar = raiz.querySelector('.tg-close');
        elIcone = raiz.querySelector('.tg-badge');
        elTitulo = raiz.querySelector('.tg-title');
        elTexto = raiz.querySelector('.tg-text');
        elPontos = raiz.querySelector('.tg-dots');
        btVoltar = raiz.querySelector('[data-tg="voltar"]');
        btProximo = raiz.querySelector('[data-tg="proximo"]');

        elFechar.addEventListener('click', function () { encerrar('visto'); });
        btVoltar.addEventListener('click', function () {
            if (passos[indice] && passos[indice].inicio) encerrar(manual ? 'visto' : 'desligar');
            else ir(-1);
        });
        btProximo.addEventListener('click', function () {
            if (ehUltimo()) encerrar('visto');
            else ir(1);
        });
        // Clique fora do cartão: não faz nada (o tour não some sem querer),
        // só chama a atenção para o cartão.
        bloco.addEventListener('click', function () {
            cartao.animate && !reduzMovimento && cartao.animate(
                [{ transform: cartao.style.transform + ' scale(1)' }, { transform: cartao.style.transform + ' scale(1.025)' }, { transform: cartao.style.transform + ' scale(1)' }],
                { duration: 260 });
        });
        raiz.addEventListener('keydown', teclado);
        // Cliques e teclas dentro do tour não chegam aos atalhos da página
        // (ex.: o menu da tela inicial fecha a cada clique fora dele).
        ['click', 'mousedown', 'pointerdown', 'touchstart', 'keydown'].forEach(function (tipo) {
            raiz.addEventListener(tipo, function (e) { e.stopPropagation(); });
        });
    }

    // ------------------------------------------------------------------
    // Estado do tour
    // ------------------------------------------------------------------

    var ativo = false, manual = false, passos = [], indice = 0, alvoAtual = [], grupoAtual = null;
    var desfazeres = {};      // grupo → funções que devolvem a tela ao normal
    var focoAntes = null, laco = null, trocando = 0, primeiraVez = true;

    function ctxDoPasso(passo) {
        var grupo = passo.grupo || ('passo-' + passos.indexOf(passo));
        return {
            celular: ehCelular(),
            desfazer: function (fn) { (desfazeres[grupo] = desfazeres[grupo] || []).push(fn); }
        };
    }

    function desfazerGrupo(grupo) {
        var lista = desfazeres[grupo] || [];
        delete desfazeres[grupo];
        lista.reverse().forEach(function (fn) { try { fn(); } catch (e) { /* segue */ } });
    }

    function desfazerTudo() { Object.keys(desfazeres).forEach(desfazerGrupo); }

    function ehUltimo() { return !!(passos[indice] && (passos[indice].fim || indice === passos.length - 1)); }

    function grupoDe(passo, i) { return passo.grupo || ('passo-' + i); }

    function iniciar(eManual) {
        if (ativo) return;
        if (!raiz) montar();
        manual = !!eManual;
        // Só os passos que fazem sentido agora: os de centro, os que preparam
        // a tela (antes) e os cujo elemento existe.
        passos = definicao.passos.filter(function (p) {
            if (p.inicio && manual) return true;
            return p.centro || p.antes || achar(p.alvo).length > 0;
        });
        if (!passos.filter(function (p) { return !p.centro; }).length) return;
        ativo = true;
        focoAntes = doc.activeElement;
        indice = 0;
        grupoAtual = null;
        primeiraVez = true;
        raiz.hidden = false;
        window.addEventListener('resize', agendar, true);
        window.addEventListener('scroll', agendar, true);
        laco = setInterval(posicionar, 350); // telas com animação (gavetas, mapa)
        mostrar(0, 1);
    }

    function ir(direcao) { mostrar(indice + direcao, direcao); }

    function mostrar(i, direcao) {
        if (i < 0) i = 0;
        if (i >= passos.length) return encerrar('visto');
        var passo = passos[i];
        var vez = ++trocando;
        var grupoNovo = grupoDe(passo, i);
        if (grupoAtual && grupoAtual !== grupoNovo) desfazerGrupo(grupoAtual);
        grupoAtual = grupoNovo;

        // `antes` roda depois do clique que trouxe até aqui terminar.
        var preparo = espera(0).then(function () {
            if (vez !== trocando || !ativo || !passo.antes) return null;
            return passo.antes(ctxDoPasso(passo));
        });
        preparo.then(function () {
            if (vez !== trocando || !ativo) return null;
            return passo.centro ? [] : aguardar(function () { var a = achar(passo.alvo); return a.length ? a : null; }, 1500);
        }).then(function (alvo) {
            if (vez !== trocando || !ativo) return;
            if (!passo.centro && !alvo) {
                // Elemento sumiu (ou nunca apareceu): pula este passo.
                passos.splice(i, 1);
                return mostrar(direcao < 0 ? i - 1 : i, direcao);
            }
            indice = i;
            alvoAtual = passo.centro ? [] : (passo.uniao ? alvo : [alvo[0]]);
            return trazerParaTela(alvoAtual).then(function () {
                if (vez !== trocando || !ativo) return;
                preencher(passo);
                if (primeiraVez) {
                    cartao.style.transition = luz.style.transition = 'none';
                    posicionar();
                    cartao.offsetWidth; // aplica a posição antes de religar a animação
                    cartao.style.transition = luz.style.transition = '';
                    primeiraVez = false;
                }
                posicionar();
                elTitulo.focus({ preventScroll: true });
            });
        });
    }

    function trazerParaTela(alvo) {
        if (!alvo.length) return Promise.resolve();
        var r = alvo[0].getBoundingClientRect();
        var vh = janela().h;
        if (r.top >= 0 && r.bottom <= vh) return Promise.resolve();
        if (r.height > vh * 0.8 && r.top < vh * 0.5 && r.bottom > 0) return Promise.resolve();
        alvo[0].scrollIntoView({ block: r.height > vh * 0.6 ? 'start' : 'center', behavior: reduzMovimento ? 'auto' : 'smooth' });
        return espera(reduzMovimento ? 60 : 450);
    }

    function preencher(passo) {
        var total = passos.length;
        var centro = !!passo.centro;
        raiz.classList.toggle('is-center', centro);
        elPasso.textContent = passo.inicio ? 'Tour guiado' : (passo.fim && centro ? 'Fim do tour' : 'Passo ' + (indice + 1) + ' de ' + total);
        elIcone.hidden = !passo.icone;
        elIcone.innerHTML = passo.icone ? icone(passo.icone) : '';
        elTitulo.textContent = passo.titulo;
        elTexto.innerHTML = typeof passo.texto === 'function' ? passo.texto() : passo.texto;

        if (passo.inicio) {
            btVoltar.textContent = manual ? 'Fechar' : 'Agora não';
            btProximo.textContent = 'Começar o tour';
        } else {
            btVoltar.textContent = 'Voltar';
            btProximo.textContent = ehUltimo() ? 'Concluir' : 'Próximo';
        }
        btVoltar.hidden = indice === 0 && !passo.inicio;

        elPontos.innerHTML = '';
        passos.forEach(function (_, k) {
            var p = doc.createElement('i');
            if (k === indice) p.className = 'is-on';
            else if (k < indice) p.className = 'is-done';
            elPontos.appendChild(p);
        });

        if (!reduzMovimento) {
            cartao.classList.add('is-entering');
            requestAnimationFrame(function () { requestAnimationFrame(function () { cartao.classList.remove('is-entering'); }); });
        }
    }

    // ------------------------------------------------------------------
    // Posição da luz e do cartão
    // ------------------------------------------------------------------

    var agendado = false;
    function agendar() {
        if (agendado) return;
        agendado = true;
        requestAnimationFrame(function () { agendado = false; posicionar(); });
    }

    function retanguloDoAlvo() {
        var vivos = alvoAtual.filter(function (el) { return el.isConnected; });
        if (!vivos.length) return null;
        var r = { top: Infinity, left: Infinity, right: -Infinity, bottom: -Infinity };
        vivos.forEach(function (el) {
            var b = el.getBoundingClientRect();
            r.top = Math.min(r.top, b.top);
            r.left = Math.min(r.left, b.left);
            r.right = Math.max(r.right, b.right);
            r.bottom = Math.max(r.bottom, b.bottom);
        });
        var pad = 6, vw = janela().w, vh = janela().h;
        r.top = Math.max(4, r.top - pad);
        r.left = Math.max(4, r.left - pad);
        r.right = Math.min(vw - 4, r.right + pad);
        r.bottom = Math.min(vh - 4, r.bottom + pad);
        r.width = Math.max(0, r.right - r.left);
        r.height = Math.max(0, r.bottom - r.top);
        return r;
    }

    function posicionar() {
        if (!ativo || !raiz || raiz.hidden) return;
        var vw = janela().w, vh = janela().h, m = 12, gap = 16;
        var cw = cartao.offsetWidth, ch = cartao.offsetHeight;
        var passo = passos[indice] || {};

        if (raiz.classList.contains('is-center')) {
            seta.hidden = true;
            moverCartao((vw - cw) / 2, Math.max(m, (vh - ch) / 2));
            return;
        }

        var r = retanguloDoAlvo();
        if (!r) return;
        luz.style.transform = 'translate(' + r.left + 'px,' + r.top + 'px)';
        luz.style.width = r.width + 'px';
        luz.style.height = r.height + 'px';

        if (ehCelular()) {
            // Folha embaixo, ou em cima quando o alvo está na metade de baixo.
            seta.hidden = true;
            var meio = (r.top + r.bottom) / 2;
            var embaixo = meio < vh * 0.55;
            var x = (vw - cw) / 2;
            var y = embaixo ? vh - ch - 10 : 10;
            // Não cobrir um alvo pequeno se der para evitar.
            if (embaixo && y < r.bottom + 8 && r.top - ch - 18 > 0) y = 10;
            if (!embaixo && y + ch > r.top - 8 && r.bottom + ch + 18 < vh) y = vh - ch - 10;
            moverCartao(x, y);
            return;
        }

        var lados = ['bottom', 'right', 'left', 'top'];
        if (passo.lado) lados = [passo.lado].concat(lados.filter(function (l) { return l !== passo.lado; }));
        var escolha = null;
        for (var k = 0; k < lados.length && !escolha; k++) {
            var lado = lados[k], left, top;
            if (lado === 'bottom' || lado === 'top') {
                left = r.left + r.width / 2 - cw / 2;
                top = lado === 'bottom' ? r.bottom + gap : r.top - gap - ch;
                if (top < m || top + ch > vh - m) continue;
            } else {
                left = lado === 'right' ? r.right + gap : r.left - gap - cw;
                top = r.top + r.height / 2 - ch / 2;
                if (left < m || left + cw > vw - m) continue;
            }
            escolha = { lado: lado, left: limitar(left, m, vw - cw - m), top: limitar(top, m, vh - ch - m) };
        }

        if (!escolha) {
            // Alvo enorme (o mapa inteiro, por exemplo): cartão por cima, embaixo.
            seta.hidden = true;
            moverCartao(limitar(r.left + r.width / 2 - cw / 2, m, vw - cw - m), limitar(r.bottom - ch - 24, m, vh - ch - m));
            return;
        }

        seta.hidden = false;
        seta.setAttribute('data-side', escolha.lado);
        if (escolha.lado === 'bottom' || escolha.lado === 'top') {
            seta.style.left = limitar(r.left + r.width / 2 - escolha.left - 7, 18, cw - 32) + 'px';
            seta.style.top = '';
        } else {
            seta.style.top = limitar(r.top + r.height / 2 - escolha.top - 7, 18, ch - 32) + 'px';
            seta.style.left = '';
        }
        moverCartao(escolha.left, escolha.top);
    }

    function moverCartao(x, y) { cartao.style.transform = 'translate(' + Math.round(x) + 'px,' + Math.round(y) + 'px)'; }

    function limitar(v, min, max) { return Math.max(min, Math.min(max, v)); }

    // ------------------------------------------------------------------
    // Teclado e fim
    // ------------------------------------------------------------------

    function teclado(e) {
        if (e.key === 'Escape') { e.preventDefault(); encerrar('visto'); return; }
        var emBotao = e.target && e.target.tagName === 'BUTTON';
        if (e.key === 'ArrowRight' || (e.key === 'Enter' && !emBotao)) { e.preventDefault(); btProximo.click(); return; }
        if (e.key === 'ArrowLeft' && !btVoltar.hidden && !(passos[indice] || {}).inicio) { e.preventDefault(); ir(-1); return; }
        if (e.key === 'Tab') {
            var focaveis = Array.prototype.filter.call(cartao.querySelectorAll('button'), function (b) { return !b.hidden; });
            if (!focaveis.length) return;
            var primeiro = focaveis[0], ultimo = focaveis[focaveis.length - 1];
            if (e.shiftKey && (doc.activeElement === primeiro || !cartao.contains(doc.activeElement))) { e.preventDefault(); ultimo.focus(); }
            else if (!e.shiftKey && doc.activeElement === ultimo) { e.preventDefault(); primeiro.focus(); }
        }
    }

    function encerrar(acao) {
        if (!ativo) return;
        ativo = false;
        trocando++;
        clearInterval(laco);
        window.removeEventListener('resize', agendar, true);
        window.removeEventListener('scroll', agendar, true);
        desfazerTudo();
        raiz.hidden = true;
        raiz.classList.remove('is-center');
        if (focoAntes && focoAntes.focus && focoAntes.isConnected) focoAntes.focus({ preventScroll: true });
        avisar(acao);
    }

    function avisar(acao) {
        if (!cfg.url) return;
        var corpo = 'tour=' + encodeURIComponent(cfg.chave) + '&acao=' + encodeURIComponent(acao);
        try {
            fetch(cfg.url, {
                method: 'POST',
                credentials: 'same-origin',
                keepalive: true,
                headers: { 'Content-Type': 'application/x-www-form-urlencoded', 'X-CSRFToken': cfg.csrf },
                body: corpo
            }).catch(function () { /* sem rede: o tour só aparece de novo na próxima visita */ });
        } catch (e) { /* idem */ }
    }

    // ------------------------------------------------------------------
    // Abrir: sozinho (usuário novo) ou pelo "Como usar"
    // ------------------------------------------------------------------

    doc.addEventListener('click', function (e) {
        var gatilho = e.target.closest && e.target.closest('[data-tour-replay]');
        if (!gatilho) return;
        e.preventDefault();
        var menu = gatilho.closest('details[open]');
        if (menu) menu.open = false;
        setTimeout(function () { iniciar(true); }, 60);
    });

    function telaPronta() {
        var splash = doc.getElementById('boot-splash');
        var splashFora = !splash || splash.hidden || splash.classList.contains('is-leaving');
        // Abertura depois do login (swarm-intro.js) ainda montando a tela.
        var raiz = doc.documentElement;
        var introFora = !raiz.classList.contains('swarm-pending') && !raiz.classList.contains('swarm-active');
        return doc.readyState === 'complete' && splashFora && introFora && !doc.body.classList.contains('is-searching');
    }

    function abrirSozinho() {
        aguardar(telaPronta, 45000)
            .then(function () { return aguardar(function () { return achar(definicao.requer).length > 0; }, 8000); })
            .then(function (ok) {
                if (!ok) return; // a tela não tem o que o tour mostra: fica para a próxima
                return espera(700).then(function () { if (!ativo) iniciar(false); });
            });
    }

    window.TerraTour = {
        iniciar: function () { iniciar(true); },
        encerrar: function () { encerrar('visto'); },
        _tours: TOURS
    };

    if (cfg.auto) {
        if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', abrirSozinho);
        else abrirSozinho();
    }
})();
