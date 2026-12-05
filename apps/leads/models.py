from django.db import models
from apps.accounts.models import Workspace
from .worldwide import EXTRA_CHOICES

class Lead(models.Model):
    INDUSTRY_CHOICES = (
        ('Restaurant', 'Restaurant & Cafe'),
        ('Dental', 'Dental & Clinic'),
        ('Fitness', 'Fitness & Gym'),
        ('Real Estate', 'Real Estate & Property'),
        ('E-Commerce', 'E-Commerce & Retail'),
        ('Healthcare', 'Healthcare & Medical'),
        ('Legal', 'Legal & Law Firm'),
        ('Hospitality', 'Hospitality & Hotel'),
        ('Automotive', 'Automotive & Garage'),
        ('Home Services', 'Home Services & Repairs'),
        ('Manufacturing', 'Manufacturing & Industry'),
        ('Other', 'Other Industry'),
    ) + EXTRA_CHOICES

    STATUS_CHOICES = (
        ('NEW', 'New'),
        ('CONTACTED', 'Contacted'),
        ('REPLIED', 'Replied'),
        ('INTERESTED', 'Interested'),
        ('PROPOSAL', 'Proposal Sent'),
        ('WON', 'Won / Closed'),
        ('LOST', 'Lost'),
    )

    OPPORTUNITY_LEVEL_CHOICES = (
        ('HIGH', 'High'),
        ('MEDIUM', 'Medium'),
        ('LOW', 'Low'),
    )

    SOURCE_CHOICES = (
        ('MANUAL', 'Manual Entry'),
        ('CSV_IMPORT', 'CSV Import'),
        ('DISCOVERY', 'Lead Discovery Engine'),
        ('OSM', 'OpenStreetMap (Real Business Data)'),
        ('INBOUND', 'Website Inquiry (Inbound)'),
        ('GAP_FINDER', 'Gap Finder (no / weak web presence)'),
        ('MAPS_AGENT', 'Auto Lead Agent (Google Maps)'),
    )

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='leads')
    business_name = models.CharField(max_length=255)
    website = models.URLField(max_length=500, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    city = models.CharField(max_length=100, blank=True)
    country = models.CharField(max_length=100, default='United Arab Emirates')
    industry = models.CharField(max_length=100, choices=INDUSTRY_CHOICES, default='Restaurant')
    
    # Opportunity Scoring
    opportunity_score = models.IntegerField(default=0)  # 0 to 100
    opportunity_level = models.CharField(max_length=20, choices=OPPORTUNITY_LEVEL_CHOICES, default='LOW')
    
    # Sales Lifecycle
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='NEW')
    source = models.CharField(max_length=30, choices=SOURCE_CHOICES, default='MANUAL')
    notes = models.TextField(blank=True)

    # Real-data tracking
    external_id = models.CharField(max_length=100, blank=True, db_index=True, help_text='ID from the source (e.g. OpenStreetMap node/123) used to avoid duplicates')
    is_website_live = models.BooleanField(null=True, blank=True, help_text='None = never checked, True = reachable, False = dead/unreachable')
    website_checked_at = models.DateTimeField(null=True, blank=True)

    # Gap Finder results (measured digital gaps + public-data size estimate)
    gap_score = models.PositiveSmallIntegerField(default=0, help_text='0-100: how much web presence / SEO / marketing is missing')
    size_score = models.PositiveSmallIntegerField(default=0, help_text='0-100 estimate of business size from public map data')
    gap_report = models.TextField(blank=True)
    gap_services = models.CharField(max_length=200, blank=True, help_text='Comma-separated service keys to pitch')

    # Website availability. Blank Lead.website alone cannot tell "the business has none" from "we could not find out".
    WEBSITE_STATUS_CHOICES = (
        ('LISTED', 'Website listed'),
        ('NOT_LISTED', 'No website listed in the source'),
        ('UNKNOWN', 'Website status unknown'),
        ('CONFIRMED_NONE', 'Confirmed: no website'),
    )
    website_status = models.CharField(max_length=15, choices=WEBSITE_STATUS_CHOICES, default='UNKNOWN', db_index=True,
                                      help_text='UNKNOWN = never checked / the source gave no answer. NOT_LISTED = the source lists no website. CONFIRMED_NONE = verified by you.')
    website_status_source = models.CharField(max_length=60, blank=True, help_text='Where the website status came from (e.g. OpenStreetMap, Google Maps listing, manual)')

    # Unified lead management (Worldwide Client Finder)
    CLIENT_TYPE_CHOICES = (
        ('', 'Not classified'),
        ('INTENT', 'Buying-intent client'),
        ('WEB_GAP', 'Website & digital gap'),
        ('SOFTWARE', 'Business software prospect'),
    )
    client_type = models.CharField(max_length=10, blank=True, default='', choices=CLIENT_TYPE_CHOICES, db_index=True)
    service_category = models.CharField(max_length=30, blank=True, help_text='Service this lead is most likely to need (key from the AI service catalog)')
    source_url = models.URLField(max_length=500, blank=True, help_text='Original public page this lead was found on')
    state_province = models.CharField(max_length=100, blank=True)

    # Normalised identifiers used for duplicate detection (filled automatically, see dedupe.py)
    domain_key = models.CharField(max_length=255, blank=True, db_index=True, editable=False)
    phone_key = models.CharField(max_length=20, blank=True, db_index=True, editable=False)

    # Email verification (see email_verifier.py)
    EMAIL_STATUS_CHOICES = (
        ('valid', 'Valid'),
        ('risky', 'Risky'),
        ('invalid', 'Invalid'),
        ('unknown', 'Unknown'),
    )
    email_status = models.CharField(max_length=10, blank=True, default='', choices=EMAIL_STATUS_CHOICES, db_index=True,
                                    help_text='Empty = not checked yet')
    email_score = models.PositiveSmallIntegerField(null=True, blank=True, help_text='0-100 confidence that the address is deliverable')
    email_reason = models.CharField(max_length=250, blank=True)
    email_is_role = models.BooleanField(default=False, help_text='info@, sales@, support@ ...')
    email_is_catchall = models.BooleanField(default=False)
    email_suggestion = models.CharField(max_length=254, blank=True, help_text='Suggested fix for a typo (gmial.com -> gmail.com)')
    email_checked_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-opportunity_score', '-created_at']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._loaded_email = self.__dict__.get('email')

    def __str__(self):
        return f"{self.business_name} ({self.industry})"

    @property
    def gap_service_labels(self):
        from .gap_finder import SERVICE_LABELS
        return [SERVICE_LABELS[k] for k in (self.gap_services or '').split(',') if k in SERVICE_LABELS]

    @property
    def whatsapp_digits(self):
        import re
        return re.sub(r'\D', '', self.phone or '')

    def clean_website(self):
        if self.website and not (self.website.startswith('http://') or self.website.startswith('https://')):
            return f"https://{self.website}"
        return self.website

    def save(self, *args, **kwargs):
        if self.website:
            self.website = self.clean_website()

        # Derived identifiers + website status (never claims "none" just because the field is empty)
        from .dedupe import normalize_domain, normalize_phone
        self.domain_key = normalize_domain(self.website)
        self.phone_key = normalize_phone(self.phone)
        if self.website and self.website_status in ('UNKNOWN', 'NOT_LISTED', 'CONFIRMED_NONE'):
            self.website_status, self.website_status_source = 'LISTED', self.website_status_source or 'website field'
        elif not self.website and self.website_status == 'LISTED':
            self.website_status = 'UNKNOWN'
        _derived = {'domain_key', 'phone_key', 'website_status', 'website_status_source'}
        if kwargs.get('update_fields') is not None:
            kwargs['update_fields'] = list(set(kwargs['update_fields']) | _derived)

        # A changed email invalidates the old verification result.
        if self.pk and self._loaded_email is not None and (self.email or '').strip().lower() != (self._loaded_email or '').strip().lower():
            self.email_status, self.email_score, self.email_reason = '', None, ''
            self.email_is_role = self.email_is_catchall = False
            self.email_suggestion, self.email_checked_at = '', None
            update_fields = kwargs.get('update_fields')
            if update_fields is not None:
                kwargs['update_fields'] = list(set(update_fields) | {
                    'email_status', 'email_score', 'email_reason', 'email_is_role',
                    'email_is_catchall', 'email_suggestion', 'email_checked_at'})
        self._loaded_email = self.email
        
        # Auto-update opportunity level based on score
        if self.opportunity_score >= 70:
            self.opportunity_level = 'HIGH'
        elif self.opportunity_score >= 40:
            self.opportunity_level = 'MEDIUM'
        else:
            self.opportunity_level = 'LOW'
            
        super().save(*args, **kwargs)


class LeadContact(models.Model):
    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name='contacts')
    name = models.CharField(max_length=150)
    title = models.CharField(max_length=100, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    is_primary = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} - {self.lead.business_name}"
