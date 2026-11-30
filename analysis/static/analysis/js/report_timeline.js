/**
 * Linha do tempo do relatório impresso (analysis/report_print.html): uma
 * foto de satélite da propriedade por ano, escolhidos na tela.
 *
 * Cada ano é pedido à parte (`ReportTimelineView`), alguns de cada vez: o
 * servidor procura a cena mais limpa do ano e recorta a foto, o que leva
 * alguns segundos. `printReport` espera `reportTimelinePending()`.
 */
(function (global) {
    'use strict';

    var picker = document.querySelector('.timeline__picker');
    var grid = document.querySelector('.timeline__grid');
    var propEl = document.getElementById('linha-tempo-propriedade');
    if (!picker || !grid || !propEl) return;

    var STORAGE_KEY = 'terraview.linhaTempo.anos';
    var EM_PARALELO = 3;
    var MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho',
                 'agosto', 'setembro', 'outubro', 'novembro', 'dezembro'];

    var url = picker.dataset.url;
    var anoMin = parseInt(picker.dataset.min, 10);
    var anoMax = parseInt(picker.dataset.max, 10);
    var maxAnos = parseInt(picker.dataset.maxAnos, 10);
    var sugeridos = picker.dataset.sugeridos.split(',').map(Number);
    var propriedade = JSON.parse(propEl.textContent);

    var chips = picker.querySelector('.timeline__chips');
    var select = picker.querySelector('.timeline__select');
    var reset = picker.querySelector('.timeline__reset');

    // Por ano: { promise, data } (o resultado fica para quando o ano volta).
    var pedidos = {};
    var fila = [];
    var ativos = 0;

    function valido(ano) {
        return ano >= anoMin && ano <= anoMax;
    }

    function normalizar(anos) {
        var vistos = {};
        return anos.filter(function (a) {
            if (!valido(a) || vistos[a]) return false;
            vistos[a] = true;
            return true;
        }).sort(function (a, b) { return a - b; }).slice(-maxAnos);
    }

    function lerAnos() {
        try {
            var salvo = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null');
            if (Array.isArray(salvo) && salvo.length) return normalizar(salvo.map(Number));
        } catch (e) { /* sem armazenamento: usa os sugeridos */ }
        return normalizar(sugeridos);
    }

    function salvarAnos() {
        try {
            if (anos.join() === normalizar(sugeridos).join()) localStorage.removeItem(STORAGE_KEY);
            else localStorage.setItem(STORAGE_KEY, JSON.stringify(anos));
        } catch (e) { /* ignora */ }
    }

    var anos = lerAnos();

    function el(tag, cls, text) {
        var node = document.createElement(tag);
        if (cls) node.className = cls;
        if (text != null) node.textContent = text;
        return node;
    }

    function num(valor, casas) {
        return Number(valor).toLocaleString('pt-BR', { minimumFractionDigits: casas, maximumFractionDigits: casas });
    }

    function dataPorExtenso(iso) {
        var p = (iso || '').split('-');
        if (p.length !== 3) return iso || '';
        var dia = parseInt(p[2], 10);
        return (dia === 1 ? '1º' : dia) + ' de ' + MESES[parseInt(p[1], 10) - 1] + ' de ' + p[0];
    }

    // ---- Pedidos ao servidor, alguns de cada vez ----

    function buscar(ano, tentativas) {
        return fetch(url + 'ano=' + ano, { credentials: 'same-origin' }).then(function (r) {
            return r.json().catch(function () { return { erro: 'Resposta inválida do servidor.' }; });
        }, function () {
            // Conexão caída no meio: uma nova tentativa antes de desistir.
            if (tentativas > 1) {
                return new Promise(function (r) { setTimeout(r, 1500); }).then(function () {
                    return buscar(ano, tentativas - 1);
                });
            }
            return { erro: 'Sem conexão com o servidor.' };
        });
    }

    function proximo() {
        while (ativos < EM_PARALELO && fila.length) {
            var job = fila.shift();
            ativos++;
            buscar(job.ano, 2)
                .then(job.resolve)
                .then(function () { ativos--; proximo(); });
        }
    }

    /** Falha passageira (servidor ou conexão): não é a resposta do ano. */
    function passageiro(data) {
        return !!data.erro && !data.hasOwnProperty('nativa');
    }

    function pedir(ano) {
        if (!pedidos[ano]) {
            var item = {};
            item.promise = new Promise(function (resolve) {
                fila.push({ ano: ano, resolve: resolve });
            }).then(function (data) {
                data.ano = ano;
                item.data = data;
                // Falha passageira não fica guardada: o próximo pedido tenta de novo.
                if (passageiro(data)) delete pedidos[ano];
                return data;
            });
            pedidos[ano] = item;
            proximo();
        }
        return pedidos[ano].promise;
    }

    // ---- Desenho ----

    function preencher(fig, data) {
        var corpo = fig.querySelector('.timeline__body');
        corpo.innerHTML = '';
        fig.classList.remove('is-loading');

        if (data.imagem) {
            var mapa = el('div', 'report-map timeline__map');
            mapa.id = 'map-linha-tempo-' + data.ano;
            corpo.appendChild(mapa);
            global.initReportMap(mapa.id, {
                propriedade: propriedade, itens: [], cor: null, imagem: data.imagem, fundo: false
            });
            corpo.appendChild(el('p', 'timeline__meta',
                dataPorExtenso(data.data) + ' · ' + data.satelite + ' · pixel de ' + data.resolucao + ' m'));
        } else {
            fig.classList.add('is-empty');
            var vazio = el('div', 'timeline__empty');
            vazio.appendChild(el('span', null, data.erro || 'Imagem indisponível.'));
            if (passageiro(data)) {
                var denovo = el('button', 'timeline__retry', 'Tentar de novo');
                denovo.type = 'button';
                denovo.addEventListener('click', function () { carregar(fig, data.ano); });
                vazio.appendChild(denovo);
            }
            corpo.appendChild(vazio);
        }

        if (data.nativa) {
            var anoMapa = data.nativa.ano !== data.ano ? ' (MapBiomas ' + data.nativa.ano + ')' : '';
            corpo.appendChild(el('p', 'timeline__native',
                'Vegetação nativa' + anoMapa + ': ' + num(data.nativa.nativa, 2) + ' ha · ' +
                num(data.nativa.nativa_pct, data.nativa.nativa_pct < 10 ? 1 : 0) + '% da área'));
        }
        (data.avisos || []).forEach(function (aviso) {
            corpo.appendChild(el('p', 'timeline__warn', aviso));
        });
    }

    function desenharGrade() {
        grid.innerHTML = '';
        if (!anos.length) {
            grid.appendChild(el('p', 'map-note', 'Escolha ao menos um ano acima para ver a foto da área.'));
            return;
        }
        anos.forEach(function (ano) {
            var fig = el('figure', 'map-figure timeline__item is-loading');
            fig.appendChild(el('figcaption', 'timeline__year', String(ano)));
            fig.appendChild(el('div', 'timeline__body'));
            grid.appendChild(fig);
            carregar(fig, ano);
        });
    }

    function carregar(fig, ano) {
        var corpo = fig.querySelector('.timeline__body');
        corpo.innerHTML = '';
        corpo.appendChild(el('div', 'timeline__empty', 'Buscando a foto de ' + ano + '…'));
        fig.classList.remove('is-empty');
        fig.classList.add('is-loading');
        pedir(ano).then(function (data) {
            if (fig.isConnected) preencher(fig, data);
        });
    }

    function desenharSeletor() {
        chips.innerHTML = '';
        anos.forEach(function (ano) {
            var chip = el('span', 'timeline__chip', String(ano));
            var remover = el('button', 'timeline__chip-x', '×');
            remover.type = 'button';
            remover.title = 'Tirar ' + ano + ' do relatório';
            remover.setAttribute('aria-label', remover.title);
            remover.addEventListener('click', function () {
                anos = anos.filter(function (a) { return a !== ano; });
                atualizar();
            });
            chip.appendChild(remover);
            chips.appendChild(chip);
        });

        select.innerHTML = '';
        var cheio = anos.length >= maxAnos;
        var primeira = el('option', null, cheio ? 'Limite de ' + maxAnos + ' anos' : '+ Adicionar ano');
        primeira.value = '';
        select.appendChild(primeira);
        for (var a = anoMax; a >= anoMin; a--) {
            if (anos.indexOf(a) !== -1) continue;
            var opt = el('option', null, String(a));
            opt.value = String(a);
            select.appendChild(opt);
        }
        select.disabled = cheio;
        reset.hidden = anos.join() === normalizar(sugeridos).join();
    }

    function atualizar() {
        salvarAnos();
        desenharSeletor();
        desenharGrade();
    }

    select.addEventListener('change', function () {
        var ano = parseInt(select.value, 10);
        if (valido(ano)) {
            anos = normalizar(anos.concat([ano]));
            atualizar();
        }
    });
    reset.addEventListener('click', function () {
        anos = normalizar(sugeridos);
        atualizar();
    });

    /** Promise que resolve quando as fotos que estão sendo buscadas chegaram. */
    global.reportTimelinePending = function () {
        return Promise.all(anos.map(function (ano) { return pedidos[ano] && pedidos[ano].promise; }))
            .then(function () {
                // A foto entra no mapa por um <img>: espera ela ser decodificada.
                var imgs = grid.querySelectorAll('.timeline__map img');
                return Promise.all(Array.prototype.map.call(imgs, function (img) {
                    return img.decode ? img.decode().catch(function () {}) : null;
                }));
            });
    };

    atualizar();
})(window);
