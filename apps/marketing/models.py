"""Email Marketing: one message to many leads (a broadcast), with unsubscribe, throttling and click tracking.

Sequences (apps.automation) = a personal multi-step conversation with ONE lead.
Campaigns (here)           = the same announcement / offer sent once to a whole audience.
"""
import uuid

from django.conf import settings
from django.db import models

from apps.accounts.models import Workspace
from apps.leads.models import Lead


def _split(value):
    return [v.strip() for v in (value or '').split(',') if v.strip()]


class EmailCampaign(models.Model):
    STATUS_CHOICES = (
        ('DRAFT', 'Draft'), ('APPROVED', 'Approved - ready to start'), ('SENDING', 'Sending'), ('PAUSED', 'Paused'), ('DONE', 'Finished'),
    )
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='email_campaigns')
    name = models.CharField(max_length=150)
    subject = models.CharField(max_length=200, help_text='Placeholders work here too, e.g. A website idea for {{business_name}}')
    body = models.TextField(help_text='Plain text. Placeholders: {{first_name}} {{business_name}} {{city}} {{industry}} {{website_link}} (your website) {{sender_name}}')

    # Audience (a snapshot is taken when you press Start)
    countries = models.CharField(max_length=300, blank=True, help_text='Comma separated. Empty = every country.')
    cities = models.CharField(max_length=300, blank=True, help_text='Comma separated. Empty = every city.')
    industries = models.CharField(max_length=500, blank=True, help_text='Empty = every industry.')
    statuses = models.CharField(max_length=200, default='NEW,CONTACTED', help_text='Only leads in these pipeline stages.')
    min_score = models.PositiveSmallIntegerField(default=0, help_text='Only leads with at least this opportunity score (0-100).')
    skip_in_sequences = models.BooleanField('Skip leads that are in an active sales-email sequence', default=True,
                                            help_text='Stops one person getting two different emails from you in the same week.')

    daily_limit = models.PositiveIntegerField(default=50, help_text='Max emails per day for this campaign. Start low and raise it slowly: new senders that blast many emails land in spam.')
    scheduled_at = models.DateTimeField(null=True, blank=True, help_text='Optional. Sending starts after this time.')
    confirmed_lawful = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='DRAFT', db_index=True)
    last_error = models.CharField(max_length=300, blank=True)
    # Approval: nothing is sent until the owner approves exactly this content and audience.
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='approved_campaigns')
    approval_fingerprint = models.CharField(max_length=64, blank=True)
    approved_audience = models.PositiveIntegerField(default=0)
    approval_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name

    country_list = property(lambda self: _split(self.countries))
    city_list = property(lambda self: _split(self.cities))
    industry_list = property(lambda self: _split(self.industries))
    status_list = property(lambda self: _split(self.statuses))

    @property
    def editable(self):
        return self.status in ('DRAFT', 'APPROVED')

    def count(self, status):
        return self.recipients.filter(status=status).count()


class CampaignRecipient(models.Model):
    STATUS_CHOICES = (('PENDING', 'Waiting'), ('SENT', 'Sent'), ('FAILED', 'Failed'), ('SKIPPED', 'Skipped'))

    campaign = models.ForeignKey(EmailCampaign, on_delete=models.CASCADE, related_name='recipients')
    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name='campaign_recipients')
    email = models.EmailField()
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    status = models.CharField(max_length=8, choices=STATUS_CHOICES, default='PENDING', db_index=True)
    error = models.CharField(max_length=300, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True, db_index=True)
    clicked_at = models.DateTimeField(null=True, blank=True)
    click_count = models.PositiveIntegerField(default=0)
    unsubscribed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ('campaign', 'email')
        ordering = ['id']

    def __str__(self):
        return f'{self.email} ({self.status})'
