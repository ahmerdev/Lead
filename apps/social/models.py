"""Social media posts and Meta (Facebook / Instagram) ads, managed from the dashboard."""
from decimal import Decimal

from django.db import models

from apps.accounts.crypto import decrypt, encrypt
from apps.accounts.models import Workspace


class MetaConnection(models.Model):
    """The Facebook Page / Instagram account / ad account a workspace posts and advertises with."""
    workspace = models.OneToOneField(Workspace, on_delete=models.CASCADE, related_name='meta_connection')
    page_id = models.CharField('Facebook Page ID', max_length=40, blank=True)
    ig_user_id = models.CharField('Instagram business account ID', max_length=40, blank=True,
                                  help_text='Optional. Needed only to post to Instagram.')
    ad_account_id = models.CharField('Ad account ID', max_length=40, blank=True,
                                     help_text='Optional. Looks like act_1234567890. Needed only for ads.')
    access_token_enc = models.TextField(blank=True)
    page_name = models.CharField(max_length=200, blank=True)
    last_check_ok = models.BooleanField(null=True, blank=True)
    last_check_message = models.CharField(max_length=300, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'Meta connection of {self.workspace}'

    @property
    def access_token(self):
        return decrypt(self.access_token_enc)

    @access_token.setter
    def access_token(self, value):
        self.access_token_enc = encrypt(value)

    @property
    def ready_for_posts(self):
        return bool(self.access_token_enc and self.page_id)

    @property
    def ready_for_instagram(self):
        return bool(self.access_token_enc and self.page_id and self.ig_user_id)

    @property
    def ready_for_ads(self):
        return bool(self.access_token_enc and self.page_id and self.ad_account_id)


class SocialPost(models.Model):
    STATUS_CHOICES = (
        ('DRAFT', 'Draft'), ('SCHEDULED', 'Scheduled'), ('PUBLISHING', 'Publishing'),
        ('PUBLISHED', 'Published'), ('PARTIAL', 'Published on one platform only'), ('FAILED', 'Failed'),
    )
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='social_posts')
    text = models.TextField('Post text', max_length=2200, help_text='Instagram allows 2,200 characters.')
    image = models.ImageField('Image', upload_to='social/', blank=True, null=True,
                              help_text='Required for Instagram. JPG or PNG, ideally 1080x1080.')
    link = models.URLField('Link (Facebook only)', blank=True)
    to_facebook = models.BooleanField('Facebook Page', default=True)
    to_instagram = models.BooleanField('Instagram', default=False)
    scheduled_at = models.DateTimeField('Publish at', null=True, blank=True, help_text='Leave empty to keep as a draft or publish now.')
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='DRAFT')
    fb_post_id = models.CharField(max_length=80, blank=True)
    ig_media_id = models.CharField(max_length=80, blank=True)
    error = models.TextField(blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.text[:60]

    @property
    def platforms(self):
        return [n for n, on in (('Facebook', self.to_facebook), ('Instagram', self.to_instagram)) if on]

    @property
    def editable(self):
        return self.status in ('DRAFT', 'SCHEDULED', 'FAILED')


class AdCampaign(models.Model):
    OBJECTIVE_CHOICES = (
        ('OUTCOME_TRAFFIC', 'Website visits (people click to your website)'),
        ('OUTCOME_AWARENESS', 'Awareness (show to as many people as possible)'),
    )
    CTA_CHOICES = (('LEARN_MORE', 'Learn more'), ('CONTACT_US', 'Contact us'), ('GET_QUOTE', 'Get quote'),
                   ('SIGN_UP', 'Sign up'), ('SHOP_NOW', 'Shop now'), ('BOOK_TRAVEL', 'Book now'))
    GENDER_CHOICES = (('0', 'All'), ('1', 'Men'), ('2', 'Women'))
    STATUS_CHOICES = (
        ('DRAFT', 'Draft (not sent to Meta)'), ('PAUSED', 'Created on Meta - paused'), ('ACTIVE', 'Running'),
        ('STOPPED', 'Paused by you'), ('FAILED', 'Failed'),
    )
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name='ad_campaigns')
    name = models.CharField(max_length=150)
    objective = models.CharField(max_length=30, choices=OBJECTIVE_CHOICES, default='OUTCOME_TRAFFIC')
    daily_budget = models.DecimalField('Daily budget', max_digits=10, decimal_places=2, default=Decimal('5.00'),
                                       help_text='In your ad account currency (e.g. 5 = USD 5 or PKR 5 per day). Meta decides what is spent within this limit.')
    headline = models.CharField(max_length=40, help_text='Short, up to 40 characters.')
    primary_text = models.TextField(max_length=500, help_text='The text above the image.')
    link_url = models.URLField('Where people land', help_text='Your website or a page on it.')
    call_to_action = models.CharField(max_length=20, choices=CTA_CHOICES, default='LEARN_MORE')
    image = models.ImageField(upload_to='social/ads/', blank=True, null=True, help_text='Optional but recommended (1200x628).')
    countries = models.CharField('Countries', max_length=120, default='PK', help_text='Two-letter codes separated by commas, e.g. PK, AE, GB.')
    age_min = models.PositiveSmallIntegerField(default=21)
    age_max = models.PositiveSmallIntegerField(default=55)
    gender = models.CharField(max_length=1, choices=GENDER_CHOICES, default='0')
    end_date = models.DateField('Stop on', null=True, blank=True, help_text='Optional. Leave empty to run until you pause it.')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='DRAFT')
    meta_campaign_id = models.CharField(max_length=40, blank=True)
    meta_adset_id = models.CharField(max_length=40, blank=True)
    meta_creative_id = models.CharField(max_length=40, blank=True)
    meta_ad_id = models.CharField(max_length=40, blank=True)
    error = models.TextField(blank=True)
    impressions = models.PositiveIntegerField(default=0)
    clicks = models.PositiveIntegerField(default=0)
    spend = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'))
    results_synced_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name

    @property
    def country_list(self):
        return [c.strip().upper() for c in (self.countries or '').split(',') if c.strip()]

    @property
    def on_meta(self):
        return bool(self.meta_campaign_id)

    @property
    def ctr(self):
        return round(100 * self.clicks / self.impressions, 2) if self.impressions else 0
