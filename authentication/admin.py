from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User

from .models import ConversaSuporte, MensagemSuporte, SincroniaSuporte, UserProfile


class UserProfileInline(admin.StackedInline):
    model = UserProfile
    can_delete = False
    verbose_name_plural = 'Perfil'


class CustomUserAdmin(UserAdmin):
    inlines = (UserProfileInline,)
    list_display = UserAdmin.list_display + ('get_nome', 'get_whatsapp', 'get_municipio', 'get_profissao', 'get_objetivo')
    list_select_related = ('profile',)

    def _perfil(self, obj):
        return getattr(obj, 'profile', None)

    def get_nome(self, obj):
        return self._perfil(obj) and obj.profile.nome
    get_nome.short_description = 'Nome'

    def get_whatsapp(self, obj):
        return self._perfil(obj) and obj.profile.whatsapp
    get_whatsapp.short_description = 'WhatsApp'

    def get_municipio(self, obj):
        return self._perfil(obj) and obj.profile.municipio_exibicao()
    get_municipio.short_description = 'Município'

    def get_objetivo(self, obj):
        return self._perfil(obj) and obj.profile.objetivo_exibicao()
    get_objetivo.short_description = 'Objetivos'

    def get_profissao(self, obj):
        return self._perfil(obj) and obj.profile.profissao_exibicao()
    get_profissao.short_description = 'Profissão'


admin.site.unregister(User)
admin.site.register(User, CustomUserAdmin)



class MensagemSuporteInline(admin.TabularInline):
    model = MensagemSuporte
    extra = 0
    can_delete = False
    fields = ('criada_em', 'da_equipe', 'autor', 'texto', 'arquivo_nome', 'crm_id', 'lida')
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(ConversaSuporte)
class ConversaSuporteAdmin(admin.ModelAdmin):
    """Cópia dos chamados do botão de suporte. A equipe responde no portal do cliente da 2M."""
    list_display = ('criada_em', 'protocolo', 'tipo', 'situacao', 'user', 'pagina', 'erro')
    list_filter = ('tipo', 'fase', 'criada_em')
    search_fields = ('protocolo', 'mensagens__texto', 'user__username', 'user__email', 'user__profile__nome')
    list_select_related = ('user',)
    readonly_fields = ('user', 'tipo', 'pagina', 'navegador', 'crm_id', 'protocolo', 'fase', 'rotulo',
                       'tentativas', 'erro', 'criada_em', 'atualizada_em')
    inlines = (MensagemSuporteInline,)
    actions = ('reenviar',)

    @admin.action(description='Reenviar ao portal 2M agora')
    def reenviar(self, request, queryset):
        from . import suporte
        enviados = sum(1 for conversa in queryset if suporte.enviar_conversa(conversa))
        self.message_user(request, f'{enviados} de {queryset.count()} chamado(s) sem pendência no portal 2M.')


@admin.register(SincroniaSuporte)
class SincroniaSuporteAdmin(admin.ModelAdmin):
    list_display = ('ultima_em', 'mensagens_depois', 'eventos_depois', 'erro')
    readonly_fields = ('ultima_em', 'erro')
