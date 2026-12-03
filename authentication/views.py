import json
from zoneinfo import ZoneInfo

from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.decorators.http import require_POST
from django.views.generic.edit import CreateView

from .forms import OnboardingForm, RegisterForm
from . import tour
from .models import UserProfile


# O dia da abertura "powered by 2M" é o de Brasília (TIME_ZONE do projeto é UTC).
FUSO_ABERTURA = ZoneInfo('America/Sao_Paulo')


def primeiro_login_do_dia(ultimo_login, agora=None):
    """A abertura "powered by 2M" toca uma vez por dia por usuário: só quando o
    login anterior (`last_login`, lido antes de o login atualizá-lo) foi em outro dia."""
    if ultimo_login is None:
        return True
    agora = agora or timezone.now()
    return ultimo_login.astimezone(FUSO_ABERTURA).date() != agora.astimezone(FUSO_ABERTURA).date()


def _safe_next_url(request):
    next_url = request.POST.get('next') or request.GET.get('next')
    if next_url and url_has_allowed_host_and_scheme(
        url=next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url
    return None


class RegisterView(CreateView):
    form_class = RegisterForm
    template_name = 'authentication/register.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['next'] = self.request.GET.get('next', '')
        return context

    def get_success_url(self):
        next_url = _safe_next_url(self.request)
        onboarding_url = reverse('authentication:onboarding')
        return f'{onboarding_url}?next={next_url}' if next_url else onboarding_url

    def form_valid(self, form):
        response = super().form_valid(form)
        UserProfile.objects.get_or_create(user=self.object)
        login(self.request, self.object)
        return response


class CustomLoginView(LoginView):
    template_name = 'authentication/login.html'
    redirect_authenticated_user = True

    def form_valid(self, form):
        ultimo_login = form.get_user().last_login   # login() abaixo atualiza o campo
        response = super().form_valid(form)
        # No primeiro login do dia, a próxima tela inicial abre com "powered by 2M"
        # (analysis/templatetags/swarm_intro.py).
        if primeiro_login_do_dia(ultimo_login):
            self.request.session['swarm_intro'] = True
        return response


class OnboardingView(View):
    template_name = 'authentication/onboarding.html'

    def get(self, request):
        profile, _ = UserProfile.objects.get_or_create(user=request.user)
        form = OnboardingForm(instance=profile)
        return self._render(request, form)

    def post(self, request):
        profile, _ = UserProfile.objects.get_or_create(user=request.user)
        form = OnboardingForm(request.POST, instance=profile)
        if form.is_valid():
            profile = form.save(commit=False)
            profile.onboarding_completo = True
            profile.save()
            return redirect(_safe_next_url(request) or 'upload_zip_car')

        return self._render(request, form)

    def _render(self, request, form):
        return render(request, self.template_name, {
            'form': form,
            'next': _safe_next_url(request) or '',
            'vinculos_com_empresa': json.dumps(UserProfile.VINCULOS_COM_EMPRESA),
        })


@login_required
@require_POST
def tour_view(request):
    """Guarda o fim do tour guiado de uma tela (ver `tour.py`): `tour` é a
    chave da tela e `acao` é `visto` (concluiu ou fechou) ou `desligar`
    ("Agora não": não abrir mais nenhum tour sozinho)."""
    try:
        tour.registrar(request.user, request.POST.get('tour', ''), request.POST.get('acao', 'visto'))
    except ValueError:
        return HttpResponseBadRequest('Tour inválido.')
    return HttpResponse(status=204)
