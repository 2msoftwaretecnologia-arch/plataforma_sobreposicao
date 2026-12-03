import json
from zoneinfo import ZoneInfo

from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.db.models import Count
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseNotAllowed, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.decorators.http import require_GET, require_POST
from django.views.generic.edit import CreateView

from .forms import OnboardingForm, RegisterForm
from . import crm_2m, suporte, tour
from .models import ConversaSuporte, MensagemSuporte, UserProfile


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



# ---------------------------------------------------------------------------
# Botão flutuante de suporte (ver suporte.py): os chamados vão para o portal da 2M
# ---------------------------------------------------------------------------

def _conversas_do_usuario(user):
    return ConversaSuporte.objects.filter(user_id=user.pk)


@login_required
@require_POST
def suporte_view(request):
    """Abre um chamado pelo botão de suporte."""
    if suporte.excedeu_limite(request.user):
        return JsonResponse(
            {'erro': 'Você já enviou várias mensagens na última hora. Tente de novo mais tarde.'},
            status=429,
        )
    try:
        conversa = suporte.abrir(
            request.user,
            request.POST.get('tipo'),
            request.POST.get('mensagem'),
            request.POST.get('pagina'),
            request.META.get('HTTP_USER_AGENT', ''),
        )
    except ValueError as erro:
        return JsonResponse({'erro': str(erro)}, status=400)
    return JsonResponse({'conversa': suporte.conversa_json(conversa)}, status=201)


@login_required
@require_GET
def suporte_conversas_view(request):
    """Chamados do usuário, do mais recente, com as mensagens não lidas da equipe."""
    suporte.sincronizar_se_parado()
    conversas = list(_conversas_do_usuario(request.user)[:30])
    ultimas, nao_lidas = {}, {}
    # A última mensagem de cada um (a lista do botão mostra o começo dela).
    for m in MensagemSuporte.objects.filter(conversa__in=conversas).order_by('criada_em', 'pk'):
        ultimas[m.conversa_id] = m
    for conversa_id, n in (MensagemSuporte.objects.filter(conversa__in=conversas, da_equipe=True, lida=False)
                           .values_list('conversa_id').annotate(n=Count('id')).order_by()):
        nao_lidas[conversa_id] = n
    return JsonResponse({
        'conversas': [suporte.conversa_json(c, ultimas.get(c.pk), nao_lidas.get(c.pk, 0)) for c in conversas],
        'nao_lidas': sum(nao_lidas.values()),
    })


@login_required
@require_GET
def suporte_nao_lidas_view(request):
    """Só o número do botão (consultado de tempos em tempos)."""
    suporte.sincronizar_se_parado()
    return JsonResponse({'nao_lidas': suporte.nao_lidas(request.user)})


@login_required
def suporte_conversa_view(request, pk):
    """GET: o chamado com as mensagens (marca as da equipe como lidas). POST: o usuário responde."""
    conversa = get_object_or_404(_conversas_do_usuario(request.user), pk=pk)
    if request.method == 'POST':
        if suporte.excedeu_limite(request.user):
            return JsonResponse({'erro': 'Você já enviou várias mensagens na última hora. Tente mais tarde.'},
                                status=429)
        try:
            suporte.responder(conversa, request.POST.get('mensagem'))
        except ValueError as erro:
            return JsonResponse({'erro': str(erro)}, status=400)
        conversa.refresh_from_db()
    elif request.method != 'GET':
        return HttpResponseNotAllowed(['GET', 'POST'])
    mensagens = list(conversa.mensagens.all())
    conversa.mensagens.filter(da_equipe=True, lida=False).update(lida=True)
    return JsonResponse({
        'conversa': suporte.conversa_json(conversa),
        'mensagens': [suporte.mensagem_json(m) for m in mensagens],
        'nao_lidas': suporte.nao_lidas(request.user),
    }, status=201 if request.method == 'POST' else 200)


@login_required
@require_GET
def suporte_arquivo_view(request, pk):
    """Arquivo que a equipe mandou num chamado do usuário (buscado no portal 2M na hora)."""
    mensagem = get_object_or_404(
        MensagemSuporte.objects.filter(conversa__user_id=request.user.pk, da_equipe=True, crm_id__isnull=False)
        .exclude(arquivo_nome=''), pk=pk)
    try:
        conteudo, tipo, disposicao = crm_2m.baixar_arquivo(mensagem.crm_id)
    except crm_2m.ErroCRM as erro:
        return HttpResponse(f'Não foi possível baixar o arquivo agora: {erro}', status=502,
                            content_type='text/plain; charset=utf-8')
    resposta = HttpResponse(conteudo, content_type=tipo)
    resposta['Content-Disposition'] = disposicao
    resposta['X-Content-Type-Options'] = 'nosniff'
    return resposta
