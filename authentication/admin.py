from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User

from .models import UserProfile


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
