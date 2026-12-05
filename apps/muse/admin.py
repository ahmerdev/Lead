from django.contrib import admin
from .models import MuseSearchQuery, MuseSearchRun, MuseDiscoveredLead, MuseIntegrationSettings


@admin.register(MuseSearchQuery)
class MuseSearchQueryAdmin(admin.ModelAdmin):
    list_display = ('name', 'workspace', 'frequency', 'max_results', 'min_score', 'is_active', 'created_at')
    list_filter = ('frequency', 'is_active', 'workspace')
    search_fields = ('name', 'custom_prompt', 'target_locations')


@admin.register(MuseSearchRun)
class MuseSearchRunAdmin(admin.ModelAdmin):
    list_display = ('id', 'query', 'workspace', 'status', 'total_discovered', 'qualified_count', 'hot_leads_count', 'started_at')
    list_filter = ('status', 'workspace')
    search_fields = ('query__name', 'error_message')


@admin.register(MuseDiscoveredLead)
class MuseDiscoveredLeadAdmin(admin.ModelAdmin):
    list_display = ('author_name', 'platform', 'service_category', 'buying_intent', 'lead_score', 'is_qualified', 'is_hot', 'status', 'created_at')
    list_filter = ('platform', 'service_category', 'buying_intent', 'urgency', 'is_qualified', 'is_hot', 'status', 'review_status')
    search_fields = ('author_name', 'requirement_text', 'post_url', 'contact_email')


@admin.register(MuseIntegrationSettings)
class MuseIntegrationSettingsAdmin(admin.ModelAdmin):
    list_display = ('workspace', 'provider_mode', 'last_status', 'last_checked_at')
    list_filter = ('provider_mode', 'last_status')
