from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils.http import url_has_allowed_host_and_scheme
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.contrib import messages
from django.urls import reverse
from .models import PlatformSettings, User, Workspace, WorkspaceMember, UserSettings
from django.contrib.auth import update_session_auth_hash
from .forms import (
    UserRegistrationForm, UserLoginForm, UserProfileForm, EmailSettingsForm, WhatsAppSettingsForm,
    PlatformSettingsForm, ApiSettingsForm, AgencySettingsForm, ToolBrandingForm, PublicLinksForm, PublicAddressForm, StyledPasswordChangeForm,
)
from apps.ai_engine import llm
from .services import get_user_settings, send_user_email, send_system_email, MailerError, portfolio_link, public_url, public_url_info, is_local_link, base_public_url

def register_view(request):
    if request.user.is_authenticated:
        return redirect('dashboard:index')

    if request.method == 'POST':
        form = UserRegistrationForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data['email'].strip().lower()
            username = email.split('@')[0]
            base_username = username
            counter = 1
            while User.objects.filter(username=username).exists():
                username = f"{base_username}{counter}"
                counter += 1

            # User is created as unapproved by default! Super Admin must approve.
            user = User.objects.create_user(
                username=username,
                email=email,
                password=form.cleaned_data['password'],
                full_name=form.cleaned_data['full_name'],
                role='admin',
                is_approved=False
            )

            # Create default workspace
            workspace_name = f"{user.full_name or username}'s Agency"
            workspace = Workspace.objects.create(
                name=workspace_name,
                owner=user,
                plan='pro'
            )
            WorkspaceMember.objects.create(workspace=workspace, user=user, role='owner')
            UserSettings.objects.create(user=user)

            # Notify Admin about the pending registration
            ps = PlatformSettings.load()
            admin_user = User.objects.filter(is_superuser=True).order_by('id').first()
            notify_to = ps.admin_notification_email or (admin_user.email if admin_user else '')
            if notify_to:
                approve_url = request.build_absolute_uri(reverse('accounts:super_admin'))
                send_system_email(
                    notify_to,
                    f"New Agency Account Pending Approval: {user.full_name or user.email}",
                    f"Hello Admin,\n\nA new agency account has registered and is awaiting your approval:\n\n"
                    f"Name: {user.full_name or username}\n"
                    f"Email: {user.email}\n"
                    f"Workspace: {workspace_name}\n\n"
                    f"Review and approve this account in Super Admin HQ:\n{approve_url}\n",
                )

            return render(request, 'auth/approval_pending.html', {
                'full_name': user.full_name or username,
                'email': user.email
            })
    else:
        form = UserRegistrationForm()

    return render(request, 'auth/register.html', {'form': form})


def login_view(request):
    if request.user.is_authenticated:
        return redirect('dashboard:index')

    if request.method == 'POST':
        form = UserLoginForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data['email'].strip().lower()
            password = form.cleaned_data['password']

            user_obj = User.objects.filter(email__iexact=email).first()
            if user_obj:
                user = authenticate(request, username=user_obj.email, password=password)
                if user is not None:
                    # Super admin check vs unapproved user check
                    if not user.is_superuser and not getattr(user, 'is_approved', False):
                        messages.warning(
                            request,
                            "Approval Pending: Your account has been created and is awaiting Super Admin approval. "
                            "You will be able to sign in once a Super Admin approves your account."
                        )
                        return render(request, 'auth/login.html', {'form': form, 'pending_approval': True})

                    login(request, user)
                    messages.success(request, f"Welcome back, {user.full_name or user.username}!")
                    return redirect('dashboard:index')

            messages.error(request, "Invalid email or password.")
    else:
        form = UserLoginForm()

    return render(request, 'auth/login.html', {'form': form})


@require_POST
def logout_view(request):
    logout(request)
    messages.info(request, "You have been logged out.")
    return redirect('login')


@login_required
def profile_view(request):
    # Profile now lives inside the Settings page.
    return redirect(f"{reverse('accounts:settings')}?tab=profile")



def _backup_context(tab, user):
    """The list of backups for the Backup tab (super admin only)."""
    if tab != 'backup' or not user.is_superuser:
        return {}
    from . import backup
    try:
        return {'backups': backup.list_backups(), 'backup_info': backup.summary(), 'backup_error': ''}
    except backup.BackupError as exc:
        return {'backups': [], 'backup_info': None, 'backup_error': str(exc)}


# One-click looks for Settings > Tool Branding: (name, main color, highlight color)
TOOL_PRESETS = (
    ('LeadRadar', '#4f46e5', '#ff5b26'),
    ('Ocean', '#0369a1', '#06b6d4'),
    ('Emerald', '#047857', '#f59e0b'),
    ('Rose', '#be123c', '#fb923c'),
    ('Violet', '#6d28d9', '#ec4899'),
    ('Slate Pro', '#334155', '#22c55e'),
)

SETTINGS_TABS = ('profile', 'email', 'whatsapp', 'social', 'api', 'agency', 'tool', 'security', 'backup')



def _save_public_address(request, s):
    """Quick change of the website address (domain) from any page; sends the user back to where they were."""
    back = f"{reverse('accounts:settings')}?tab=agency#public-links"
    nxt = request.POST.get('next', '')
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        back = nxt
    if request.POST.get('reset') == '1':
        s.public_base_url = ''
        s.save(update_fields=['public_base_url'])
        messages.success(request, "Your links now use the default address again.")
        return redirect(back)
    form = PublicAddressForm(request.POST)
    if form.is_valid():
        s.public_base_url = form.cleaned_data['public_base_url']
        s.save(update_fields=['public_base_url'])
        messages.success(request, "Link address saved. New links use it right away." if s.public_base_url else "Your links now use the default address again.")
    else:
        messages.error(request, ' '.join(e for errs in form.errors.values() for e in errs) or "That address is not valid.")
    return redirect(back)


@login_required
def settings_view(request):
    user = request.user
    s = get_user_settings(user)
    workspace = Workspace.objects.filter(owner=user).first()
    tab = request.GET.get('tab') or request.POST.get('tab') or 'profile'
    if tab not in SETTINGS_TABS or (tab in ('backup', 'tool') and not user.is_superuser):
        tab = 'profile'

    # Social Media tab (Facebook / Instagram / Meta Ads connection). Imported late: apps.social imports this app.
    from apps.portfolio.views import _workspace as active_workspace
    from apps.social import meta as social_meta
    from apps.social.views import process_connection
    from apps.social.models import MetaConnection
    from apps.social.forms import ConnectionForm
    social_ws = active_workspace(request)
    social_checks = None

    forms_by_tab = {
        'profile': UserProfileForm(instance=user),
        'email': EmailSettingsForm(instance=s),
        'whatsapp': WhatsAppSettingsForm(instance=s),
        'api': ApiSettingsForm(settings_obj=s),
        'agency': AgencySettingsForm(instance=s),
        'tool': ToolBrandingForm(instance=s),
        'security': StyledPasswordChangeForm(user),
        'links': PublicLinksForm(workspace=workspace, settings_obj=s),
        'social': ConnectionForm(instance=MetaConnection.objects.filter(workspace=social_ws).first() or MetaConnection(workspace=social_ws)),
    }

    if request.method == 'POST' and request.POST.get('section') == 'social':
        tab = 'social'
        form, _conn, social_checks, done = process_connection(request, social_ws)
        if done:
            return redirect(f"{request.path}?tab=social")
        forms_by_tab['social'] = form

    elif request.method == 'POST':
        section = request.POST.get('section', tab)
        if section == 'address':
            return _save_public_address(request, s)
        if section not in SETTINGS_TABS + ('links',) or section == 'backup' or (section == 'tool' and not user.is_superuser):
            if section == 'tool' and not user.is_superuser:
                messages.error(request, "Only administrators can configure Tool Branding.")
                return redirect(f"{request.path}?tab=profile")
            section = 'profile'
        tab = 'agency' if section == 'links' else section

        if section == 'links' and request.POST.get('reset') == '1':          # "use the default address"
            s.public_base_url = ''
            s.save(update_fields=['public_base_url'])
            messages.success(request, "Your links now use the default address again.")
            return redirect(f"{request.path}?tab=agency#public-links")

        if section == 'tool' and request.POST.get('reset') == '1':           # "back to the default look"
            from .branding import DEFAULT_ACCENT, DEFAULT_FONT, DEFAULT_PRIMARY
            s.tool_name, s.tool_logo_file, s.tool_logo_url = '', None, ''
            s.tool_primary_color, s.tool_accent_color, s.tool_font_family = DEFAULT_PRIMARY.lower(), DEFAULT_ACCENT.lower(), DEFAULT_FONT
            s.save(update_fields=['tool_name', 'tool_logo_file', 'tool_logo_url', 'tool_primary_color', 'tool_accent_color', 'tool_font_family', 'updated_at'])
            messages.success(request, "The tool is back to its default look.")
            return redirect(f"{request.path}?tab=tool")

        if section == 'profile':
            form = UserProfileForm(request.POST, instance=user)
        elif section == 'email':
            form = EmailSettingsForm(request.POST, instance=s)
        elif section == 'whatsapp':
            form = WhatsAppSettingsForm(request.POST, instance=s)
        elif section == 'api':
            form = ApiSettingsForm(request.POST, settings_obj=s)
        elif section == 'agency':
            form = AgencySettingsForm(request.POST, request.FILES, instance=s)
        elif section == 'tool':
            form = ToolBrandingForm(request.POST, request.FILES, instance=s)
        elif section == 'links':
            form = PublicLinksForm(request.POST, workspace=workspace, settings_obj=s)
        else:
            form = StyledPasswordChangeForm(user, request.POST)

        if form.is_valid():
            if section == 'api':
                cd = form.cleaned_data
                saved_now = []
                s.ai_provider = cd['ai_provider']
                for name, label in (('anthropic', 'Claude'), ('openai', 'OpenAI'), ('gemini', 'Gemini'), ('muse', 'Muse')):
                    if cd.get(f'clear_{name}'):
                        setattr(s, f'{name}_api_key', '')
                        saved_now.append(f"{label} key removed")
                    elif cd.get(f'{name}_api_key'):
                        setattr(s, f'{name}_api_key', cd[f'{name}_api_key'])
                        saved_now.append(f"{label} key saved")
                for name in ('anthropic_model', 'openai_model', 'gemini_model', 'muse_api_endpoint'):
                    setattr(s, name, cd.get(name, ''))
                s.save()
                messages.success(request, "AI settings saved." + (" (" + ", ".join(saved_now) + ")" if saved_now else ""))

                test = request.POST.get('test', '')
                if test in llm.PROVIDERS:
                    ok, text = llm.test_provider(test, user)
                    (messages.success if ok else messages.error)(request, text)
                elif test == 'muse':
                    try:
                        from apps.muse.services.muse_service import MuseService
                        st = MuseService(workspace).get_integration_status()
                        (messages.success if st.get('is_available') else messages.error)(request, "Muse: " + st.get('message', ''))
                    except Exception as exc:
                        messages.error(request, f"Muse check failed: {exc}")
            elif section == 'links':
                if not workspace:
                    messages.error(request, "No workspace found for these links.")
                else:
                    s.public_base_url = form.cleaned_data['public_base_url']
                    s.save(update_fields=['public_base_url'])
                    new_slug = form.cleaned_data['link_name']
                    renamed = new_slug != workspace.slug
                    if renamed:
                        workspace.slug = new_slug
                        workspace.save(update_fields=['slug', 'updated_at'])
                    messages.success(request, "Public links saved." + (" The old link name no longer works, so share the new links." if renamed else ""))
            elif section == 'security':
                user = form.save()
                update_session_auth_hash(request, user)
                messages.success(request, "Password changed successfully.")
            elif section == 'tool':
                form.save()
                messages.success(request, "Tool branding saved. The dashboard uses it right away.")
            else:
                form.save()
                messages.success(request, "Settings saved.")

            if section == 'email' and 'send_test' in request.POST:
                test_to = (request.POST.get('test_to') or '').strip() or request.user.email
                try:
                    validate_email(test_to)
                except ValidationError:
                    test_to = request.user.email
                try:
                    send_user_email(
                        request.user, test_to,
                        "Test email from LeadRadar AI",
                        "Great news: your mailbox is connected. Pitches and proposals you send from LeadRadar "
                        "will now go out from this address.",
                    )
                    messages.success(request, f"Test email sent to {test_to}. Check the inbox (and the spam folder).")
                except MailerError as exc:
                    messages.error(request, str(exc))
            return redirect(f"{request.path}?tab={tab}" + ("#public-links" if section == 'links' else ""))

        forms_by_tab[section] = form

    social_conn = MetaConnection.objects.filter(workspace=social_ws).first()
    context = {
        'tab': tab,
        'profile_form': forms_by_tab['profile'],
        'email_form': forms_by_tab['email'],
        'whatsapp_form': forms_by_tab['whatsapp'],
        'api_form': forms_by_tab['api'],
        'agency_form': forms_by_tab['agency'],
        'tool_form': forms_by_tab['tool'],
        'tool_presets': TOOL_PRESETS,
        'security_form': forms_by_tab['security'],
        'settings_obj': s,
        'ai_status': llm.provider_status(user) if tab == 'api' else [],
        'workspace': workspace,
        'portfolio_url': public_url(request, user, reverse('public_portfolio', args=[workspace.slug])) if workspace else '',
        'site_url': public_url(request, user, reverse('site:home', args=[workspace.slug])) if workspace else '',
        'links_form': forms_by_tab['links'],
        'link_info': public_url_info(request, user),
        'workspace_slug': workspace.slug if workspace else '',
        'local_link_warning': is_local_link(request, user),
        'social_form': forms_by_tab['social'],
        **_backup_context(tab, user),
        'social_conn': social_conn,
        'social_checks': social_checks,
        'graph_version': social_meta.graph_version(),
        'public_base': base_public_url(user),
    }
    return render(request, 'auth/settings.html', context)


@login_required
def switch_workspace_view(request, workspace_id):
    workspace = get_object_or_404(Workspace, id=workspace_id)
    if workspace.owner == request.user or WorkspaceMember.objects.filter(workspace=workspace, user=request.user).exists():
        request.session['active_workspace_id'] = workspace.id
        messages.success(request, f"Switched workspace to {workspace.name}")
    else:
        messages.error(request, "You do not have access to that workspace.")
    return redirect('dashboard:index')


# ==========================================
# 👑 SUPER ADMIN MANAGEMENT PANEL & APPROVALS
# ==========================================

from apps.leads.models import Lead
from apps.scanner.models import WebsiteAudit
from apps.proposals.models import Proposal
from .forms import SuperAdminCreateUserForm

def super_admin_required(view_func):
    """Decorator to restrict access strictly to Super Admin."""
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        if not request.user.is_superuser:
            messages.error(request, "Access Denied: Only Super Administrators can access the User Management panel.")
            return redirect('dashboard:index')
        return view_func(request, *args, **kwargs)
    return _wrapped


def _super_admin_context(platform_form=None):
    all_users = User.objects.all().order_by('-date_joined')
    ps = PlatformSettings.load()
    user_stats = []
    for u in all_users:
        user_stats.append({
            'user': u,
            'workspace': u.owned_workspaces.first(),
            'leads_count': Lead.objects.filter(workspace__owner=u).count(),
            'audits_count': WebsiteAudit.objects.filter(lead__workspace__owner=u).count(),
            'proposals_count': Proposal.objects.filter(lead__workspace__owner=u).count(),
            'won_count': Lead.objects.filter(workspace__owner=u, status='WON').count(),
        })
    return {
        'user_stats': user_stats,
        'total_users': all_users.count(),
        'pending_approvals': all_users.filter(is_approved=False, is_superuser=False).count(),
        'total_leads': Lead.objects.count(),
        'total_audits': WebsiteAudit.objects.count(),
        'total_proposals': Proposal.objects.count(),
        'total_won': Lead.objects.filter(status='WON').count(),
        'create_form': SuperAdminCreateUserForm(),
        'platform_settings': ps,
        'platform_form': platform_form or PlatformSettingsForm(instance=ps),
    }


@super_admin_required
def super_admin_dashboard_view(request):
    return render(request, 'auth/super_admin.html', _super_admin_context())


@super_admin_required
def super_admin_settings_view(request):
    ps = PlatformSettings.load()
    if request.method != 'POST':
        return redirect(f"{reverse('accounts:super_admin')}?tab=settings")

    form = PlatformSettingsForm(request.POST, instance=ps)
    if form.is_valid():
        form.save()
        if 'send_test' in request.POST:
            test_to = (request.POST.get('test_to') or '').strip() or ps.admin_notification_email or request.user.email
            try:
                validate_email(test_to)
            except ValidationError:
                test_to = request.user.email
            try:
                send_system_email(
                    test_to,
                    "Platform System Email Test — LeadRadar AI",
                    "Success! Your Admin System Email is configured. Password resets and new agency approval alerts will now be delivered from this mailbox.",
                    raise_on_error=True,
                )
                messages.success(request, f"Admin settings saved & test email sent to {test_to}.")
            except MailerError as exc:
                messages.error(request, str(exc))
        else:
            messages.success(request, "Admin system settings saved.")
        return redirect(f"{reverse('accounts:super_admin')}?tab=settings")

    messages.error(request, "Please fix the highlighted errors in Admin Settings.")
    ctx = _super_admin_context(platform_form=form)
    ctx['active_admin_tab'] = 'settings'
    return render(request, 'auth/super_admin.html', ctx)


@super_admin_required
@require_POST
def super_admin_approve_user_view(request, user_id):
    target = get_object_or_404(User, id=user_id)
    target.is_approved = True
    target.save(update_fields=['is_approved'])
    login_url = request.build_absolute_uri(reverse('login'))
    send_system_email(
        target.email,
        "Your Agency Account Has Been Approved — LeadRadar AI",
        f"Hello {target.full_name or target.username},\n\n"
        f"Great news! Your LeadRadar AI account ({target.email}) has been approved by the Super Admin.\n\n"
        f"You can now sign in to your dashboard here:\n{login_url}\n",
    )
    messages.success(request, f"User {target.email} ({target.full_name or target.username}) has been APPROVED! They can now log in.")
    return redirect('accounts:super_admin')


@super_admin_required
@require_POST
def super_admin_reject_user_view(request, user_id):
    target = get_object_or_404(User, id=user_id)
    if target == request.user:
        messages.error(request, "You cannot suspend your own superuser account.")
        return redirect('accounts:super_admin')
    target.is_approved = False
    target.save(update_fields=['is_approved'])
    messages.warning(request, f"User {target.email} access has been SUSPENDED / UNAPPROVED.")
    return redirect('accounts:super_admin')


@super_admin_required
@require_POST
def super_admin_toggle_admin_view(request, user_id):
    target = get_object_or_404(User, id=user_id)
    if target == request.user:
        messages.error(request, "You cannot remove your own Super Admin status.")
        return redirect('accounts:super_admin')
    target.is_superuser = not target.is_superuser
    target.is_staff = target.is_superuser
    target.save(update_fields=['is_superuser', 'is_staff'])
    status_str = "granted Super Admin" if target.is_superuser else "revoked Super Admin"
    messages.success(request, f"User {target.email} has been {status_str}.")
    return redirect('accounts:super_admin')


@super_admin_required
@require_POST
def super_admin_delete_user_view(request, user_id):
    target = get_object_or_404(User, id=user_id)
    if target == request.user:
        messages.error(request, "You cannot delete your own account.")
        return redirect('accounts:super_admin')
    email = target.email
    target.delete()
    messages.success(request, f"User {email} and associated data were removed.")
    return redirect('accounts:super_admin')


@super_admin_required
def super_admin_create_user_view(request):
    if request.method == 'POST':
        form = SuperAdminCreateUserForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data['email']
            username = email.split('@')[0]
            base_username = username
            counter = 1
            while User.objects.filter(username=username).exists():
                username = f"{base_username}{counter}"
                counter += 1

            is_appr = form.cleaned_data['is_approved']
            is_super = form.cleaned_data['is_superuser']

            user = User.objects.create_user(
                username=username,
                email=email,
                password=form.cleaned_data['password'],
                full_name=form.cleaned_data['full_name'],
                role=form.cleaned_data['role'],
                is_approved=is_appr,
                is_superuser=is_super,
                is_staff=is_super
            )

            # Create default workspace
            workspace_name = f"{user.full_name or username}'s Agency"
            workspace = Workspace.objects.create(name=workspace_name, owner=user, plan='pro')
            WorkspaceMember.objects.create(workspace=workspace, user=user, role='owner')
            UserSettings.objects.create(user=user)

            messages.success(request, f"New user {user.email} successfully created! (Approved: {is_appr})")
        else:
            for field, errs in form.errors.items():
                for e in errs:
                    messages.error(request, f"{field.title()}: {e}")
    return redirect('accounts:super_admin')

