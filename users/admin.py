from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import CustomUser

class CustomUserAdmin(UserAdmin):
    model = CustomUser
    list_display = ['username', 'email', 'role', 'is_verified', 'is_staff']
    list_filter = UserAdmin.list_filter + ('role', 'is_verified')

    def get_fieldsets(self, request, obj=None):
        return super().get_fieldsets(request, obj) + (
            ('Role Info', {'fields': ('role',)}),
            ('Verification', {'fields': ('is_verified', 'verified_at')}),
        )

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        readonly += ['verified_at']
        return readonly

    add_fieldsets = UserAdmin.add_fieldsets + (
        ('Role Info', {'fields': ('role',)}),
    )

admin.site.register(CustomUser, CustomUserAdmin)
