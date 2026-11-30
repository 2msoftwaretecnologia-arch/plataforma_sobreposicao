from django.core.management.base import BaseCommand

from environmental_layers.tasks.phytoecology_importer import PhytoecologyAreaImporter


class Command(BaseCommand):
    help = (
        "Recarrega a base de Fitoecologia direto do WFS do IBGE (BDIA, vegetação "
        "1:250.000), recortada no Tocantins. Substitui todos os registros atuais."
    )

    def handle(self, *args, **options):
        total = PhytoecologyAreaImporter().execute()
        self.stdout.write(self.style.SUCCESS(f"{total} áreas de fitoecologia importadas."))
