// Catálogo da tela Bases de Dados: busca, filtros, ordenação e detalhes.
(function () {
    'use strict';

    var list = document.getElementById('db-list');
    if (!list) return;

    var cards = Array.prototype.slice.call(list.querySelectorAll('.db-card'));
    var q = document.getElementById('db-q');
    var sort = document.getElementById('db-sort');
    var chips = document.querySelectorAll('.db-chip');
    var count = document.getElementById('db-count');
    var none = document.getElementById('db-none');
    var filtro = '';

    function normaliza(texto) {
        return (texto || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
    }

    function aplica() {
        var termo = normaliza(q.value.trim());
        var partes = filtro ? filtro.split(':') : null;
        var visiveis = 0;
        cards.forEach(function (card) {
            var ok = (!termo || normaliza(card.dataset.nome).indexOf(termo) !== -1) &&
                     (!partes || card.dataset[partes[0]] === partes[1]);
            card.hidden = !ok;
            if (ok) visiveis++;
        });
        count.textContent = visiveis;
        none.hidden = visiveis !== 0;
    }

    function ordena() {
        var chave = sort.value;
        var ordenados = cards.slice().sort(function (a, b) {
            if (chave === 'nome') return a.dataset.label.localeCompare(b.dataset.label, 'pt-BR');
            return Number(b.dataset[chave]) - Number(a.dataset[chave]);
        });
        ordenados.forEach(function (card) { list.insertBefore(card, none); });
    }

    q.addEventListener('input', aplica);
    sort.addEventListener('change', ordena);
    chips.forEach(function (chip) {
        chip.addEventListener('click', function () {
            filtro = chip.dataset.filter;
            chips.forEach(function (c) {
                c.classList.toggle('active', c === chip);
                c.setAttribute('aria-pressed', c === chip ? 'true' : 'false');
            });
            aplica();
        });
    });

    // Nome do arquivo escolhido no botão de upload
    list.querySelectorAll('.db-file input[type=file]').forEach(function (input) {
        input.addEventListener('change', function () {
            var alvo = input.closest('.db-file').querySelector('.db-file-name');
            alvo.textContent = input.files.length ? input.files[0].name : 'Nenhum arquivo escolhido';
            alvo.classList.toggle('has-file', input.files.length > 0);
        });
    });

    // Volta com a base aberta depois de salvar (#base-Modelo na URL)
    if (location.hash.indexOf('#base-') === 0) {
        var alvo = document.getElementById(location.hash.slice(1));
        if (alvo && alvo.tagName === 'DETAILS') {
            alvo.open = true;
            setTimeout(function () { alvo.scrollIntoView({ block: 'start' }); }, 50);
        }
    }
})();
