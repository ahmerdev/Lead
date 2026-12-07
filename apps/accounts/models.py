from django.db import models
from django.contrib.auth.models import AbstractUser
from django.utils.text import slugify
from .crypto import encrypt, decrypt

class User(AbstractUser):
    ROLE_CHOICES = (
        ('admin', 'Admin'),
        ('member', 'Member'),
        ('viewer', 'Viewer'),
    )
    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=255, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='admin')
    is_approved = models.BooleanField('Approved by Super Admin', default=False)
    avatar_url = models.URLField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['username']

    def __str__(self):
        return self.full_name or self.email or self.username


class Workspace(models.Model):
    PLAN_CHOICES = (
        ('free', 'Free ($0)'),
        ('starter', 'Starter ($9/mo)'),
        ('pro', 'Pro ($19/mo)'),
        ('agency', 'Agency ($49/mo)'),
    )
    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=150, unique=True, blank=True)
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='owned_workspaces')
    plan = models.CharField(max_length=20, choices=PLAN_CHOICES, default='pro')
    max_leads = models.IntegerField(default=5000)
    max_scans = models.IntegerField(default=500)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if not self.slug:
            base_slug = slugify(self.name) or 'workspace'
            slug = base_slug
            counter = 1
            while Workspace.objects.filter(slug=slug).exists():
                slug = f"{base_slug}-{counter}"
                counter += 1
            self.slug = slug
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class WorkspaceMember(models.Model):
    ROLE_CHOICES = (
        ('owner', 'Owner'),
        ('admin', 'Admin'),
        ('member', 'Member'),
    )
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='workspaces')
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='member')
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('workspace', 'user')

    def __str__(self):
        return f"{self.user.email} - {self.workspace.name} ({self.role})"


class UserSettings(models.Model):
    """Per-user settings: own SMTP mailbox, WhatsApp, API keys and public agency branding."""
    SECURITY_CHOICES = (
        ('TLS', 'STARTTLS (usually port 587)'),
        ('SSL', 'SSL/TLS (usually port 465)'),
        ('NONE', 'None (not recommended)'),
    )

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='agency_settings')

    # --- Email (the user's own mailbox) ---
    smtp_host = models.CharField('SMTP host', max_length=255, blank=True, help_text='Gmail: smtp.gmail.com  |  Outlook: smtp.office365.com  |  Zoho: smtp.zoho.com')
    smtp_port = models.PositiveIntegerField('SMTP port', default=587)
    smtp_security = models.CharField('Security', max_length=10, choices=SECURITY_CHOICES, default='TLS')
    smtp_username = models.CharField('SMTP username', max_length=255, blank=True, help_text='Usually your full email address')
    smtp_password_enc = models.TextField(blank=True)
    from_name = models.CharField('Sender name', max_length=150, blank=True, help_text='Shown to clients, e.g. "Ali from Haq Chain"')
    from_email = models.EmailField('Sender email', blank=True, help_text='Leave empty to use your SMTP username. Must be allowed by your mail provider.')
    reply_to = models.EmailField('Reply-to email', blank=True, help_text='Where client replies should go. Leave empty to use your account email.')
    email_signature = models.TextField('Email signature', blank=True, help_text='Added at the end of every email. Leave empty if your messages already end with your name.')
    email_footer = models.TextField(
        'Opt-out line', blank=True,
        default="If you'd rather not hear from me, just reply \"stop\" and I won't contact you again.",
        help_text='Added under every cold email. Keeping an opt-out line is good practice and often legally required.')

    postal_address = models.TextField(
        'Business postal address', blank=True,
        help_text='Shown at the bottom of every marketing email. Anti-spam laws such as CAN-SPAM require a real postal address (street address or registered P.O. box).')

    # --- WhatsApp ---
    whatsapp_number = models.CharField('Your WhatsApp number', max_length=30, blank=True, help_text='With country code, e.g. +92 300 1234567')
    default_country_code = models.CharField('Default country code', max_length=6, blank=True, help_text='Used for lead numbers that start with 0, e.g. 92 for Pakistan, 971 for UAE')
    whatsapp_default_message = models.TextField('Default WhatsApp message', blank=True)
    help_whatsapp_number = models.CharField(
        'Help Center WhatsApp number', max_length=30, blank=True,
        help_text='The "Help Center" button in the sidebar opens a WhatsApp chat with this number. Leave empty to hide the button.')

    # --- AI providers (keys are stored encrypted; empty model = the provider's default) ---
    AI_PROVIDER_CHOICES = (
        ('auto', 'Automatic (best connected one)'),
        ('anthropic', 'Claude (Anthropic)'),
        ('openai', 'ChatGPT (OpenAI)'),
        ('gemini', 'Gemini (Google)'),
        ('none', 'Off (built-in rules only)'),
    )
    ai_provider = models.CharField('AI provider', max_length=20, choices=AI_PROVIDER_CHOICES, default='auto')
    anthropic_api_key_enc = models.TextField(blank=True)
    openai_api_key_enc = models.TextField(blank=True)
    gemini_api_key_enc = models.TextField(blank=True)
    anthropic_model = models.CharField('Claude model', max_length=60, blank=True)
    openai_model = models.CharField('OpenAI model', max_length=60, blank=True)
    gemini_model = models.CharField('Gemini model', max_length=60, blank=True)
    muse_api_key_enc = models.TextField(blank=True)
    muse_api_endpoint = models.CharField('Muse API address', max_length=255, blank=True)

    # --- Agency branding / public pages ---
    agency_name = models.CharField('Agency name', max_length=150, blank=True)
    agency_tagline = models.CharField('Tagline', max_length=200, blank=True)
    agency_about = models.TextField('About your agency', blank=True)
    agency_website = models.URLField('Agency website', blank=True)
    logo_url = models.URLField('Logo image URL', blank=True)
    logo_file = models.ImageField('Upload Agency Logo', upload_to='agency_logos/', blank=True, null=True)
    FONT_CHOICES = (
        ('Plus Jakarta Sans', 'Plus Jakarta Sans (Modern Clean)'),
        ('Inter', 'Inter (SaaS Standard)'),
        ('Space Grotesk', 'Space Grotesk (Tech & Agency)'),
        ('Outfit', 'Outfit (Futuristic & Sleek)'),
        ('Poppins', 'Poppins (Friendly Geometric)'),
        ('Montserrat', 'Montserrat (Bold Corporate)'),
        ('DM Sans', 'DM Sans (Minimalist Professional)'),
    )
    font_family = models.CharField('Typography / Font Family', max_length=60, choices=FONT_CHOICES, default='Plus Jakarta Sans')
    brand_color = models.CharField('Brand Primary Color', max_length=20, default='#6366f1')
    accent_color = models.CharField('Accent Color', max_length=20, default='#10b981')
    dark_mode = models.BooleanField('Dark Mode Default', default=True)
    public_base_url = models.URLField(
        'Public site URL', blank=True,
        help_text='The public address where this app is hosted (e.g. https://app.myagency.com). Used in portfolio/proposal links sent to clients. Links to localhost cannot be opened by clients.')
    portfolio_enabled = models.BooleanField('Show my public portfolio page', default=True)
    booking_link = models.URLField(
        'Meeting booking link', blank=True,
        help_text='Calendly, Google Calendar appointment page, Cal.com ... Added to the suggested reply when a lead says they are interested.')

    # --- Tool branding: how THIS dashboard looks. Separate from the portfolio/client branding above. ---
    tool_name = models.CharField('Tool name', max_length=40, blank=True, help_text='Shown in the sidebar and the top bar. Leave empty to keep "LeadRadar AI".')
    tool_logo_file = models.ImageField('Tool logo', upload_to='tool_logos/', blank=True, null=True)
    tool_logo_url = models.URLField('Tool logo link', blank=True)
    tool_primary_color = models.CharField('Main color', max_length=20, default='#4f46e5')
    tool_accent_color = models.CharField('Highlight color', max_length=20, default='#FF5B26')
    tool_font_family = models.CharField('Tool font', max_length=60, choices=FONT_CHOICES, default='Plus Jakarta Sans')

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = 'User settings'

    def __str__(self):
        return f"Settings for {self.user.email}"

    # secrets are stored encrypted
    @property
    def smtp_password(self):
        return decrypt(self.smtp_password_enc)

    @smtp_password.setter
    def smtp_password(self, value):
        self.smtp_password_enc = encrypt(value)

    @property
    def gemini_api_key(self):
        return decrypt(self.gemini_api_key_enc)

    @gemini_api_key.setter
    def gemini_api_key(self, value):
        self.gemini_api_key_enc = encrypt(value)

    @property
    def anthropic_api_key(self):
        return decrypt(self.anthropic_api_key_enc)

    @anthropic_api_key.setter
    def anthropic_api_key(self, value):
        self.anthropic_api_key_enc = encrypt(value)

    @property
    def openai_api_key(self):
        return decrypt(self.openai_api_key_enc)

    @openai_api_key.setter
    def openai_api_key(self, value):
        self.openai_api_key_enc = encrypt(value)

    @property
    def muse_api_key(self):
        return decrypt(self.muse_api_key_enc)

    @muse_api_key.setter
    def muse_api_key(self, value):
        self.muse_api_key_enc = encrypt(value)

    @property
    def smtp_ready(self):
        return bool(self.smtp_host and self.smtp_username and self.smtp_password_enc)

    @property
    def display_agency_name(self):
        return self.agency_name or self.user.full_name or self.user.username

    @property
    def get_logo(self):
        if self.logo_file:
            try:
                return self.logo_file.url
            except Exception:
                pass
        return self.logo_url or ''


class PlatformSettings(models.Model):
    """Singleton platform-wide admin settings: system SMTP (password reset, approval alerts) and Help Center WhatsApp."""
    smtp_host = models.CharField('SMTP host', max_length=255, blank=True, help_text='e.g. smtp.gmail.com, smtp.office365.com, smtp.zoho.com')
    smtp_port = models.PositiveIntegerField('SMTP port', default=587)
    smtp_security = models.CharField('Security', max_length=10, choices=UserSettings.SECURITY_CHOICES, default='TLS')
    smtp_username = models.CharField('SMTP username', max_length=255, blank=True, help_text='System mailbox address (e.g. support@yourdomain.com)')
    smtp_password_enc = models.TextField(blank=True)
    from_name = models.CharField('Sender name', max_length=150, blank=True, default='LeadRadar AI')
    from_email = models.EmailField('Sender email', blank=True, help_text='Leave empty to use SMTP username.')
    admin_notification_email = models.EmailField(
        'Admin approval alert email', blank=True,
        help_text='New agency signup & approval requests are emailed here. Leave empty to use the Super Admin account email.')
    help_whatsapp_number = models.CharField(
        'Help Center WhatsApp number', max_length=30, blank=True,
        help_text='Shown on the sidebar Help Center button for non-admin members only (with country code, e.g. +92 300 1234567).')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Platform settings'
        verbose_name_plural = 'Platform settings'

    def __str__(self):
        return 'Platform Admin Settings'

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @property
    def smtp_password(self):
        return decrypt(self.smtp_password_enc)

    @smtp_password.setter
    def smtp_password(self, value):
        self.smtp_password_enc = encrypt(value)

    @property
    def smtp_ready(self):
        return bool(self.smtp_host and self.smtp_username and self.smtp_password_enc)

