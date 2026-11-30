"""Recria o usuário de teste como se tivesse acabado de se cadastrar.

Serve para testar a experiência de quem chega agora (questionário inicial,
tour guiado em cada tela, histórico vazio) sem criar uma conta nova a cada vez:

    python manage.py resetar_usuario_teste
    python manage.py resetar_usuario_teste --usuario outro --senha outra

Apaga o usuário e o que é dele (histórico de buscas e lotes de cruzamento,
que ficariam órfãos e entrariam nas estatísticas como anônimos) e o cria de
novo, sem staff: o middleware de onboarding pula quem é staff.
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from analysis.models import CrossBatch, SearchHistory
from authentication.models import UserProfile


class Command(BaseCommand):
    help = 'Apaga e recria o usuário de teste, que volta a ser um usuário novo.'

    def add_arguments(self, parser):
        parser.add_argument('--usuario', default='teste')
        parser.add_argument('--senha', default='teste')

    def handle(self, *args, usuario, senha, **options):
        User = get_user_model()
        existente = User.objects.filter(username=usuario).first()
        # Trava para não apagar uma conta de verdade por engano.
        if existente and (existente.is_staff or existente.is_superuser):
            raise CommandError(f'"{usuario}" é staff/superusuário: não é uma conta de teste.')

        with transaction.atomic():
            if existente:
                buscas, _ = SearchHistory.objects.filter(user=existente).delete()
                lotes, _ = CrossBatch.objects.filter(user=existente).delete()
                existente.delete()
                self.stdout.write(f'Apagado "{usuario}" ({buscas} buscas, {lotes} lotes).')

            user = User.objects.create_user(username=usuario, password=senha)
            # Igual ao cadastro (RegisterView): perfil com os valores padrão,
            # questionário pendente e tour ligado, sem nenhuma tela vista.
            UserProfile.objects.create(user=user)

        self.stdout.write(self.style.SUCCESS(
            f'Usuário "{usuario}" pronto como novo. Entre com {usuario} / {senha}.'
        ))
