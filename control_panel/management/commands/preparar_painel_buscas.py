from django.core.cache import cache
from django.core.management.base import BaseCommand

from analysis.models import SearchHistory
from control_panel.search_stats import FACTS_KEY, compute_facts


class Command(BaseCommand):
    help = ('Calcula e guarda no cache os dados de cada busca usados pela tela de Buscas do painel '
            '(mapa, município, tempo e bases com conflito). Só processa o que ainda não está no cache.')

    def add_arguments(self, parser):
        parser.add_argument('--lote', type=int, default=50)
        parser.add_argument('--refazer', action='store_true', help='Recalcula mesmo o que já está no cache.')

    def handle(self, *args, lote, refazer, **options):
        ids = list(SearchHistory.objects.filter(sucesso=True).order_by('-created_at').values_list('id', flat=True))
        if not refazer:
            cached = cache.get_many([FACTS_KEY.format(pk) for pk in ids])
            ids = [pk for pk in ids if FACTS_KEY.format(pk) not in cached]
        self.stdout.write(f'{len(ids)} busca(s) para preparar.')
        for start in range(0, len(ids), lote):
            compute_facts(ids[start:start + lote])
            self.stdout.write(f'  {min(start + lote, len(ids))}/{len(ids)}')
        self.stdout.write(self.style.SUCCESS('Pronto.'))
