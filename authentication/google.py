"""Entrar e criar conta com o Google (OAuth 2.0 / OpenID Connect).

Fluxo de código de autorização, sem biblioteca extra (só `requests`):

1. `/auth/google/` guarda um `state` aleatório e o `next` na sessão e manda
   para a tela de consentimento do Google.
2. O Google volta em `/auth/google/retorno/` com `code` e `state`. O código é
   trocado pelo token no servidor e o token busca o perfil (e-mail, nome).
3. A conta é achada pelo e-mail (só e-mail verificado pelo Google). Sem conta
   com esse e-mail, cria uma nova, sem senha, e segue para o questionário
   inicial (onboarding) como no cadastro normal.

Não precisa de migração: o vínculo é o e-mail do `User`.

Configuração (.env): GOOGLE_OAUTH_CLIENT_ID e GOOGLE_OAUTH_CLIENT_SECRET, de um
cliente OAuth do tipo "Aplicativo da Web" no Google Cloud. URIs de
redirecionamento autorizados: https://<domínio>/auth/google/retorno/ (e
http://127.0.0.1:8010/auth/google/retorno/ para rodar local). Sem as duas
variáveis o botão some das telas.
"""
import re
import secrets
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.urls import reverse

AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN_URL = 'https://oauth2.googleapis.com/token'
USERINFO_URL = 'https://openidconnect.googleapis.com/v1/userinfo'
TIMEOUT = 10

SESSAO_STATE = 'google_oauth_state'
SESSAO_NEXT = 'google_oauth_next'


class ErroGoogle(Exception):
    """Falha que vira mensagem na tela de login (o texto já é para o usuário)."""


def configurado():
    return bool(settings.GOOGLE_OAUTH_CLIENT_ID and settings.GOOGLE_OAUTH_CLIENT_SECRET)


def redirect_uri(request):
    """Endereço de retorno. Atrás do nginx o esquema vem do X-Forwarded-Proto
    (SECURE_PROXY_SSL_HEADER); GOOGLE_OAUTH_REDIRECT_URI fixa um, se preciso."""
    fixo = settings.GOOGLE_OAUTH_REDIRECT_URI
    return fixo or request.build_absolute_uri(reverse('authentication:google_retorno'))


def url_autorizacao(request, next_url=None):
    """Guarda `state` e `next` na sessão e devolve o endereço do Google."""
    state = secrets.token_urlsafe(32)
    request.session[SESSAO_STATE] = state
    request.session[SESSAO_NEXT] = next_url or ''
    params = {
        'client_id': settings.GOOGLE_OAUTH_CLIENT_ID,
        'redirect_uri': redirect_uri(request),
        'response_type': 'code',
        'scope': 'openid email profile',
        'state': state,
        # Sempre deixa escolher a conta: quem tem várias contas Google não
        # entra direto na errada.
        'prompt': 'select_account',
    }
    return f'{AUTH_URL}?{urlencode(params)}'


def conferir_state(request, state):
    """O `state` volta igual ao guardado (protege contra CSRF no retorno).
    Vale uma vez só: sai da sessão aqui. Devolve o `next` guardado."""
    esperado = request.session.pop(SESSAO_STATE, None)
    next_url = request.session.pop(SESSAO_NEXT, '') or None
    if not esperado or not state or not secrets.compare_digest(esperado, state):
        raise ErroGoogle('O login com o Google expirou. Tente de novo.')
    return next_url


def perfil_do_codigo(request, code):
    """Troca o código pelo token e devolve o perfil do Google
    (`email`, `email_verified`, `name`, `given_name`, `family_name`...)."""
    try:
        token = requests.post(TOKEN_URL, data={
            'code': code,
            'client_id': settings.GOOGLE_OAUTH_CLIENT_ID,
            'client_secret': settings.GOOGLE_OAUTH_CLIENT_SECRET,
            'redirect_uri': redirect_uri(request),
            'grant_type': 'authorization_code',
        }, timeout=TIMEOUT)
        if token.status_code != 200:
            raise ErroGoogle('O Google não confirmou o login. Tente de novo.')
        access_token = token.json().get('access_token')
        if not access_token:
            raise ErroGoogle('O Google não confirmou o login. Tente de novo.')

        resposta = requests.get(
            USERINFO_URL,
            headers={'Authorization': f'Bearer {access_token}'},
            timeout=TIMEOUT,
        )
        if resposta.status_code != 200:
            raise ErroGoogle('Não foi possível ler a sua conta do Google. Tente de novo.')
        return resposta.json()
    except (requests.RequestException, ValueError):
        raise ErroGoogle('Não foi possível falar com o Google agora. Tente de novo em instantes.')


def email_verificado(perfil):
    """E-mail do perfil, em minúsculas, só se o Google o verificou."""
    email = (perfil.get('email') or '').strip().lower()
    verificado = perfil.get('email_verified') in (True, 'true', 'True')
    if not email or not verificado:
        raise ErroGoogle('A sua conta do Google não tem um e-mail verificado.')
    return email


def username_livre(email, existe):
    """Usuário novo = o próprio e-mail (cabe nos caracteres que o Django aceita).
    Se já existir, acrescenta um número. `existe(nome)` diz se está em uso."""
    base = re.sub(r'[^\w.@+-]', '', email)[:140] or 'usuario'
    nome, n = base, 1
    while existe(nome):
        n += 1
        nome = f'{base}{n}'
    return nome


def usuario_do_perfil(perfil):
    """Conta com o e-mail do Google, ou uma nova. Devolve (user, criado)."""
    User = get_user_model()
    email = email_verificado(perfil)

    contas = list(User.objects.filter(email__iexact=email)[:2])
    if len(contas) > 1:
        raise ErroGoogle(
            'Há mais de uma conta com este e-mail. Entre com usuário e senha '
            'ou fale com o suporte.'
        )
    if contas:
        user = contas[0]
        if not user.is_active:
            raise ErroGoogle('Esta conta está desativada.')
        return user, False

    with transaction.atomic():
        user = User(
            username=username_livre(email, lambda nome: User.objects.filter(username__iexact=nome).exists()),
            email=email,
            first_name=(perfil.get('given_name') or '')[:150],
            last_name=(perfil.get('family_name') or '')[:150],
        )
        user.set_unusable_password()
        user.save()
    return user, True


def nome_completo(perfil):
    """Nome para já vir preenchido no questionário inicial."""
    return ' '.join((perfil.get('name') or '').split())[:150]
