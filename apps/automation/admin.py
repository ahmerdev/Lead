from django.contrib import admin
from .models import Enrollment, InboundEmail, Sequence, SequenceStep, SentEmail, Suppression


class StepInline(admin.TabularInline):
    model = SequenceStep
    extra = 0


@admin.register(Sequence)
class SequenceAdmin(admin.ModelAdmin):
    list_display = ('name', 'service', 'is_active', 'daily_limit', 'workspace')
    inlines = [StepInline]


@admin.register(Enrollment)
class EnrollmentAdmin(admin.ModelAdmin):
    list_display = ('lead', 'sequence', 'status', 'current_step', 'next_send_at', 'failures')
    list_filter = ('status', 'sequence')


admin.site.register(SentEmail)
admin.site.register(Suppression)
admin.site.register(InboundEmail)
