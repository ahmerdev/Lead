from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from apps.accounts.models import Workspace
from apps.accounts.services import get_user_settings


def setup_checklist(user):
    """Which of the things the system needs are already configured for this user.

    Returns a list of dicts: label, done, hint, url_name. Read-only, never raises.
    """
    from django.urls import reverse
    cfg = get_user_settings(user)
    workspaces = Workspace.objects.filter(owner=user)

    smtp_ok = bool(cfg.smtp_host and cfg.smtp_username and cfg.smtp_password_enc)
    url_ok = bool((cfg.public_base_url or '').strip())
    default_footer = type(cfg)._meta.get_field('email_footer').default
    footer = (cfg.email_footer or '').strip()
    footer_ok = bool(footer) and footer != (default_footer or '').strip()

    try:
        from apps.website.models import SiteSettings
        site = SiteSettings.objects.filter(workspace__in=workspaces).first()
        site_ok = bool(site and site.is_published)
    except Exception:  # pragma: no cover - defensive, the page must always render
        site_ok = False
    try:
        from apps.social.models import MetaConnection
        meta_ok = MetaConnection.objects.filter(workspace__in=workspaces).exclude(access_token_enc='').exists()
    except Exception:  # pragma: no cover
        meta_ok = False

    try:
        from apps.ai_engine import llm
        ai_ok = bool(llm.available_providers(user))
    except Exception:  # pragma: no cover
        ai_ok = False

    settings_url = reverse('accounts:settings')
    return [
        {'label': 'Email (SMTP) connected', 'done': smtp_ok, 'url': settings_url,
         'hint': 'Nothing can be sent without it. In Settings add your Gmail / Outlook / Zoho SMTP details (use an app password).'},
        {'label': 'Public site URL set', 'done': url_ok, 'url': settings_url,
         'hint': 'Unsubscribe, proposal and website links are built from this address (for example https://lead.bytescentral.com).'},
        {'label': 'Footer with business name + address', 'done': footer_ok, 'url': settings_url,
         'hint': 'Go beyond the default opt-out line: add your business name and postal address. The system does not force it, but many countries (for example under US CAN-SPAM) require an address in bulk email.'},
        {'label': 'Agency website published', 'done': site_ok, 'url': reverse('website:overview'),
         'hint': 'Live chat and the "visit our website" link in your emails point to it.'},
        {'label': 'AI connected (optional)', 'done': ai_ok, 'url': settings_url + '?tab=api',
         'hint': 'Connect Claude, ChatGPT or Gemini in Settings, AI Connection, for better pitch emails, lead research and reply suggestions. Without it the built-in templates are used.'},
        {'label': 'Facebook/Instagram connected (optional)', 'done': meta_ok, 'url': reverse('social:posts'),
         'hint': 'Only needed for social posting and ads. Everything else works without Meta.'},
    ]


NAV = [
    ('start', 'Start here'), ('flow', 'Flow chart'), ('sources', 'Where leads come from'), ('ai', 'AI'), ('tools', 'Which tool when'),
    ('who', 'Who gets the email'), ('inbox', 'Replies & Live Chat'), ('replies', 'Reply → proposal'), ('kanban', 'Kanban concept'),
    ('routine', 'Daily routine'), ('setup', 'Setup checklist'), ('safety', 'Honest limits'),
]


@login_required
def guide_view(request):
    checklist = setup_checklist(request.user)
    return render(request, 'guide/guide.html', {
        'nav': NAV,
        'checklist': checklist,
        'checklist_done': sum(1 for c in checklist if c['done']),
    })
