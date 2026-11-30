"""Tour guiado da plataforma: quem o recebe e o que já foi visto.

Cada tela da plataforma (não o painel administrativo) tem o seu tour, com os
passos em `analysis/static/analysis/js/tour.js`. Ele abre sozinho na primeira
visita de um usuário novo a essa tela; depois, só pelo link "Como usar" dos
menus. Fechar ou concluir marca a tela como vista; "Agora não", no começo do
tour da tela inicial, desliga os tours automáticos de vez.
"""
from .models import UserProfile

# Chave do tour → tela onde ele roda.
TOURS = {
    'explorar': 'Tela inicial (navegação livre)',
    'resultado': 'Resultado da análise',
    'historico': 'Meu histórico',
    'localizacoes': 'Localizações (KMZ)',
    'sicar3d': 'SICAR em 3D',
    'simples': 'Mapa 2D do CAR',
}

ACOES = ('visto', 'desligar')


def deve_abrir_sozinho(user, chave):
    """O tour `chave` deve abrir sozinho para este usuário agora?"""
    if not getattr(user, 'is_authenticated', False) or chave not in TOURS:
        return False
    perfil = UserProfile.objects.filter(user=user).only('tour_guiado', 'tours_vistos').first()
    if perfil is None:
        return False
    return perfil.tour_guiado and chave not in (perfil.tours_vistos or [])


def registrar(user, chave, acao='visto'):
    """Marca o tour `chave` como visto; com `acao='desligar'`, também desliga
    os tours automáticos. Devolve o perfil salvo."""
    if chave not in TOURS:
        raise ValueError(f'Tour desconhecido: {chave!r}')
    if acao not in ACOES:
        raise ValueError(f'Ação desconhecida: {acao!r}')
    # Sem perfil ainda (contas criadas pelo admin, equipe): não é um usuário
    # novo vindo do cadastro, então o perfil nasce com o tour desligado.
    perfil, _ = UserProfile.objects.get_or_create(user=user, defaults={'tour_guiado': False})
    vistos = list(perfil.tours_vistos or [])
    if chave not in vistos:
        vistos.append(chave)
    perfil.tours_vistos = vistos
    campos = ['tours_vistos', 'updated_at']
    if acao == 'desligar':
        perfil.tour_guiado = False
        campos.append('tour_guiado')
    perfil.save(update_fields=campos)
    return perfil
