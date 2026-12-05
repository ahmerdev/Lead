from datetime import timedelta

from django.db import models
from django.utils import timezone

from apps.accounts.models import Workspace
from apps.automation.models import Sequence


class LeadAgent(models.Model):
    """A saved "lead hunting" job: what to search on Google Maps, where, and how strict the quality rules are.

    The agent runs by itself (python manage.py run_automation / run_lead_agents) or with the "Run now" button.
    """
    MODE_CHOICES = (
        ('NEEDS', 'Businesses that need web / SEO / design / software'),
        ('AGENCIES', 'Agencies (web, SEO, marketing, software houses)'),
        ('BOTH', 'Both'),
    )
    EVERY_CHOICES = ((6, 'Every 6 hours'), (12, 'Every 12 hours'), (24, 'Every day'), (48, 'Every 2 days'), (168, 'Every week'))

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='lead_agents')
    name = models.CharField(max_length=150)
    keywords = models.TextField(help_text='What to search on Google Maps, one per line or separated by commas (e.g. restaurant, dental clinic)')
    country = models.CharField(max_length=100, default='Pakistan')
    city = models.CharField(max_length=300, default='Karachi', help_text='One or more cities, separated by commas')
    mode = models.CharField(max_length=10, choices=MODE_CHOICES, default='NEEDS')

    per_run = models.PositiveSmallIntegerField(default=15, help_text='Good leads to save in each run (1-50)')
    min_gap = models.PositiveSmallIntegerField(default=30, help_text='Minimum digital gap score (0-100). Higher = only businesses with clear website / SEO problems')
    min_rating = models.DecimalField(max_digits=2, decimal_places=1, default=0, help_text='Minimum Google rating (0 = any)')
    min_reviews = models.PositiveIntegerField(default=0, help_text='Minimum Google reviews (shows the business is real and active)')
    require_contact = models.BooleanField(default=True, help_text='Save only businesses that have a phone number or email')

    auto_research = models.BooleanField(default=True, help_text='Run AI Research on every new lead')
    sequence = models.ForeignKey(Sequence, null=True, blank=True, on_delete=models.SET_NULL, related_name='lead_agents',
                                 help_text='Optionally enrol new leads that have an email (their first email still waits for your approval)')

    is_active = models.BooleanField(default=True)
    run_every_hours = models.PositiveSmallIntegerField(default=24, choices=EVERY_CHOICES)
    last_run_at = models.DateTimeField(null=True, blank=True)
    last_found = models.PositiveIntegerField(default=0)
    total_found = models.PositiveIntegerField(default=0)
    last_error = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name

    # ----- search terms ------------------------------------------------------
    @staticmethod
    def _split(text):
        out, seen = [], set()
        for part in (text or '').replace(',', '\n').replace(';', '\n').splitlines():
            part = part.strip()
            if part and part.lower() not in seen:
                seen.add(part.lower())
                out.append(part)
        return out

    @property
    def keyword_list(self):
        return self._split(self.keywords)

    @property
    def city_list(self):
        return self._split(self.city)

    def queries(self, limit=12):
        """Google Maps search phrases: every keyword in every city (capped so one run stays reasonable)."""
        country = (self.country or '').strip()
        out = []
        for city in self.city_list or ['']:
            for kw in self.keyword_list:
                place = ', '.join(p for p in (city, country) if p)
                out.append(f'{kw} in {place}' if place else kw)
        return out[:limit]

    # ----- scheduling --------------------------------------------------------
    def is_due(self, now=None):
        now = now or timezone.now()
        if not self.is_active:
            return False
        if self.last_run_at is None:
            return True
        return now - self.last_run_at >= timedelta(hours=max(1, self.run_every_hours) - 0.5)

    @property
    def running_run(self):
        return self.runs.filter(status='RUNNING').first()


class AgentRun(models.Model):
    STATUS_CHOICES = (('RUNNING', 'Running'), ('DONE', 'Finished'), ('FAILED', 'Failed'))

    agent = models.ForeignKey(LeadAgent, on_delete=models.CASCADE, related_name='runs')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='RUNNING', db_index=True)
    started_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    scraped = models.PositiveIntegerField(default=0, help_text='Places read from Google Maps')
    saved = models.PositiveIntegerField(default=0)
    duplicates = models.PositiveIntegerField(default=0)
    skipped = models.PositiveIntegerField(default=0)
    researched = models.PositiveIntegerField(default=0)
    enrolled = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=500, blank=True)
    log = models.TextField(blank=True)
    lead_ids = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ['-started_at']

    def __str__(self):
        return f'{self.agent.name} - {self.started_at:%Y-%m-%d %H:%M} ({self.status})'

    def add_log(self, text, save=True):
        stamp = timezone.now().strftime('%H:%M:%S')
        self.log = (self.log + f'[{stamp}] {text}\n')[-20000:]
        if save:
            self.save(update_fields=['log', 'updated_at'])

    @property
    def duration_seconds(self):
        end = self.finished_at or timezone.now()
        return int((end - self.started_at).total_seconds())
