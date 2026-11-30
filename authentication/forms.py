import re

from django import forms
from django.contrib.auth.forms import UserCreationForm

from . import municipios
from .models import UserProfile


class RegisterForm(UserCreationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault('autocomplete', 'off')
        self.fields['username'].widget.attrs['autofocus'] = True
        self.fields['username'].help_text = None
        self.fields['password1'].help_text = 'Mínimo de 8 caracteres. Não pode ser inteiramente numérica.'
        self.fields['password2'].help_text = None


def normalizar_whatsapp(valor):
    """Aceita o número com ou sem DDI, espaços, traços e parênteses.
    Devolve "(63) 99999-9999" (celular) ou "(63) 3333-3333" (fixo), ou
    levanta ValidationError. Vazio continua vazio (o campo é opcional)."""
    digitos = re.sub(r'\D', '', valor or '')
    if not digitos:
        return ''
    if len(digitos) in (12, 13) and digitos.startswith('55'):
        digitos = digitos[2:]
    if len(digitos) not in (10, 11) or digitos[0] == '0':
        raise forms.ValidationError('Informe o número com DDD, por exemplo (63) 99999-9999.')
    ddd, numero = digitos[:2], digitos[2:]
    return f'({ddd}) {numero[:-4]}-{numero[-4:]}'


class OnboardingForm(forms.ModelForm):
    OBRIGATORIOS = ('nome', 'municipio', 'profissao', 'vinculo', 'objetivos')

    # Cartões da tela: ícone (símbolo do onboarding.html) e, quando houver,
    # título curto e dica. Sem título, o cartão usa o rótulo da escolha.
    CARTOES = {
        'vinculo': {
            'autonomo': ('ob-user', '', ''),
            'empresa': ('ob-building', '', ''),
            'orgao_publico': ('ob-landmark', '', ''),
            'banco_cooperativa': ('ob-coins', '', ''),
            'estudante': ('ob-cap', '', ''),
        },
        'objetivos': {
            'due_diligence': ('ob-search-doc', 'Compra e venda', 'Due diligence do imóvel'),
            'regularizacao_ambiental': ('ob-leaf', 'Regularização ambiental', 'CAR e PRA'),
            'credito_rural': ('ob-coins', 'Crédito rural', 'Análise para financiamento'),
            'licenciamento': ('i-doc', 'Licenciamento', 'Licenças ambientais'),
            'georreferenciamento': ('ob-target', 'Georreferenciamento', 'SIGEF e limites do imóvel'),
            'estudar': ('ob-book', 'Estudo e pesquisa', 'Aprender e pesquisar'),
            'outro': ('ob-plus', 'Outro objetivo', 'Conte pra gente qual'),
        },
    }

    objetivos = forms.MultipleChoiceField(
        choices=UserProfile.OBJETIVO_CHOICES,
        widget=forms.CheckboxSelectMultiple,
        error_messages={'required': 'Marque pelo menos um objetivo.'},
    )
    # Estado não é guardado: sai do código IBGE do município. Serve para
    # filtrar o select de municípios (só os do estado escolhido).
    uf = forms.ChoiceField(
        label='Estado',
        error_messages={'required': 'Escolha o estado.'},
    )
    municipio = forms.ChoiceField(
        error_messages={'required': 'Escolha o município onde você atua.'},
    )

    class Meta:
        model = UserProfile
        fields = (
            'nome', 'whatsapp', 'municipio',
            'profissao', 'profissao_outro', 'vinculo', 'empresa', 'volume_mensal',
            'objetivos', 'objetivo_outro', 'origem', 'origem_outro',
            'aceita_contato',
        )
        widgets = {
            'whatsapp': forms.TextInput(attrs={
                'type': 'tel', 'inputmode': 'tel', 'autocomplete': 'tel-national',
                'placeholder': '(63) 99999-9999',
            }),
            'nome': forms.TextInput(attrs={'autocomplete': 'name', 'autofocus': True}),
            'profissao': forms.Select,
            'vinculo': forms.RadioSelect,
            'volume_mensal': forms.RadioSelect,
            'origem': forms.RadioSelect,
        }
        error_messages = {
            'nome': {'required': 'Conte pra gente como você se chama.'},
            'profissao': {'required': 'Escolha a sua profissão.'},
            'vinculo': {'required': 'Escolha como você trabalha.'},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['uf'].choices = [('', 'Selecione')] + municipios.estados()
        uf = self._uf_atual()
        self.initial.setdefault('uf', uf)
        # Valida contra o Brasil inteiro, mas o select mostra só o estado atual
        # (o JS troca a lista quando o estado muda).
        self.fields['municipio'].choices = [('', 'Selecione o município')] + municipios.todos()
        self.fields['municipio'].widget.choices = [('', 'Selecione o município')] + municipios.municipios_da_uf(uf)
        for nome in self.OBRIGATORIOS:
            self.fields[nome].required = True
        # Choices dos selects: troca o "---------" do Django por um texto.
        self.fields['profissao'].choices = [('', 'Selecione a profissão')] + UserProfile.PROFISSAO_CHOICES
        # O RadioSelect de um campo com blank=True traz uma opção vazia
        # ("---------"): nas pílulas, não marcar nada já é "não informar".
        self.fields['volume_mensal'].choices = UserProfile.VOLUME_CHOICES
        self.fields['origem'].choices = UserProfile.ORIGEM_CHOICES
        self.fields['vinculo'].choices = UserProfile.VINCULO_CHOICES
        # Respostas do questionário antigo não são opções: não voltam marcadas.
        if self.instance.objetivos:
            validos = dict(UserProfile.OBJETIVO_CHOICES)
            self.initial['objetivos'] = [o for o in self.instance.objetivos if o in validos]

    def _uf_atual(self):
        """Estado enviado, ou o do município já salvo, ou o padrão (TO)."""
        validas = dict(municipios.estados())
        if self.is_bound:
            uf = self.data.get(self.add_prefix('uf'), '')
            if uf in validas:
                return uf
        return municipios.uf_de(self.instance.municipio) or municipios.UF_PADRAO

    def _cartoes(self, campo):
        cartoes = self.CARTOES[campo]
        opcoes = []
        for widget in self[campo]:
            icone, titulo, dica = cartoes.get(str(widget.data['value']), ('ob-plus', '', ''))
            opcoes.append({'widget': widget, 'icone': icone,
                           'titulo': titulo or widget.choice_label, 'dica': dica})
        return opcoes

    @property
    def cartoes_vinculo(self):
        return self._cartoes('vinculo')

    @property
    def cartoes_objetivos(self):
        return self._cartoes('objetivos')

    def clean_nome(self):
        return ' '.join(self.cleaned_data.get('nome', '').split())

    def clean_whatsapp(self):
        return normalizar_whatsapp(self.cleaned_data.get('whatsapp', ''))

    def clean(self):
        cleaned_data = super().clean()
        p = UserProfile

        def outro(campo, valor_outro, campo_texto, mensagem):
            texto = (cleaned_data.get(campo_texto) or '').strip()
            if valor_outro and not texto:
                self.add_error(campo_texto, mensagem)
            cleaned_data[campo_texto] = texto if valor_outro else ''

        outro('objetivos', p.OBJETIVO_OUTRO in (cleaned_data.get('objetivos') or []),
              'objetivo_outro', 'Conte pra gente qual é o seu objetivo.')
        outro('profissao', cleaned_data.get('profissao') == p.PROFISSAO_OUTRO,
              'profissao_outro', 'Conte pra gente qual é a sua profissão.')
        outro('origem', cleaned_data.get('origem') == p.ORIGEM_OUTRO,
              'origem_outro', 'Conte pra gente como conheceu a plataforma.')

        municipio, uf = cleaned_data.get('municipio'), cleaned_data.get('uf')
        if municipio and uf and municipios.uf_de(municipio) != uf:
            self.add_error('municipio', 'Esse município não é do estado escolhido.')

        if cleaned_data.get('vinculo') not in p.VINCULOS_COM_EMPRESA:
            cleaned_data['empresa'] = ''
        else:
            cleaned_data['empresa'] = (cleaned_data.get('empresa') or '').strip()

        return cleaned_data
