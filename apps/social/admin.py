from django.contrib import admin

from .models import AdCampaign, MetaConnection, SocialPost

admin.site.register(SocialPost)
admin.site.register(AdCampaign)


@admin.register(MetaConnection)
class MetaConnectionAdmin(admin.ModelAdmin):
    exclude = ('access_token_enc',)   # never show the (encrypted) token
