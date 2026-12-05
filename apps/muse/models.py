from django.db import models
from django.utils import timezone
from apps.accounts.models import Workspace
from apps.accounts.crypto import encrypt, decrypt
from apps.leads.models import Lead


class MuseSearchQuery(models.Model):
    """A configured research search targeting client requirements across platforms."""
    FREQUENCY_CHOICES = (
        ('MANUAL', 'Manual (Run on Demand)'),
        ('DAILY', 'Daily Automated Run'),
        ('WEEKLY', 'Weekly Automated Run'),
    )

    DATE_RANGE_CHOICES = (
        ('24h', 'Past 24 Hours'),
        ('7d', 'Past 7 Days'),
        ('30d', 'Past 30 Days'),
        ('all', 'Any Time'),
    )

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='muse_queries')
    name = models.CharField(max_length=200, help_text="e.g. Django & ERP Clients, Web Design Leads")
    custom_prompt = models.TextField(
        blank=True,
        help_text="Custom research instruction or refinement prompt for Muse AI"
    )
    service_categories = models.JSONField(
        default=list,
        help_text="List of service categories to search for"
    )
    platforms = models.JSONField(
        default=list,
        help_text="Platforms to search: Google, LinkedIn, Facebook, Instagram, Reddit, X"
    )
    target_locations = models.CharField(max_length=300, default='Worldwide', help_text="Target countries or cities")
    target_industries = models.CharField(max_length=300, default='Any Industry', blank=True)
    date_range = models.CharField(max_length=20, choices=DATE_RANGE_CHOICES, default='30d')
    frequency = models.CharField(max_length=20, choices=FREQUENCY_CHOICES, default='MANUAL')
    max_results = models.PositiveIntegerField(default=15, help_text="Maximum leads to discover per run (1-100)")
    min_score = models.PositiveSmallIntegerField(default=50, help_text="Minimum qualification score required (0-100)")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.name} ({self.workspace.name})"

    @property
    def latest_run(self):
        return self.runs.first()

    @property
    def is_running(self):
        # dashboard_view pre-computes this for every query (one DB hit instead of one per row)
        if hasattr(self, '_is_running'):
            return self._is_running
        return self.runs.filter(status='RUNNING').exists()

    @is_running.setter
    def is_running(self, value):
        self._is_running = bool(value)


class MuseSearchRun(models.Model):
    """An execution run of a Muse Search Query."""
    STATUS_CHOICES = (
        ('PENDING', 'Pending'),
        ('RUNNING', 'Running'),
        ('COMPLETED', 'Completed'),
        ('FAILED', 'Failed'),
        ('CANCELLED', 'Cancelled'),
    )

    query = models.ForeignKey(MuseSearchQuery, on_delete=models.CASCADE, related_name='runs')
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='muse_runs')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING', db_index=True)
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    total_discovered = models.PositiveIntegerField(default=0)
    qualified_count = models.PositiveIntegerField(default=0)
    hot_leads_count = models.PositiveIntegerField(default=0)
    rejected_count = models.PositiveIntegerField(default=0)

    error_message = models.TextField(blank=True)
    logs = models.TextField(blank=True)

    platform_breakdown = models.JSONField(default=dict, blank=True)
    category_breakdown = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['-started_at']

    def __str__(self):
        return f"{self.query.name} Run #{self.pk} ({self.status})"

    def add_log(self, message: str, save: bool = True):
        stamp = timezone.now().strftime('%H:%M:%S')
        line = f"[{stamp}] {message}\n"
        self.logs = ((self.logs or '') + line)[-30000:]
        if save:
            self.save(update_fields=['logs'])

    @property
    def duration_seconds(self) -> int:
        end = self.finished_at or timezone.now()
        return max(0, int((end - self.started_at).total_seconds()))


class MuseDiscoveredLead(models.Model):
    """A lead discovered and extracted through Muse AI research."""
    BUYING_INTENT_CHOICES = (
        ('Low', 'Low'),
        ('Medium', 'Medium'),
        ('High', 'High'),
    )

    URGENCY_CHOICES = (
        ('Low', 'Low'),
        ('Medium', 'Medium'),
        ('High', 'High'),
    )

    STATUS_CHOICES = (
        ('NEW', 'New'),
        ('QUALIFIED', 'Qualified'),
        ('CONTACTED', 'Contacted'),
        ('REPLIED', 'Replied'),
        ('CONVERTED', 'Converted'),
        ('REJECTED', 'Rejected'),
    )

    REVIEW_CHOICES = (
        ('PENDING', 'Pending Review'),
        ('APPROVED', 'Approved'),
        ('REJECTED', 'Rejected'),
    )

    run = models.ForeignKey(MuseSearchRun, on_delete=models.CASCADE, related_name='discovered_leads')
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='muse_leads')

    author_name = models.CharField(max_length=255, blank=True)
    platform = models.CharField(max_length=50, db_index=True)
    post_url = models.URLField(max_length=1000)
    external_post_id = models.CharField(max_length=255, db_index=True)
    canonical_url = models.URLField(max_length=1000, blank=True, db_index=True)

    requirement_text = models.TextField()
    service_category = models.CharField(max_length=100, db_index=True)
    project_description = models.TextField(blank=True)
    country = models.CharField(max_length=100, blank=True)
    location = models.CharField(max_length=200, blank=True)

    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=100, blank=True)
    post_date = models.DateTimeField(null=True, blank=True)

    buying_intent = models.CharField(max_length=20, choices=BUYING_INTENT_CHOICES, default='Medium')
    urgency = models.CharField(max_length=20, choices=URGENCY_CHOICES, default='Medium')
    budget_signal = models.CharField(max_length=150, blank=True, help_text="Explicit budget stated in post; never invented")

    ai_summary = models.TextField(blank=True)
    ai_qualification_reason = models.TextField(blank=True)
    recommended_service = models.CharField(max_length=150, blank=True)
    suggested_outreach = models.TextField(blank=True, help_text="Personalized email pitch")
    suggested_outreach_linkedin = models.TextField(blank=True, help_text="Personalized LinkedIn / DM pitch")
    suggested_inquiry_message = models.TextField(blank=True, help_text="Personalized web contact form message")

    lead_score = models.PositiveSmallIntegerField(default=0, db_index=True)
    is_qualified = models.BooleanField(default=True, db_index=True)
    is_hot = models.BooleanField(default=False, db_index=True)

    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='NEW', db_index=True)
    review_status = models.CharField(max_length=20, choices=REVIEW_CHOICES, default='PENDING', db_index=True)

    # Link to existing Lead directory
    saved_lead = models.ForeignKey(Lead, null=True, blank=True, on_delete=models.SET_NULL, related_name='muse_discovery')

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-lead_score', '-created_at']
        unique_together = ('workspace', 'platform', 'external_post_id')

    def __str__(self):
        return f"[{self.platform}] {self.author_name or 'Lead'} - {self.service_category} ({self.lead_score})"

    @property
    def display_name(self):
        return self.author_name or f"Discovered on {self.platform}"


class MuseIntegrationSettings(models.Model):
    """Per-workspace configuration and authentication status for Muse."""
    PROVIDER_CHOICES = (
        ('OFFICIAL_API', 'Official Meta Model API (api.meta.ai/v1)'),
        ('BROWSER_SESSION', 'Authorized Browser Session (Dedicated Profile)'),
        ('MCP', 'Model Context Protocol (MCP Bridge)'),
        ('HYBRID', 'Auto / Hybrid (API + Authorized Browser Fallback)'),
    )

    STATUS_CHOICES = (
        ('CONNECTED', 'Connected & Active'),
        ('NOT_CONFIGURED', 'Not Configured / Setup Required'),
        ('AUTH_REQUIRED', 'Browser Authorization Required'),
        ('AUTH_FAILED', 'Authentication Failed'),
        ('RATE_LIMITED', 'Rate Limited'),
        ('BLOCKED', 'Access Blocked / Verification Required'),
    )

    workspace = models.OneToOneField(Workspace, on_delete=models.CASCADE, related_name='muse_settings')
    provider_mode = models.CharField(max_length=30, choices=PROVIDER_CHOICES, default='HYBRID')
    api_endpoint = models.CharField(max_length=255, default='https://api.meta.ai/v1', blank=True)
    api_key_enc = models.TextField(blank=True, help_text="Encrypted Meta/Muse API key")
    browser_profile_dir = models.CharField(
        max_length=300,
        blank=True,
        help_text="Path to dedicated authorized browser profile"
    )
    last_status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='NOT_CONFIGURED')
    last_checked_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Muse Settings for {self.workspace.name} ({self.last_status})"

    @property
    def api_key(self) -> str:
        return decrypt(self.api_key_enc)

    @api_key.setter
    def api_key(self, raw_value: str):
        self.api_key_enc = encrypt(raw_value)
