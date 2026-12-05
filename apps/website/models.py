"""Content of the public Avexia-style agency website. Everything here is edited from the dashboard."""
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.text import slugify

from apps.accounts.models import Workspace


def _split_lines(text):
    return [line.strip() for line in (text or '').splitlines() if line.strip()]


def _pairs(text):
    """'Title | description' lines -> [(title, description)]."""
    rows = []
    for line in _split_lines(text):
        head, _, tail = line.partition('|')
        rows.append((head.strip(), tail.strip()))
    return rows


def _unique_slug(model, workspace, base, exclude_pk=None):
    base = slugify(base)[:60] or 'item'
    slug, n = base, 2
    qs = model.objects.filter(workspace=workspace)
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    while qs.filter(slug=slug).exists():
        slug = f'{base}-{n}'
        n += 1
    return slug


ICON_CHOICES = (
    ('bi-globe2', 'Globe (website)'),
    ('bi-code-slash', 'Code'),
    ('bi-phone', 'Mobile phone'),
    ('bi-diagram-3', 'Diagram (ERP / systems)'),
    ('bi-cpu', 'Chip (AI)'),
    ('bi-robot', 'Robot (automation)'),
    ('bi-cart3', 'Cart (e-commerce)'),
    ('bi-graph-up-arrow', 'Growth chart (SEO)'),
    ('bi-megaphone', 'Megaphone (marketing)'),
    ('bi-palette', 'Palette (design)'),
    ('bi-shield-check', 'Shield (security)'),
    ('bi-cloud', 'Cloud (hosting)'),
    ('bi-database', 'Database'),
    ('bi-lightning-charge', 'Lightning (speed)'),
    ('bi-gear', 'Gear (maintenance)'),
    ('bi-headset', 'Support'),
)


class SiteSettings(models.Model):
    """One per workspace: text, numbers and contact details of the public website."""
    workspace = models.OneToOneField(Workspace, on_delete=models.CASCADE, related_name='site')
    is_published = models.BooleanField('Website is live', default=True, help_text='Untick to hide the whole public website (visitors see a 404 page).')
    is_primary = models.BooleanField('Show on my main domain (home page)', default=False,
                                     help_text='When on, visitors who open the root address of this app (e.g. https://lead.bytescentral.com/) see this website instead of the login page.')

    # Home / hero
    hero_badge = models.CharField(max_length=120, blank=True, default='Software House · Web · Mobile · AI')
    hero_title = models.CharField(max_length=160, blank=True, default='We build software that')
    hero_highlight = models.CharField('Hero highlighted words', max_length=120, blank=True, default='brings you customers')
    hero_subtitle = models.TextField(blank=True, default='Websites, custom software, mobile apps, ERP/POS systems, AI automation, Shopify stores and SEO — built by one team that cares about your results.')
    cta_text = models.CharField('Main button text', max_length=60, blank=True, default='Get a Free Quote')
    tech_stack = models.CharField('Technologies (comma separated)', max_length=400, blank=True,
                                  default='Django, Python, React, Shopify, WordPress, Flutter, PostgreSQL, Bootstrap, AI / LLMs, SEO')

    # About
    about_title = models.CharField(max_length=160, blank=True, default='A team that treats your business like its own')
    about_body = models.TextField('About us text', blank=True, help_text='Separate paragraphs with a blank line.')
    mission = models.TextField(blank=True)
    vision = models.TextField(blank=True)
    why_choose_us = models.TextField('Why choose us', blank=True, help_text='One per line: Title | short description')
    process_steps = models.TextField('How we work', blank=True, help_text='One per line: Title | short description')

    # Real numbers only - a number left at 0 is hidden
    stat_projects = models.PositiveIntegerField('Projects delivered', default=0, help_text='Leave 0 to hide. Only enter real numbers.')
    stat_clients = models.PositiveIntegerField('Happy clients', default=0)
    stat_years = models.PositiveIntegerField('Years of experience', default=0)
    stat_countries = models.PositiveIntegerField('Countries served', default=0)

    # Contact
    contact_email = models.EmailField(blank=True, help_text='Leave empty to use your Settings reply-to / account email.')
    contact_phone = models.CharField(max_length=40, blank=True)
    whatsapp_number = models.CharField(max_length=30, blank=True, help_text='Leave empty to use the WhatsApp number from Settings.')
    address = models.CharField(max_length=255, blank=True)
    working_hours = models.CharField(max_length=120, blank=True, default='Mon – Sat, 10:00 – 19:00')
    linkedin_url = models.URLField(blank=True)
    facebook_url = models.URLField(blank=True)
    instagram_url = models.URLField(blank=True)
    github_url = models.URLField(blank=True)
    youtube_url = models.URLField(blank=True)

    # SEO
    seo_title = models.CharField(max_length=70, blank=True)
    seo_description = models.CharField(max_length=170, blank=True)

    # Branding (every field is optional: empty = use the agency branding from Settings)
    FONT_CHOICES = (
        ('Plus Jakarta Sans', 'Plus Jakarta Sans'), ('Inter', 'Inter'), ('Space Grotesk', 'Space Grotesk'),
        ('Outfit', 'Outfit'), ('Poppins', 'Poppins'), ('Montserrat', 'Montserrat'), ('DM Sans', 'DM Sans'),
        ('Manrope', 'Manrope'), ('Sora', 'Sora'), ('Lexend', 'Lexend'), ('Nunito', 'Nunito'), ('Roboto', 'Roboto'),
        ('Open Sans', 'Open Sans'), ('Raleway', 'Raleway'), ('Playfair Display', 'Playfair Display (serif)'),
        ('Merriweather', 'Merriweather (serif)'),
    )
    site_title = models.CharField('Site title (header name)', max_length=80, blank=True,
                                  help_text='Shown next to the logo and in the browser tab. Empty = your agency name.')
    logo_file = models.ImageField('Website logo', upload_to='site_logos/', blank=True, null=True,
                                  help_text='PNG, JPG or WEBP. Empty = the logo from Settings.')
    show_site_name = models.BooleanField('Show the site name in the header', default=True,
                                         help_text='Untick to show only the logo. The name stays in the browser tab and for search engines.')
    logo_height = models.PositiveSmallIntegerField('Logo size (height in px)', default=36,
                                                   validators=[MinValueValidator(20), MaxValueValidator(120)],
                                                   help_text='20 to 120. The width follows the shape of your logo.')
    favicon_file = models.ImageField('Favicon (browser tab icon)', upload_to='site_logos/', blank=True, null=True,
                                     help_text='Small square PNG/ICO. Empty = your logo.')
    brand_color = models.CharField('Primary colour', max_length=9, blank=True, help_text='Buttons, links and highlights, e.g. #6366f1. Empty = Settings colour.')
    accent_color = models.CharField('Accent colour', max_length=9, blank=True, help_text='Second colour used in gradients. Empty = Settings colour.')
    # Any family from Google Fonts (apps/website/google_fonts.py); validated in the form and again when the site is rendered.
    heading_font = models.CharField('Heading font', max_length=60, blank=True, help_text='Any Google font. Empty = Space Grotesk.')
    body_font = models.CharField('Body text font', max_length=60, blank=True, help_text='Any Google font. Empty = font from Settings.')
    heading_size = models.PositiveSmallIntegerField('Heading size (px, home page title on desktop)', default=70,
                                                    validators=[MinValueValidator(36), MaxValueValidator(96)],
                                                    help_text='36 to 96. All other headings scale with it and phones shrink automatically.')
    body_size = models.PositiveSmallIntegerField('Body text size (px)', default=16,
                                                 validators=[MinValueValidator(14), MaxValueValidator(20)])
    heading_color = models.CharField('Heading colour', max_length=9, blank=True, help_text='Empty = automatic (white on dark, black on light).')
    text_color = models.CharField('Body text colour', max_length=9, blank=True, help_text='Empty = automatic.')

    # Inquiry handling
    notify_owner = models.BooleanField('Email me when someone sends an inquiry', default=True)
    auto_reply_enabled = models.BooleanField('Send the visitor an automatic "we received your message" email', default=False,
                                             help_text='Uses your own SMTP mailbox from Settings.')
    chat_enabled = models.BooleanField('Show the live chat bubble on my website', default=True,
                                       help_text='Visitors can write to you in real time. You answer from Live Chat in the dashboard.')
    chat_greeting = models.CharField('Chat welcome message', max_length=200, blank=True,
                                     help_text='Shown at the top of the chat. Leave empty for the default.')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Website settings'
        verbose_name_plural = 'Website settings'

    def __str__(self):
        return f'Website of {self.workspace}'

    @property
    def about_paragraphs(self):
        return [p.strip() for p in (self.about_body or '').split('\n\n') if p.strip()]

    @property
    def why_list(self):
        return _pairs(self.why_choose_us)

    @property
    def process_list(self):
        return _pairs(self.process_steps)

    @property
    def tech_list(self):
        return [t.strip() for t in (self.tech_stack or '').split(',') if t.strip()]

    @property
    def stats(self):
        rows = [(self.stat_projects, 'Projects delivered'), (self.stat_clients, 'Happy clients'),
                (self.stat_years, 'Years of experience'), (self.stat_countries, 'Countries served')]
        return [{'value': v, 'label': label} for v, label in rows if v]


class Service(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='site_services')
    title = models.CharField(max_length=120)
    slug = models.SlugField(max_length=80, blank=True)
    icon = models.CharField(max_length=40, choices=ICON_CHOICES, default='bi-globe2')
    short_description = models.CharField(max_length=300, help_text='Shown on cards (one or two sentences).')
    description = models.TextField(blank=True, help_text='Full description for the service page. Separate paragraphs with a blank line.')
    features = models.TextField(blank=True, help_text='One benefit / deliverable per line.')
    starting_price = models.CharField(max_length=60, blank=True, help_text='Optional, e.g. "From $499". Leave empty to hide.')
    turnaround = models.CharField(max_length=60, blank=True, help_text='Optional, e.g. "2–4 weeks".')
    is_featured = models.BooleanField('Show on home page', default=True)
    is_published = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0, help_text='Lower numbers appear first.')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['sort_order', 'id']
        unique_together = ('workspace', 'slug')

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = _unique_slug(Service, self.workspace, self.title, self.pk)
        super().save(*args, **kwargs)

    @property
    def feature_list(self):
        return _split_lines(self.features)

    @property
    def paragraphs(self):
        return [p.strip() for p in (self.description or '').split('\n\n') if p.strip()]


class CaseStudy(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='case_studies')
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=80, blank=True)
    client_name = models.CharField(max_length=200, blank=True)
    industry = models.CharField(max_length=100, blank=True)
    service = models.ForeignKey(Service, on_delete=models.SET_NULL, null=True, blank=True, related_name='case_studies')
    cover_image = models.FileField(upload_to='case_studies/', blank=True, help_text='PNG / JPG / WEBP, max 5 MB.')
    cover_url = models.URLField(blank=True, help_text='Or paste an image link.')
    summary = models.CharField(max_length=300, help_text='One or two sentences for the card.')
    challenge = models.TextField(blank=True, help_text='What problem did the client have?')
    solution = models.TextField(blank=True, help_text='What did you build / do?')
    results = models.TextField(blank=True, help_text='What changed? Only real outcomes.')
    metrics = models.TextField(blank=True, help_text='One per line: value | label   e.g.  +40% | direct orders')
    technologies = models.CharField(max_length=255, blank=True, help_text='Comma separated.')
    live_url = models.URLField(blank=True)
    testimonial = models.TextField(blank=True, help_text='Only real client feedback.')
    testimonial_author = models.CharField(max_length=150, blank=True)
    is_featured = models.BooleanField('Show on home page', default=True)
    is_published = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['sort_order', '-created_at']
        unique_together = ('workspace', 'slug')
        verbose_name_plural = 'Case studies'

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = _unique_slug(CaseStudy, self.workspace, self.title, self.pk)
        super().save(*args, **kwargs)

    @property
    def cover(self):
        if self.cover_image:
            try:
                return self.cover_image.url
            except ValueError:
                return ''
        return self.cover_url

    @property
    def tech_list(self):
        return [t.strip() for t in (self.technologies or '').split(',') if t.strip()]

    @property
    def metric_list(self):
        return _pairs(self.metrics)

    @property
    def challenge_paragraphs(self):
        return [p.strip() for p in (self.challenge or '').split('\n\n') if p.strip()]

    @property
    def solution_paragraphs(self):
        return [p.strip() for p in (self.solution or '').split('\n\n') if p.strip()]

    @property
    def results_paragraphs(self):
        return [p.strip() for p in (self.results or '').split('\n\n') if p.strip()]


class Inquiry(models.Model):
    KIND_CHOICES = (('QUOTE', 'Quote request'), ('CONTACT', 'Contact message'), ('AUDIT', 'Free website audit'))
    STATUS_CHOICES = (('NEW', 'New'), ('CONTACTED', 'Contacted'), ('CLOSED', 'Closed'))
    BUDGET_CHOICES = (
        ('', 'Not sure yet'),
        ('<500', 'Under $500'),
        ('500-2000', '$500 – $2,000'),
        ('2000-5000', '$2,000 – $5,000'),
        ('5000+', '$5,000+'),
    )

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='inquiries')
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default='QUOTE')
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='NEW')
    name = models.CharField(max_length=150)
    email = models.EmailField()
    phone = models.CharField(max_length=40, blank=True)
    company = models.CharField(max_length=200, blank=True)
    website = models.URLField(max_length=500, blank=True)
    country = models.CharField(max_length=80, blank=True)
    service = models.ForeignKey(Service, on_delete=models.SET_NULL, null=True, blank=True, related_name='inquiries')
    service_label = models.CharField(max_length=120, blank=True)
    budget = models.CharField(max_length=20, blank=True, choices=BUDGET_CHOICES)
    message = models.TextField(blank=True)
    source_page = models.CharField(max_length=200, blank=True)
    ip_hash = models.CharField(max_length=64, blank=True)
    lead = models.ForeignKey('leads.Lead', on_delete=models.SET_NULL, null=True, blank=True, related_name='inquiries')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name_plural = 'Inquiries'

    def __str__(self):
        return f'{self.name} <{self.email}>'
