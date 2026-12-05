import uuid
from django.conf import settings
from django.db import models
from apps.accounts.models import Workspace
from apps.ai_engine.catalog import SERVICE_CHOICES
from apps.leads.models import Lead


class Sequence(models.Model):
    """A multi-step outreach plan (e.g. 4 emails over 12 days) for one of the 7 services."""
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='sequences')
    name = models.CharField(max_length=150)
    service = models.CharField(max_length=30, choices=SERVICE_CHOICES, default='GENERAL')
    is_active = models.BooleanField(default=True)
    daily_limit = models.PositiveIntegerField(default=30, help_text='Max emails this sequence sends per day')
    APPROVAL_CHOICES = (
        ('FIRST', 'Approve the first email of every lead (recommended)'),
        ('ALL', 'Approve every email'),
    )
    approval = models.CharField(max_length=10, choices=APPROVAL_CHOICES, default='FIRST')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name

    def needs_approval(self, step_order):
        """Every sequence needs approval. The old 'NONE' value is honoured only when AUTOMATION_ALLOW_NO_APPROVAL is on (tests)."""
        if self.approval == 'NONE' and getattr(settings, 'AUTOMATION_ALLOW_NO_APPROVAL', False):
            return False
        if self.approval == 'ALL':
            return True
        first = self.steps.order_by('order').values_list('order', flat=True).first()
        return step_order == first


class SequenceStep(models.Model):
    sequence = models.ForeignKey(Sequence, on_delete=models.CASCADE, related_name='steps')
    order = models.PositiveSmallIntegerField(default=1)
    delay_days = models.PositiveSmallIntegerField(default=0, help_text='Days to wait after the previous step')
    subject = models.CharField(max_length=255, blank=True, help_text='Leave empty on follow-ups to reply in the same thread')
    body = models.TextField()

    class Meta:
        ordering = ['order']
        unique_together = ('sequence', 'order')

    def __str__(self):
        return f"{self.sequence.name} - step {self.order}"


class Enrollment(models.Model):
    STATUS_CHOICES = (
        ('ACTIVE', 'Active'),
        ('PAUSED', 'Paused'),
        ('REPLIED', 'Replied'),
        ('COMPLETED', 'Completed (all steps sent)'),
        ('STOPPED', 'Stopped'),
        ('UNSUBSCRIBED', 'Unsubscribed'),
        ('BOUNCED', 'Bounced'),
    )

    sequence = models.ForeignKey(Sequence, on_delete=models.CASCADE, related_name='enrollments')
    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name='enrollments')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='ACTIVE')
    current_step = models.PositiveSmallIntegerField(default=1, help_text='The next step to send')
    next_send_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_sent_at = models.DateTimeField(null=True, blank=True)
    failures = models.PositiveSmallIntegerField(default=0)
    last_error = models.CharField(max_length=300, blank=True)
    thread_message_id = models.CharField(max_length=255, blank=True, help_text='Message-ID of the first email (threads follow-ups)')
    unsubscribe_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('sequence', 'lead')
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.lead.business_name} in {self.sequence.name} ({self.status})"


class SentEmail(models.Model):
    STATUS_CHOICES = (('SENT', 'Sent'), ('FAILED', 'Failed'))

    enrollment = models.ForeignKey(Enrollment, on_delete=models.CASCADE, related_name='sent_emails')
    step_order = models.PositiveSmallIntegerField(default=1)
    subject = models.CharField(max_length=255)
    message_id = models.CharField(max_length=255, blank=True, db_index=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='SENT')
    error = models.CharField(max_length=300, blank=True)
    sent_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['sent_at']


class Suppression(models.Model):
    """Addresses we must never email again (unsubscribed, bounced)."""
    REASON_CHOICES = (('UNSUBSCRIBED', 'Unsubscribed'), ('BOUNCED', 'Bounced'), ('MANUAL', 'Added manually'))

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='suppressions')
    email = models.EmailField()
    reason = models.CharField(max_length=20, choices=REASON_CHOICES, default='UNSUBSCRIBED')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('workspace', 'email')

    def save(self, *args, **kwargs):
        self.email = (self.email or '').strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.email} ({self.reason})"


class InboundEmail(models.Model):
    """A reply we found in the user's mailbox from a lead we emailed."""
    CLASS_CHOICES = (
        ('INTERESTED', 'Interested'),
        ('NOT_NOW', 'Not now / later'),
        ('NOT_INTERESTED', 'Not interested'),
        ('UNSUBSCRIBE', 'Unsubscribe request'),
        ('OUT_OF_OFFICE', 'Out of office'),
        ('BOUNCE', 'Bounce / undeliverable'),
        ('OTHER', 'Other'),
    )

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='inbound_emails')
    lead = models.ForeignKey(Lead, on_delete=models.SET_NULL, null=True, blank=True, related_name='inbound_emails')
    enrollment = models.ForeignKey(Enrollment, on_delete=models.SET_NULL, null=True, blank=True, related_name='inbound_emails')
    message_id = models.CharField(max_length=255)
    from_email = models.CharField(max_length=255)
    subject = models.CharField(max_length=300, blank=True)
    body = models.TextField(blank=True)
    classification = models.CharField(max_length=20, choices=CLASS_CHOICES, default='OTHER')
    summary = models.CharField(max_length=300, blank=True)
    suggested_reply = models.TextField(blank=True, help_text='Draft for you to review and send yourself')
    provider = models.CharField(max_length=30, blank=True)
    received_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('workspace', 'message_id')
        ordering = ['-received_at', '-created_at']

    def __str__(self):
        return f"{self.from_email}: {self.classification}"


class PendingEmail(models.Model):
    """A drafted email waiting for the owner to approve it. Nothing is sent until it is APPROVED."""
    STATUS_CHOICES = (
        ('PENDING', 'Waiting for approval'),
        ('APPROVED', 'Approved'),
        ('REJECTED', 'Rejected'),
        ('SENT', 'Sent'),
    )

    enrollment = models.ForeignKey(Enrollment, on_delete=models.CASCADE, related_name='pending_emails')
    step_order = models.PositiveSmallIntegerField(default=1)
    subject = models.CharField(max_length=255)
    body = models.TextField(help_text='Message text (the opt-out / unsubscribe footer is added when sending)')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='PENDING', db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f"{self.enrollment.lead.business_name}: {self.subject} ({self.status})"


class SavedSearch(models.Model):
    """A lead search that runs by itself every day (python manage.py run_automation / run_discovery)."""
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='saved_searches')
    name = models.CharField(max_length=150)
    industry = models.CharField(max_length=100, choices=Lead.INDUSTRY_CHOICES, default='Restaurant')
    country = models.CharField(max_length=100, default='United Arab Emirates')
    city = models.CharField(max_length=100, default='Dubai')
    per_run = models.PositiveSmallIntegerField(default=10, help_text='New leads to look for each run (1-30)')
    auto_research = models.BooleanField(default=True, help_text='Run AI research on every new lead')
    sequence = models.ForeignKey(Sequence, null=True, blank=True, on_delete=models.SET_NULL, related_name='saved_searches',
                                 help_text='Optionally enrol new leads that have an email (their first email still waits for your approval)')
    is_active = models.BooleanField(default=True)
    last_run_at = models.DateTimeField(null=True, blank=True)
    last_found = models.PositiveIntegerField(default=0)
    total_found = models.PositiveIntegerField(default=0)
    last_error = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name
