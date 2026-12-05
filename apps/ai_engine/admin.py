from django.contrib import admin
from .models import AIPitch, LeadInsight

@admin.register(AIPitch)
class AIPitchAdmin(admin.ModelAdmin):
    list_display = ('lead', 'subject', 'status', 'created_at')
    list_filter = ('status',)


@admin.register(LeadInsight)
class LeadInsightAdmin(admin.ModelAdmin):
    list_display = ('lead', 'ai_score', 'provider', 'tech_stack', 'is_generic_email', 'researched_at')
    list_filter = ('provider', 'is_generic_email')
    search_fields = ('lead__business_name',)
