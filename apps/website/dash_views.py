"""Dashboard screens where the owner manages the public website (everything is per workspace / per owner)."""
import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.accounts.services import get_user_settings, public_url
from apps.portfolio.views import _workspace

from .forms import CaseStudyForm, ServiceForm, SiteSettingsForm
from .google_fonts import CATEGORIES, GOOGLE_FONTS
from .models import CaseStudy, Inquiry, Service, SiteSettings
from .security import is_public_url
from .starter import load_starter


# (tab key, label, icon, public page shown in the live preview, [(group title, [fields])])
def _fonts_payload():
    """Compact list of every Google font for the searchable picker: names, category index and real weights."""
    cats = [key for key, _label in CATEGORIES]
    return {'cats': [[key, label] for key, label in CATEGORIES],
            'fonts': [[name, cats.index(cat) if cat in cats else 0, weights] for name, (cat, weights) in GOOGLE_FONTS.items()]}


SETTINGS_TABS = [
    ('home', 'Home page', 'home', 'home', [
        ('Hero (top of the home page)', ['hero_badge', 'hero_title', 'hero_highlight', 'hero_subtitle', 'cta_text', 'tech_stack']),
        ('Numbers (real only - 0 hides)', ['stat_projects', 'stat_clients', 'stat_years', 'stat_countries']),
    ]),
    ('about', 'About us', 'users', 'about', [
        ('About us', ['about_title', 'about_body', 'mission', 'vision', 'why_choose_us', 'process_steps']),
    ]),
    ('contact', 'Contact & social', 'mail', 'contact', [
        ('Contact details', ['contact_email', 'contact_phone', 'whatsapp_number', 'address', 'working_hours']),
        ('Social links', ['linkedin_url', 'facebook_url', 'instagram_url', 'github_url', 'youtube_url']),
    ]),
    ('branding', 'Branding', 'palette', 'home', [
        ('Logo & site title', ['site_title', 'show_site_name', 'logo_file', 'favicon_file', 'logo_height']),
        ('Colours', ['brand_color', 'accent_color', 'heading_color', 'text_color']),
        ('Fonts & sizes', ['heading_font', 'body_font', 'heading_size', 'body_size']),
    ]),
    ('seo', 'Google / SEO', 'search', 'home', [
        ('Search results', ['seo_title', 'seo_description']),
    ]),
    ('publish', 'Publishing', 'rocket', 'home', [
        ('Publishing & inquiries', ['is_published', 'is_primary', 'notify_owner', 'auto_reply_enabled']),
        ('Live chat', ['chat_enabled', 'chat_greeting']),
    ]),
]
SETTINGS_TAB_KEYS = [t[0] for t in SETTINGS_TABS]


def _bound_tabs(form):
    """The settings tabs with real form fields (in the order listed) instead of field names."""
    return [(key, label, icon, page, [(title, [form[n] for n in names if n in form.fields]) for title, names in groups])
            for key, label, icon, page, groups in SETTINGS_TABS]


def _sections(form, spec):
    """Group a form's fields into titled cards. spec: [(title, lucide icon, note, [field names], columns, [full-width names])]."""
    out = []
    for title, icon, note, names, cols, *rest in spec:
        out.append({'title': title, 'icon': icon, 'note': note, 'cols': cols, 'wide': list(rest[0]) if rest else [],
                    'fields': [form[n] for n in names if n in form.fields]})
    return out


CASE_MAIN = [
    ('The project', 'briefcase', 'Who it was for and what it was.', ['title', 'client_name', 'industry', 'service', 'live_url', 'summary'], 2, ['title', 'summary']),
    ('The story', 'book-open', 'Problem, what you built and the real result. Use the toolbar for headings and lists.', ['challenge', 'solution', 'results'], 1),
    ('Proof', 'trending-up', 'Numbers and tools make a case study believable.', ['metrics', 'technologies'], 1),
    ('Client feedback', 'quote', 'Only real feedback from the client.', ['testimonial', 'testimonial_author'], 1),
]
CASE_SIDE = [
    ('Publishing', 'rocket', 'Control where this case study shows up.', ['is_published', 'is_featured', 'sort_order'], 1),
    ('Cover image', 'image', 'Shown on the card and at the top of the page.', ['cover_image', 'cover_url'], 1),
]
SERVICE_MAIN = [
    ('The service', 'briefcase', 'What you offer, in a line for the cards.', ['title', 'icon', 'short_description'], 2, ['short_description']),
    ('Full details', 'file-text', 'Shown on the service page.', ['description', 'features'], 1),
    ('Price and time', 'wallet', 'Optional. Leave empty to hide.', ['starting_price', 'turnaround'], 2),
]
SERVICE_SIDE = [
    ('Publishing', 'rocket', 'Control where this service shows up.', ['is_published', 'is_featured', 'sort_order'], 1),
]


def _js(value):
    """JSON that is safe to print inside a <script> block."""
    return json.dumps(value).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')


def _preview_pages(ws):
    slug = ws.slug
    return [
        ('home', 'Home', reverse('site:home', args=[slug])),
        ('about', 'About', reverse('site:about', args=[slug])),
        ('services', 'Services', reverse('site:services', args=[slug])),
        ('portfolio', 'Portfolio', reverse('site:portfolio', args=[slug])),
        ('cases', 'Case studies', reverse('site:case_studies', args=[slug])),
        ('contact', 'Contact', reverse('site:contact', args=[slug])),
    ]


def _pages(request, ws):
    """Every public page with a link to view it and a link to the screen where its content is edited."""
    slug = ws.slug
    settings_url = reverse('website:settings')
    return [
        {'name': 'Home', 'icon': 'home', 'view': reverse('site:home', args=[slug]), 'edit': f'{settings_url}?tab=home',
         'note': 'Hero, buttons, technologies, numbers'},
        {'name': 'About us', 'icon': 'users', 'view': reverse('site:about', args=[slug]), 'edit': f'{settings_url}?tab=about',
         'note': 'Story (text editor), mission, values, process'},
        {'name': 'Services', 'icon': 'briefcase', 'view': reverse('site:services', args=[slug]), 'edit': reverse('website:services'),
         'note': 'Add, edit and order services (text editor)'},
        {'name': 'Portfolio', 'icon': 'layers', 'view': reverse('site:portfolio', args=[slug]), 'edit': f"{reverse('portfolio:list')}?tab=projects",
         'note': 'Live projects, client reviews and FAQs'},
        {'name': 'Case studies', 'icon': 'book-open-check', 'view': reverse('site:case_studies', args=[slug]), 'edit': reverse('website:cases'),
         'note': 'Problem, solution and result (text editor)'},
        {'name': 'Contact', 'icon': 'mail', 'view': reverse('site:contact', args=[slug]), 'edit': f'{settings_url}?tab=contact',
         'note': 'Email, phone, WhatsApp, address, hours'},
    ]


def _site(ws):
    return SiteSettings.objects.filter(workspace=ws).first()


def _make_primary_exclusive(site):
    if site.is_primary:
        SiteSettings.objects.exclude(pk=site.pk).filter(is_primary=True).update(is_primary=False)


@login_required
def overview_view(request):
    ws = _workspace(request)
    site = _site(ws)
    ctx = {'ws': ws, 'site': site}
    if site:
        ctx.update({
            'site_link': public_url(request, request.user, reverse('site:home', args=[ws.slug])),
            'services_count': Service.objects.filter(workspace=ws).count(),
            'cases_count': CaseStudy.objects.filter(workspace=ws).count(),
            'new_inquiries': Inquiry.objects.filter(workspace=ws, status='NEW').count(),
            'total_inquiries': Inquiry.objects.filter(workspace=ws).count(),
            'recent': Inquiry.objects.filter(workspace=ws)[:5],
            'portfolio_count': ws.portfolio_items.count(),
            'agency': get_user_settings(request.user),
            'pages': _pages(request, ws),
        })
    return render(request, 'website_admin/overview.html', ctx)


@login_required
@require_POST
def start_view(request):
    ws = _workspace(request)
    site, made = load_starter(ws, get_user_settings(request.user))
    if not SiteSettings.objects.filter(is_primary=True).exists():
        site.is_primary = True
        site.save(update_fields=['is_primary'])
    messages.success(request, f'Your website is ready. {made} starter services added - edit them any time.')
    return redirect('website:overview')


@login_required
@require_POST
def toggle_view(request):
    ws = _workspace(request)
    site = get_object_or_404(SiteSettings, workspace=ws)
    site.is_published = not site.is_published
    site.save(update_fields=['is_published'])
    messages.success(request, 'Website is now live.' if site.is_published else 'Website is now hidden from visitors.')
    return redirect('website:overview')


@login_required
def settings_view(request):
    ws = _workspace(request)
    site = _site(ws)
    if site is None:
        return redirect('website:overview')
    tab = request.POST.get('tab') or request.GET.get('tab') or 'home'
    tab = tab if tab in SETTINGS_TAB_KEYS else 'home'
    if request.method == 'POST':
        form = SiteSettingsForm(request.POST, request.FILES, instance=site)
        if form.is_valid():
            site = form.save()
            _make_primary_exclusive(site)
            messages.success(request, 'Saved. The preview on the right shows your live website.')
            return redirect(f"{reverse('website:settings')}?tab={tab}")
        for key, _label, _icon, _page, groups in SETTINGS_TABS:      # jump to the tab that has the error
            if any(f in form.errors for _t, names in groups for f in names):
                tab = key
                break
    else:
        form = SiteSettingsForm(instance=site)
    previews = _preview_pages(ws)
    default_page = next(t[3] for t in SETTINGS_TABS if t[0] == tab)
    return render(request, 'website_admin/settings.html', {
        'form': form, 'site': site, 'tabs': _bound_tabs(form), 'tab': tab, 'previews': previews,
        'preview_default': default_page, 'agency': get_user_settings(request.user),
        'tab_pages_json': _js({t[0]: t[3] for t in SETTINGS_TABS}),
        'preview_urls_json': _js({key: url for key, _label, url in previews}),
        'fonts_json': _js(_fonts_payload())})


# --- Services -----------------------------------------------------------------------------------
@login_required
def services_view(request):
    ws = _workspace(request)
    return render(request, 'website_admin/services.html', {'services': Service.objects.filter(workspace=ws), 'site': _site(ws)})


@login_required
def service_edit_view(request, pk=None):
    ws = _workspace(request)
    service = get_object_or_404(Service, pk=pk, workspace__owner=request.user) if pk else None
    form = ServiceForm(request.POST or None, instance=service)
    if request.method == 'POST' and form.is_valid():
        obj = form.save(commit=False)
        obj.workspace = obj.workspace if service else ws
        obj.save()
        messages.success(request, f"Service '{obj.title}' saved.")
        return redirect('website:services')
    return render(request, 'website_admin/form.html', {
        'form': form, 'title': 'Edit service' if service else 'Add service', 'back': reverse('website:services'),
        'back_label': 'Back to Services', 'icon': 'briefcase',
        'main_sections': _sections(form, SERVICE_MAIN), 'side_sections': _sections(form, SERVICE_SIDE), 'help': 'Services appear on the Home page, the Services page and in the website menu.'})


@login_required
@require_POST
def service_delete_view(request, pk):
    get_object_or_404(Service, pk=pk, workspace__owner=request.user).delete()
    messages.success(request, 'Service deleted.')
    return redirect('website:services')


# --- Case studies ------------------------------------------------------------------------------
@login_required
def cases_view(request):
    ws = _workspace(request)
    return render(request, 'website_admin/cases.html', {'cases': CaseStudy.objects.filter(workspace=ws), 'site': _site(ws)})


@login_required
def case_edit_view(request, pk=None):
    ws = _workspace(request)
    case = get_object_or_404(CaseStudy, pk=pk, workspace__owner=request.user) if pk else None
    form = CaseStudyForm(request.POST or None, request.FILES or None, instance=case, workspace=case.workspace if case else ws)
    if request.method == 'POST' and form.is_valid():
        obj = form.save(commit=False)
        obj.workspace = obj.workspace if case else ws
        obj.save()
        messages.success(request, f"Case study '{obj.title}' saved.")
        return redirect('website:cases')
    return render(request, 'website_admin/form.html', {
        'form': form, 'title': 'Edit case study' if case else 'Add case study', 'back': reverse('website:cases'),
        'back_label': 'Back to Case Studies', 'multipart': True, 'icon': 'book-open-check',
        'main_sections': _sections(form, CASE_MAIN), 'side_sections': _sections(form, CASE_SIDE),
        'help': 'Tell the story: problem, what you built, and the real result. Only publish real client work.'})


@login_required
@require_POST
def case_delete_view(request, pk):
    get_object_or_404(CaseStudy, pk=pk, workspace__owner=request.user).delete()
    messages.success(request, 'Case study deleted.')
    return redirect('website:cases')


# --- Inquiries ---------------------------------------------------------------------------------
@login_required
def inquiries_view(request):
    ws = _workspace(request)
    qs = Inquiry.objects.filter(workspace=ws).select_related('lead', 'service')
    status = request.GET.get('status', '')
    if status in dict(Inquiry.STATUS_CHOICES):
        qs = qs.filter(status=status)
    page = Paginator(qs, 20).get_page(request.GET.get('page'))
    return render(request, 'website_admin/inquiries.html', {
        'page': page, 'status': status, 'statuses': Inquiry.STATUS_CHOICES,
        'new_count': Inquiry.objects.filter(workspace=ws, status='NEW').count(), 'site': _site(ws)})


@login_required
@require_POST
def inquiry_action_view(request, pk):
    inquiry = get_object_or_404(Inquiry, pk=pk, workspace__owner=request.user)
    action = request.POST.get('action', '')
    if action in ('contacted', 'closed', 'new'):
        inquiry.status = action.upper()
        inquiry.save(update_fields=['status'])
        messages.success(request, f'Marked as {inquiry.get_status_display().lower()}.')
    elif action == 'audit':
        lead = inquiry.lead
        if not lead or not lead.website:
            messages.error(request, 'This visitor did not give a website address.')
        elif not is_public_url(lead.website):
            messages.error(request, 'That address is not a public website, so it was not scanned.')
        else:
            from apps.scanner.services import scan_lead_website
            scan_lead_website(lead)
            messages.success(request, 'Audit finished. Open the lead to see the findings.')
    elif action == 'delete':
        inquiry.delete()
        messages.success(request, 'Inquiry deleted.')
    return redirect('website:inquiries')
