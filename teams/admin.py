from django.contrib import admin
from .models import Team, TeamMembership, TeamInvitation


@admin.register(Team)
class TeamAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'leader', 'status', 'created_at')
    list_filter = ('status',)
    search_fields = ('name', 'leader__username')


@admin.register(TeamMembership)
class TeamMembershipAdmin(admin.ModelAdmin):
    list_display = ('id', 'team', 'developer', 'role', 'joined_at')
    list_filter = ('role',)
    search_fields = ('team__name', 'developer__username')


@admin.register(TeamInvitation)
class TeamInvitationAdmin(admin.ModelAdmin):
    list_display = ('id', 'team', 'invitee', 'invited_by', 'status', 'invited_at', 'expires_at')
    list_filter = ('status',)
    search_fields = ('team__name', 'invitee__username')
