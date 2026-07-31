from django.contrib import admin
from .models import Problem, Application, ProgressUpdate, Message, Escrow, EscrowTransaction, Milestone

@admin.register(Problem)
class ProblemAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'category', 'status', 'poster', 'assigned_developer', 'created_at')
    list_filter = ('status', 'category')
    search_fields = ('title', 'description', 'poster__username', 'assigned_developer__username')

@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = ('id', 'problem', 'developer', 'status', 'created_at')
    list_filter = ('status',)
    search_fields = ('problem__title', 'developer__username')

@admin.register(ProgressUpdate)
class ProgressUpdateAdmin(admin.ModelAdmin):
    list_display = ('id', 'problem', 'developer', 'percentage', 'created_at')
    list_filter = ('percentage',)
    search_fields = ('problem__title', 'developer__username')

@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ('id', 'problem', 'sender', 'content_snippet', 'created_at')
    search_fields = ('content', 'problem__title', 'sender__username')

    def content_snippet(self, obj):
        return obj.content[:50]
    content_snippet.short_description = 'Content'

@admin.register(Escrow)
class EscrowAdmin(admin.ModelAdmin):
    list_display = ('id', 'problem', 'agreed_cost', 'funding_percent_choice', 'amount_funded', 'amount_released', 'status', 'created_at')
    list_filter = ('status', 'funding_percent_choice')
    search_fields = ('problem__title', 'proposed_by__username')

@admin.register(EscrowTransaction)
class EscrowTransactionAdmin(admin.ModelAdmin):
    list_display = ('id', 'escrow', 'type', 'amount', 'status', 'paystack_reference', 'created_at')
    list_filter = ('type', 'status')
    search_fields = ('escrow__problem__title', 'paystack_reference')

@admin.register(Milestone)
class MilestoneAdmin(admin.ModelAdmin):
    list_display = ('id', 'problem', 'title', 'percentage_weight', 'status', 'github_sync_status')
    list_filter = ('status', 'github_sync_status')
    search_fields = ('problem__title', 'title')
