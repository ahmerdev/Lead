from .models import Workspace

def workspace_context(request):
    """
    Context processor to provide the active workspace across all templates.
    """
    if not request.user.is_authenticated:
        return {'current_workspace': None}

    workspace = None
    # Check if workspace_id in session
    workspace_id = request.session.get('active_workspace_id')
    if workspace_id:
        workspace = Workspace.objects.filter(id=workspace_id, owner=request.user).first()
        if not workspace:
            workspace = Workspace.objects.filter(id=workspace_id, memberships__user=request.user).first()

    if not workspace:
        # Default to first owned workspace or create default one
        workspace = Workspace.objects.filter(owner=request.user).first()
        if not workspace:
            # Create default workspace for user
            workspace_name = f"{request.user.full_name or request.user.username}'s Workspace"
            workspace = Workspace.objects.create(
                name=workspace_name,
                owner=request.user,
                plan='pro'
            )
        request.session['active_workspace_id'] = workspace.id

    return {
        'current_workspace': workspace,
    }


# ---------------------------------------------------------------------------
# Navigation: ONE list feeds the desktop sidebar and the mobile menu, so they can never drift apart.
# Each item: (label, lucide icon, url name, app_name it belongs to, url names it is active for, url names it is NOT active for).
# An item whose URL name cannot be reversed is skipped instead of breaking every page.
# ---------------------------------------------------------------------------
_SEARCH_PAGES = ('searches', 'search_create', 'search_action')
_APPROVAL_PAGES = ('approvals', 'approve_all', 'approval_action')
_REPLY_PAGES = ('replies', 'check_replies')
_TEMPLATE_PAGES = ('templates_list', 'template_create', 'template_edit', 'template_delete')

NAV_GROUPS = (
    ('', (
        ('dashboard', 'Overview Dashboard', 'layout-grid', 'dashboard:index', 'dashboard', (), ()),
    )),
    ('Find Clients', (
        ('worldwide', 'Worldwide Lead Search', 'globe', 'leads:find_leads', 'leads', ('find_leads',), ()),
        ('gap', 'Website Gap Finder', 'target', 'leads:gap_finder', 'leads', ('gap_finder',), ()),
        ('maps', 'Auto Lead Agent (Maps)', 'bot', 'autoleads:dashboard', 'autoleads', (), ()),
        ('daily', 'Daily Searches', 'timer', 'automation:searches', 'automation', _SEARCH_PAGES, ()),
    )),
    ('Leads & Research', (
        ('leads', 'All Prospects', 'users', 'leads:list', 'leads', (), ('find_leads', 'gap_finder')),
        ('audits', 'Website Audits', 'scan', 'scanner:index', 'scanner', (), ()),
        ('opps', 'Opportunities', 'lightbulb', 'opportunities:index', 'opportunities', (), ()),
        ('reports', 'Reports', 'trending-up', 'reports:index', 'reports', (), ()),
    )),
    ('CRM & Outreach', (
        ('kanban', 'Sales Kanban', 'kanban', 'crm:kanban', 'crm', (), ()),
        ('approvals', 'Email Approvals', 'shield-check', 'automation:approvals', 'automation', _APPROVAL_PAGES, ()),
        ('replies', 'Replies', 'message-square', 'automation:replies', 'automation', _REPLY_PAGES, ()),
        ('sequences', 'Auto Sequences', 'repeat', 'automation:sequences', 'automation', (),
         _SEARCH_PAGES + _APPROVAL_PAGES + _REPLY_PAGES),
        ('inbox', 'Communications Inbox', 'mail', 'outreach:inbox', 'outreach', ('inbox',), ()),
        ('campaigns', 'Campaigns', 'send', 'outreach:campaigns', 'outreach',
         ('campaigns', 'create_campaign', 'detail', 'mark_sent'), ()),
        ('templates', 'Email Templates', 'file-text', 'outreach:templates_list', 'outreach', _TEMPLATE_PAGES, ()),
        ('pitches', 'AI Pitches', 'sparkles', 'ai_engine:pitches_list', 'ai_engine', ('pitches_list',), ()),
        ('proposals', 'Client Proposals', 'file-check-2', 'proposals:list', 'proposals', (), ()),
        ('marketing', 'Email Marketing', 'mails', 'marketing:list', 'marketing', (), ()),
    )),
    ('Workspace', (
        ('portfolio', 'Agency Portfolio', 'layers', 'website:overview', ('portfolio', 'website'), (), ()),
        ('social', 'Social & Ads', 'megaphone', 'social:posts', 'social', (), ()),
        ('media', 'Media Library', 'images', 'media_library:index', 'media_library', (), ()),
        ('livechat', 'Live Chat', 'message-circle', 'livechat:inbox', 'livechat', (), ()),
        ('settings', 'Settings & Branding', 'settings', 'accounts:settings', 'accounts', ('settings',), ()),
    )),
)

_ADMIN_ITEM = ('superadmin', 'Super Admin HQ', 'shield-alert', 'accounts:super_admin', 'accounts',
               ('super_admin',), ())


def _is_active(match, apps, urls, exclude):
    if match is None:
        return False
    apps = (apps,) if isinstance(apps, str) else apps
    if match.app_name not in apps:
        return False
    if urls and match.url_name not in urls:
        return False
    return match.url_name not in exclude


def build_nav(match, is_superuser=False):
    """The grouped menu for the page described by `match` (a ResolverMatch or None)."""
    from django.urls import NoReverseMatch, reverse
    groups = []
    for title, items in NAV_GROUPS:
        entries = []
        for key, label, icon, url_name, apps, urls, exclude in items:
            try:
                url = reverse(url_name)
            except NoReverseMatch:
                continue
            entries.append({'key': key, 'label': label, 'icon': icon, 'url': url,
                            'active': _is_active(match, apps, urls, exclude), 'admin': False})
        if title == 'Workspace' and is_superuser:
            key, label, icon, url_name, apps, urls, exclude = _ADMIN_ITEM
            try:
                entries.append({'key': key, 'label': label, 'icon': icon, 'url': reverse(url_name),
                                'active': _is_active(match, apps, urls, exclude), 'admin': True})
            except NoReverseMatch:
                pass
        if entries:
            groups.append({'title': title, 'items': entries})
    return groups


def nav_context(request):
    if not request.user.is_authenticated:
        from .branding import tool_brand
        return {'tool_brand': tool_brand(None)}      # the default look: pages that extend base.html still get their colours
    from .services import get_user_settings, whatsapp_link
    from .branding import tool_brand
    from .models import PlatformSettings, User, UserSettings
    user_settings = get_user_settings(request.user)
    brand_settings = user_settings
    if not request.user.is_superuser:
        admin_user = User.objects.filter(is_superuser=True).order_by('id').first()
        if admin_user:
            brand_settings = get_user_settings(admin_user)
    ps = PlatformSettings.load()
    help_number = '' if request.user.is_superuser else ps.help_whatsapp_number
    return {
        # Tool branding (this dashboard's own name, logo, colours and font), separate from the portfolio branding.
        'tool_brand': tool_brand(brand_settings, {key for key, _ in UserSettings.FONT_CHOICES}),
        'nav_groups': build_nav(getattr(request, 'resolver_match', None), request.user.is_superuser),
        # Super Admin Settings > Help Center WhatsApp number (shown to members only, hidden for Super Admin).
        'help_whatsapp_url': whatsapp_link(help_number),
    }
