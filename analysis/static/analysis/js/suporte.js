/*
 * Botão flutuante de suporte: o usuário abre chamados (sugestão, reclamação,
 * problema técnico, dúvida) e conversa com a equipe da 2M.
 *
 * Os chamados viram solicitações no portal do cliente da 2M (CRM); as
 * respostas voltam para cá pela sincronização do servidor
 * (authentication/suporte.py). Esta tela só fala com o próprio TerraView.
 *
 * Carregado pela tag {% suporte %} (authentication/templatetags/suporte.py),
 * que entrega em #sp-config os endereços, o token CSRF, o tamanho máximo da
 * mensagem e quantas respostas ainda não foram lidas.
 *
 * Um elemento com data-suporte-abrir em qualquer lugar da página também abre
 * a janela. Enquanto o tour guiado está aberto o botão some.
 */
(function () {
    'use strict';

    var doc = document;
    var cfgEl = doc.getElementById('sp-config');
    var raiz = doc.getElementById('sp-root');
    if (!cfgEl || !raiz || window.TerraSuporte) return;
    var cfg;
    try { cfg = JSON.parse(cfgEl.textContent); } catch (e) { return; }

    var $ = function (id) { return doc.getElementById(id); };
    var fab = $('sp-fab'), painel = $('sp-panel'), badge = $('sp-badge');
    var titulo = $('sp-title'), sub = $('sp-sub'), voltar = $('sp-voltar'), carregando = $('sp-carregando');
    var lista = $('sp-lista'), novaBtn = $('sp-nova-btn');
    var form = $('sp-form'), texto = $('sp-mensagem'), erro = $('sp-erro'), contador = $('sp-contador'),
        enviar = $('sp-enviar');
    var msgs = $('sp-msgs'), resp = $('sp-resp'), respTexto = $('sp-resp-texto'), respErro = $('sp-resp-erro'),
        respEnviar = $('sp-resp-enviar');
    var MIN = 5;
    var SUB_PADRAO = sub.textContent;

    var estado = { view: null, conversas: null, atual: null, assinatura: '' };
    var timerConversa = 0, timerBadge = 0;

    // ------------------------------------------------------------------
    // Utilidades
    // ------------------------------------------------------------------

    function url(modelo, id) { return modelo.replace(/\/0\/$/, '/' + id + '/'); }

    function pedir(endereco, dados) {
        var opcoes = {
            credentials: 'same-origin',
            headers: { 'X-CSRFToken': cfg.csrf, 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json' }
        };
        if (dados) { opcoes.method = 'POST'; opcoes.body = dados; }
        return fetch(endereco, opcoes).then(function (r) {
            // Sessão expirada: o login_required devolve a página de login.
            if (r.redirected) throw new Error('Sua sessão expirou. Entre de novo para usar o suporte.');
            return r.json().catch(function () { return {}; }).then(function (corpo) {
                if (!r.ok) throw new Error(corpo.erro || 'Não foi possível falar com o servidor. Tente de novo.');
                return corpo;
            });
        }, function () { throw new Error('Sem conexão com o servidor. Tente de novo.'); });
    }

    function el(tag, classe, txt) {
        var n = doc.createElement(tag);
        if (classe) n.className = classe;
        if (txt != null) n.textContent = txt;
        return n;
    }

    function quando(iso) {
        var d = new Date(iso);
        if (isNaN(d)) return '';
        var hoje = new Date();
        var mesmoDia = d.toDateString() === hoje.toDateString();
        return mesmoDia
            ? d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })
            : d.toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
    }

    function mostrarBadge(n) {
        n = Number(n) || 0;
        badge.hidden = n <= 0;
        badge.textContent = n > 9 ? '9+' : String(n);
        fab.setAttribute('aria-label', n > 0
            ? 'Suporte: ' + n + (n === 1 ? ' resposta nova' : ' respostas novas')
            : 'Suporte');
    }

    // ------------------------------------------------------------------
    // Janela e telas (lista, nova, conversa)
    // ------------------------------------------------------------------

    function aberto() { return !painel.hidden; }

    function mostrarView(nome) {
        estado.view = nome;
        painel.querySelectorAll('[data-sp-view]').forEach(function (v) {
            v.hidden = v.getAttribute('data-sp-view') !== nome;
        });
        carregando.hidden = true;
        var temLista = estado.conversas && estado.conversas.length > 0;
        voltar.hidden = !(nome === 'conversa' || (nome === 'nova' && temLista));
        if (nome !== 'conversa') {
            titulo.textContent = nome === 'nova' && temLista ? 'Nova mensagem' : 'Fale com o suporte';
            sub.textContent = SUB_PADRAO;
            pararConversa();
        }
    }

    function abrir() {
        painel.hidden = false;
        raiz.classList.add('is-aberto');
        fab.setAttribute('aria-expanded', 'true');
        if (estado.view === 'conversa' && estado.atual) {
            // Volta para a conversa em que estava, já com o que chegou enquanto a janela esteve fechada.
            atualizarConversa();
            agendarConversa();
            carregarLista(false);
            return;
        }
        carregarLista(true);
    }

    function fechar(devolverFoco) {
        painel.hidden = true;
        raiz.classList.remove('is-aberto');
        fab.setAttribute('aria-expanded', 'false');
        pararConversa();
        if (devolverFoco) fab.focus();
    }

    function carregarLista(focar) {
        if (estado.conversas === null) {
            painel.querySelectorAll('[data-sp-view]').forEach(function (v) { v.hidden = true; });
            carregando.hidden = false;
        }
        return pedir(cfg.conversas).then(function (dados) {
            estado.conversas = dados.conversas || [];
            mostrarBadge(dados.nao_lidas);
            if (!aberto()) return;
            if (!estado.conversas.length) {
                mostrarView('nova');
                if (focar) setTimeout(function () { texto.focus(); }, 30);
                return;
            }
            if (estado.view === 'conversa' || estado.view === 'nova' && texto.value.trim()) return;
            desenharLista();
            mostrarView('lista');
            if (focar) setTimeout(function () { novaBtn.focus(); }, 30);
        }).catch(function (e) {
            if (estado.conversas === null) estado.conversas = [];
            mostrarView('nova');
            erro.textContent = e.message;
        });
    }

    function desenharLista() {
        lista.textContent = '';
        estado.conversas.forEach(function (c) {
            var li = el('li');
            var b = el('button', 'sp-item' + (c.nao_lidas ? ' tem-novas' : ''));
            b.type = 'button';
            b.setAttribute('data-id', c.id);
            var topo = el('span', 'sp-item-topo');
            topo.appendChild(el('strong', null, c.tipo));
            topo.appendChild(el('span', 'sp-situacao sp-fase-' + (c.fase || 'recebida'), c.situacao));
            b.appendChild(topo);
            b.appendChild(el('span', 'sp-item-resumo', (c.resumo_da_equipe ? 'Equipe 2M: ' : '') + c.resumo));
            var pe = el('span', 'sp-item-pe');
            pe.appendChild(el('span', null, (c.protocolo ? 'Chamado ' + c.protocolo + ' · ' : '') + quando(c.atualizada_em)));
            if (c.nao_lidas) pe.appendChild(el('span', 'sp-item-novas', c.nao_lidas + (c.nao_lidas === 1 ? ' nova' : ' novas')));
            b.appendChild(pe);
            li.appendChild(b);
            lista.appendChild(li);
        });
    }

    // ------------------------------------------------------------------
    // Conversa de um chamado
    // ------------------------------------------------------------------

    function abrirConversa(id) {
        estado.atual = id;
        estado.assinatura = '';
        msgs.textContent = '';
        respErro.textContent = '';
        mostrarView('conversa');
        titulo.textContent = 'Carregando…';
        sub.textContent = '';
        return atualizarConversa().then(function () {
            setTimeout(function () { respTexto.focus(); }, 30);
            agendarConversa();
        });
    }

    function atualizarConversa() {
        var id = estado.atual;
        return pedir(url(cfg.conversa, id)).then(function (dados) {
            if (estado.atual !== id || estado.view !== 'conversa') return;
            desenharConversa(dados);
        }).catch(function (e) { respErro.textContent = e.message; });
    }

    function desenharConversa(dados) {
        var c = dados.conversa;
        mostrarBadge(dados.nao_lidas);
        titulo.textContent = c.tipo + (c.protocolo ? ' · ' + c.protocolo : '');
        sub.textContent = '';
        sub.appendChild(el('span', 'sp-situacao sp-fase-' + (c.fase || 'recebida'), c.situacao));
        if (c.fase === 'enviando') {
            sub.appendChild(doc.createTextNode(' Vai para a equipe assim que a conexão voltar.'));
        } else if (c.fechada) {
            sub.appendChild(doc.createTextNode(' Se precisar, é só escrever de novo.'));
        }

        var ultima = dados.mensagens[dados.mensagens.length - 1];
        var assinatura = dados.mensagens.length + ':' + (ultima ? ultima.id + (ultima.pendente ? 'p' : '') : '');
        if (assinatura === estado.assinatura) return;
        var noFim = msgs.scrollHeight - msgs.scrollTop - msgs.clientHeight < 40 || !estado.assinatura;
        estado.assinatura = assinatura;

        msgs.textContent = '';
        dados.mensagens.forEach(function (m) {
            var li = el('li', 'sp-msg ' + (m.da_equipe ? 'da-equipe' : 'minha'));
            var cab = el('span', 'sp-msg-cab');
            cab.appendChild(el('strong', null, m.da_equipe ? (m.autor || 'Equipe 2M') + ' · 2M Software' : 'Você'));
            cab.appendChild(el('time', null, m.pendente ? 'enviando…' : quando(m.criada_em)));
            li.appendChild(cab);
            if (m.texto) li.appendChild(el('p', 'sp-msg-texto', m.texto));
            if (m.arquivo) {
                var a = el('a', 'sp-msg-arquivo', m.arquivo);
                a.href = url(cfg.arquivo, m.id);
                a.target = '_blank';
                a.rel = 'noopener';
                li.appendChild(a);
            }
            msgs.appendChild(li);
        });
        if (noFim) msgs.scrollTop = msgs.scrollHeight;
    }

    // Enquanto a conversa está aberta, confere de tempos em tempos se a equipe respondeu.
    function agendarConversa() {
        pararConversa();
        timerConversa = setInterval(function () {
            if (doc.hidden || !aberto() || estado.view !== 'conversa') return;
            atualizarConversa();
        }, 15000);
    }
    function pararConversa() { if (timerConversa) { clearInterval(timerConversa); timerConversa = 0; } }

    // ------------------------------------------------------------------
    // Eventos
    // ------------------------------------------------------------------

    fab.addEventListener('click', function () { if (aberto()) fechar(false); else abrir(); });

    painel.addEventListener('click', function (ev) {
        if (ev.target.closest('[data-sp-fechar]')) { fechar(true); return; }
        var item = ev.target.closest('.sp-item');
        if (item) abrirConversa(Number(item.getAttribute('data-id')));
    });

    voltar.addEventListener('click', function () {
        estado.atual = null;
        if (estado.conversas && estado.conversas.length) { desenharLista(); mostrarView('lista'); }
        carregarLista(false);
        novaBtn.focus();
    });

    novaBtn.addEventListener('click', function () {
        mostrarView('nova');
        erro.textContent = '';
        texto.focus();
    });

    doc.addEventListener('keydown', function (ev) {
        if (ev.key === 'Escape' && aberto()) fechar(true);
    });

    // Clique fora da janela fecha (mas não apaga o que já foi escrito).
    doc.addEventListener('mousedown', function (ev) {
        if (aberto() && !raiz.contains(ev.target)) fechar(false);
    });

    doc.addEventListener('click', function (ev) {
        var gatilho = ev.target.closest && ev.target.closest('[data-suporte-abrir]');
        if (!gatilho) return;
        ev.preventDefault();
        abrir();
    });

    function mostrarErro(msg) {
        erro.textContent = msg || '';
        texto.classList.toggle('is-invalido', !!msg);
    }

    function atualizarContador() { contador.textContent = texto.value.length + '/' + cfg.max; }

    texto.addEventListener('input', function () {
        atualizarContador();
        if (erro.textContent && texto.value.trim().length >= MIN) mostrarErro('');
    });

    form.addEventListener('submit', function (ev) {
        ev.preventDefault();
        var mensagem = texto.value.trim();
        if (mensagem.length < MIN) {
            mostrarErro('Escreva a sua mensagem.');
            texto.focus();
            return;
        }
        var dados = new FormData(form);
        dados.set('mensagem', mensagem);
        dados.set('pagina', location.pathname + location.search);
        enviar.disabled = true;
        enviar.textContent = 'Enviando…';
        mostrarErro('');
        pedir(cfg.abrir, dados).then(function (corpo) {
            form.reset();
            atualizarContador();
            estado.conversas = [corpo.conversa].concat(estado.conversas || []);
            return abrirConversa(corpo.conversa.id);
        }).catch(function (e) {
            mostrarErro(e.message);
        }).then(function () {
            enviar.disabled = false;
            enviar.textContent = 'Enviar mensagem';
        });
    });

    resp.addEventListener('submit', function (ev) {
        ev.preventDefault();
        var mensagem = respTexto.value.trim();
        if (mensagem.length < MIN) {
            respErro.textContent = 'Escreva a sua mensagem.';
            respTexto.focus();
            return;
        }
        var id = estado.atual;
        var dados = new FormData();
        dados.set('mensagem', mensagem);
        respEnviar.disabled = true;
        respErro.textContent = '';
        pedir(url(cfg.conversa, id), dados).then(function (corpo) {
            respTexto.value = '';
            if (estado.atual === id) {
                estado.assinatura = '';
                desenharConversa(corpo);
                msgs.scrollTop = msgs.scrollHeight;
            }
        }).catch(function (e) {
            respErro.textContent = e.message;
        }).then(function () {
            respEnviar.disabled = false;
            respTexto.focus();
        });
    });

    // Enter envia; Shift+Enter quebra a linha.
    respTexto.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) {
            ev.preventDefault();
            resp.requestSubmit ? resp.requestSubmit() : resp.dispatchEvent(new Event('submit', { cancelable: true }));
        }
    });

    // O número do botão: respostas da equipe ainda não lidas.
    function conferirNaoLidas() {
        if (doc.hidden || aberto()) return;
        pedir(cfg.naoLidas).then(function (d) { mostrarBadge(d.nao_lidas); }).catch(function () {});
    }
    timerBadge = setInterval(conferirNaoLidas, 60000);
    doc.addEventListener('visibilitychange', function () { if (!doc.hidden) conferirNaoLidas(); });

    // ------------------------------------------------------------------
    // Convivência com o tour guiado e com os controles do mapa
    // ------------------------------------------------------------------

    // Some enquanto o tour guiado está na tela. O tour.js põe o seu .tg-root
    // direto no <body> e o mostra/esconde pelo atributo hidden.
    var tourVigiado = null;
    var vigiaTour = new MutationObserver(acompanharTour);
    function acompanharTour() {
        var tour = doc.querySelector('body > .tg-root');
        if (tour && tour !== tourVigiado) {
            tourVigiado = tour;
            vigiaTour.observe(tour, { attributes: true, attributeFilter: ['hidden'] });
        }
        var tourAberto = !!(tour && !tour.hidden);
        doc.body.classList.toggle('sp-escondido', tourAberto);
        if (tourAberto && aberto()) fechar(false);
    }
    new MutationObserver(acompanharTour).observe(doc.body, { childList: true });
    acompanharTour();

    // Os mapas põem zoom, tela cheia, escala e créditos no canto inferior
    // direito: o botão sobe para ficar acima de toda a coluna de controles
    // que passa por baixo dele.
    var CANTOS = '.maplibregl-ctrl-bottom-right, .leaflet-bottom.leaflet-right';
    function posicionar() {
        raiz.style.bottom = '';
        raiz.style.removeProperty('--sp-bottom');
        var base = parseFloat(getComputedStyle(raiz).bottom) || 0; // o do CSS (muda no celular)
        var alto = doc.documentElement.clientHeight || window.innerHeight;
        var fabR = fab.getBoundingClientRect();
        var topo = Infinity;
        doc.querySelectorAll(CANTOS).forEach(function (canto) {
            Array.prototype.forEach.call(canto.children, function (ctrl) {
                var r = ctrl.getBoundingClientRect();
                if (r.width < 2 || r.height < 2 || r.top >= alto || r.bottom <= 0) return;
                if (r.left >= fabR.right || r.right <= fabR.left) return;
                // Controle coberto por outro painel da tela (ex.: gaveta aberta) não conta.
                var cx = Math.min(r.left + r.width / 2, window.innerWidth - 1);
                var cy = Math.min(r.top + r.height / 2, alto - 1);
                var visto = doc.elementFromPoint(cx, cy);
                if (visto && !ctrl.contains(visto) && !raiz.contains(visto)) return;
                topo = Math.min(topo, r.top);
            });
        });
        // Nunca acima da metade da tela: aí é melhor ficar por cima de um controle.
        var precisa = topo === Infinity ? base : Math.min(alto - topo + 10, alto * 0.5);
        if (precisa > base) {
            raiz.style.bottom = Math.round(precisa) + 'px';
            raiz.style.setProperty('--sp-bottom', Math.round(precisa) + 'px'); // limita a altura da janela
        }
    }
    var agendado = 0;
    function reposicionar() {
        if (agendado) return;
        agendado = requestAnimationFrame(function () { agendado = 0; posicionar(); });
    }
    window.addEventListener('resize', reposicionar);
    window.addEventListener('scroll', reposicionar, { passive: true });
    // Os controles do mapa entram depois do carregamento (e mudam de tamanho).
    [300, 1500, 4000].forEach(function (ms) { setTimeout(reposicionar, ms); });
    if (window.ResizeObserver) {
        var vigiaCantos = new ResizeObserver(reposicionar);
        setTimeout(function () {
            doc.querySelectorAll(CANTOS).forEach(function (c) { vigiaCantos.observe(c); });
        }, 1500);
    }

    atualizarContador();
    mostrarBadge(cfg.inicial);
    window.TerraSuporte = { abrir: abrir, fechar: fechar };
})();
