from django.contrib import admin

from .models import AgentRun, LeadAgent


@admin.register(LeadAgent)
class LeadAgentAdmin(admin.ModelAdmin):
    list_display = ('name', 'workspace', 'mode', 'city', 'per_run', 'is_active', 'last_run_at', 'total_found')
    list_filter = ('mode', 'is_active')


@admin.register(AgentRun)
class AgentRunAdmin(admin.ModelAdmin):
    list_display = ('agent', 'status', 'started_at', 'scraped', 'saved', 'duplicates', 'skipped')
    list_filter = ('status',)
    readonly_fields = ('log',)
