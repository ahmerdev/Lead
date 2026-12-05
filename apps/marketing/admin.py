from django.contrib import admin

from .models import CampaignRecipient, EmailCampaign

admin.site.register(EmailCampaign)
admin.site.register(CampaignRecipient)
