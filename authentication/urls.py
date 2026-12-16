from django.contrib.auth.views import LogoutView
from django.urls import path

from . import views

app_name = 'authentication'

urlpatterns = [
    path('cadastro/', views.RegisterView.as_view(), name='register'),
    path('entrar/', views.CustomLoginView.as_view(), name='login'),
    path('google/', views.google_login_view, name='google_login'),
    path('google/retorno/', views.google_retorno_view, name='google_retorno'),
    # Ao sair, volta para a apresentação pública (`/` sem login).
    path('sair/', LogoutView.as_view(next_page='upload_zip_car'), name='logout'),
    path('onboarding/', views.OnboardingView.as_view(), name='onboarding'),
    path('tour/', views.tour_view, name='tour'),
    path('suporte/', views.suporte_view, name='suporte'),
    path('suporte/conversas/', views.suporte_conversas_view, name='suporte_conversas'),
    path('suporte/conversas/<int:pk>/', views.suporte_conversa_view, name='suporte_conversa'),
    path('suporte/nao-lidas/', views.suporte_nao_lidas_view, name='suporte_nao_lidas'),
    path('suporte/arquivos/<int:pk>/', views.suporte_arquivo_view, name='suporte_arquivo'),
]
