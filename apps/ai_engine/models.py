from django.db import models
from apps.leads.models import Lead

class AIPitch(models.Model):
    STATUS_CHOICES = (
        ('DRAFT', 'Draft'),
        ('APPROVED', 'Approved'),
        ('SENT', 'Sent'),
    )

    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name='ai_pitches')
    subject = models.CharField(max_length=255)
    email_body = models.TextField()
    detected_opportunities_summary = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='DRAFT')
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"AI Pitch for {self.lead.business_name} - {self.subject}"


class LeadInsight(models.Model):
    """What we learned about a lead: enrichment from its website + AI research (which of the 7 services fits)."""
    lead = models.OneToOneField(Lead, on_delete=models.CASCADE, related_name='insight')

    # --- Enrichment (no AI needed) ---
    tech_stack = models.CharField(max_length=255, blank=True)
    has_chat_widget = models.BooleanField(default=False)
    linkedin_url = models.URLField(max_length=500, blank=True)
    facebook_url = models.URLField(max_length=500, blank=True)
    instagram_url = models.URLField(max_length=500, blank=True)
    emails_found = models.JSONField(default=list, blank=True)
    contact_name = models.CharField(max_length=150, blank=True)
    contact_title = models.CharField(max_length=100, blank=True)
    is_generic_email = models.BooleanField(default=False, help_text='info@ / contact@ style address: low reply rates')
    enriched_at = models.DateTimeField(null=True, blank=True)

    # --- Research ---
    summary = models.TextField(blank=True)
    pain_points = models.JSONField(default=list, blank=True)
    fit_services = models.JSONField(default=list, blank=True, help_text='[{"key","label","reason","priority"}]')
    personal_opening = models.TextField(blank=True)
    best_channel = models.CharField(max_length=20, blank=True)
    ai_score = models.IntegerField(default=0)
    provider = models.CharField(max_length=30, blank=True, help_text='anthropic / gemini / heuristic')
    researched_at = models.DateTimeField(null=True, blank=True)

    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Insight for {self.lead.business_name}"

    @property
    def top_service(self):
        return self.fit_services[0] if self.fit_services else None
