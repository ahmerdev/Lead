from django.contrib import admin

from .models import CaseStudy, Inquiry, Service, SiteSettings

admin.site.register(SiteSettings)
admin.site.register(Service)
admin.site.register(CaseStudy)
admin.site.register(Inquiry)
