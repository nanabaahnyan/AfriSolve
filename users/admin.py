from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import CustomUser, GhanaCardAccessLog

class CustomUserAdmin(UserAdmin):
    model = CustomUser
    list_display = ['username', 'email', 'role', 'verification_status', 'is_staff']
    list_filter = UserAdmin.list_filter + ('role', 'verification_status')

    def get_fieldsets(self, request, obj=None):
        fieldsets = super().get_fieldsets(request, obj) + (
            ('Role Info', {'fields': ('role',)}),
            ('Verification Status', {'fields': ('verification_status', 'verification_rejection_reason', 'verified_at', 'verified_by')}),
        )
        # NFR-05: unencrypted Ghana Card data is restricted to superadmins only.
        if request.user.is_superuser:
            fieldsets += (
                ('Ghana Card (restricted)', {'fields': ('ghana_card_number', 'ghana_card_front', 'ghana_card_back')}),
            )
        return fieldsets

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        readonly += ['verified_at', 'verified_by']
        return readonly

    add_fieldsets = UserAdmin.add_fieldsets + (
        ('Role Info', {'fields': ('role',)}),
    )

admin.site.register(CustomUser, CustomUserAdmin)


@admin.register(GhanaCardAccessLog)
class GhanaCardAccessLogAdmin(admin.ModelAdmin):
    list_display = ('id', 'accessed_user', 'accessed_by', 'created_at')
    list_filter = ('created_at',)
    search_fields = ('accessed_user__username', 'accessed_by__username')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
