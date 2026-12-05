from django.contrib import admin
from django.urls import path, include, re_path
from django.conf import settings
from django.conf.urls.static import static
from django.shortcuts import redirect
from django.contrib.auth import views as dj_auth_views
from django.urls import reverse_lazy
from apps.accounts import views as auth_views
from apps.proposals import views as proposal_views
from apps.automation import views as automation_views
from apps.website import views as website_views
from apps.accounts.forms import UserSMTPPasswordResetForm

urlpatterns = [
    path('admin/', admin.site.urls),

    # Authentication entry points
    path('login/', auth_views.login_view, name='login'),
    path('register/', auth_views.register_view, name='register'),
    path('logout/', auth_views.logout_view, name='logout'),

    # Forgot / reset password
    path('password-reset/', dj_auth_views.PasswordResetView.as_view(
        form_class=UserSMTPPasswordResetForm,
        template_name='auth/password_reset_form.html',
        email_template_name='auth/password_reset_email.txt',
        subject_template_name='auth/password_reset_subject.txt',
        success_url=reverse_lazy('password_reset_done'),
    ), name='password_reset'),
    path('password-reset/sent/', dj_auth_views.PasswordResetDoneView.as_view(
        template_name='auth/password_reset_done.html'), name='password_reset_done'),
    path('password-reset/<uidb64>/<token>/', dj_auth_views.PasswordResetConfirmView.as_view(
        template_name='auth/password_reset_confirm.html',
        success_url=reverse_lazy('password_reset_complete'),
    ), name='password_reset_confirm'),
    path('password-reset/complete/', dj_auth_views.PasswordResetCompleteView.as_view(
        template_name='auth/password_reset_complete.html'), name='password_reset_complete'),

    # Core SaaS Modules
    # Root address: the public agency website for visitors, the dashboard for logged-in users
    path('', website_views.root_view, name='root'),
    path('robots.txt', website_views.robots_view),
    path('dashboard/', include('apps.dashboard.urls', namespace='dashboard')),
    path('accounts/', include('apps.accounts.urls', namespace='accounts')),
    path('leads/', include('apps.leads.urls', namespace='leads')),
    path('scanner/', include('apps.scanner.urls', namespace='scanner')),
    path('opportunities/', include('apps.opportunities.urls', namespace='opportunities')),
    path('ai/', include('apps.ai_engine.urls', namespace='ai_engine')),
    path('crm/', include('apps.crm.urls', namespace='crm')),
    path('outreach/', include('apps.outreach.urls', namespace='outreach')),
    path('proposals/', include('apps.proposals.urls', namespace='proposals')),
    path('reports/', include('apps.reports.urls', namespace='reports')),
    path('my-portfolio/', include('apps.portfolio.urls', namespace='portfolio')),
    path('automation/', include('apps.automation.urls', namespace='automation')),
    path('social/', include('apps.social.urls', namespace='social')),
    path('email-marketing/', include('apps.marketing.urls', namespace='marketing')),
    path('m/', include(('apps.marketing.public_urls', 'mpublic'), namespace='mpublic')),
    path('guide/', include('apps.guide.urls', namespace='guide')),
    path('auto-leads/', include('apps.autoleads.urls', namespace='autoleads')),
    path('live-chat/', include('apps.livechat.urls', namespace='livechat')),
    path('chat-api/', include(('apps.livechat.public_urls', 'chatapi'), namespace='chatapi')),
    path('my-website/', include('apps.website.dash_urls', namespace='website')),
    path('media-library/', include('apps.media_library.urls', namespace='media_library')),

    # The public agency website (no login)
    path('site/', include('apps.website.urls', namespace='site')),

    # Public one-click unsubscribe link used in every sequence email
    path('u/<uuid:token>/', automation_views.unsubscribe_view, name='unsubscribe'),

    # Public Interactive Client Proposal Portal
    path('p/<uuid:token>/', proposal_views.public_proposal_view, name='public_proposal'),

    # Public portfolio you share with prospects (no login)
    # (old link, still used in emails already sent: now lands on the new portfolio page)
    path('portfolio/<slug:slug>/', website_views.legacy_portfolio_redirect, name='public_portfolio'),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATICFILES_DIRS[0])
elif getattr(settings, 'SERVE_STATIC', True):
    # DEBUG is off (live server): serve /static/ (admin CSS/JS, custom.css) straight from the app.
    # `insecure=True` makes the staticfiles view work with DEBUG off; it finds files without needing collectstatic.
    from django.contrib.staticfiles.views import serve as _serve_static
    urlpatterns += [re_path(r'^%s(?P<path>.*)$' % settings.STATIC_URL.lstrip('/'), _serve_static, {'insecure': True})]

# Uploaded files (/media/): with DEBUG off Django does not serve them, so every uploaded image (Media Library, logos,
# covers) would show as broken. Serve them from the app unless a web server already does: SERVE_MEDIA=False turns it off.
if not settings.DEBUG and getattr(settings, 'SERVE_MEDIA', True):
    from django.views.static import serve as _serve_media
    urlpatterns += [re_path(r'^%s(?P<path>.*)$' % settings.MEDIA_URL.lstrip('/'), _serve_media, {'document_root': settings.MEDIA_ROOT})]

# Friendly error pages (templates/404.html and templates/500.html) instead of Django's technical pages.
handler404 = 'config.error_views.page_not_found'
handler500 = 'config.error_views.server_error'
