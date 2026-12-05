"""Public (no login) pages of the agency website."""
import json
import re

from django.http import Http404, HttpResponse
from django.utils.safestring import mark_safe
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.gzip import gzip_page

from apps.accounts.models import Workspace
from apps.accounts.services import get_user_settings, whatsapp_link

from . import security
from .forms import InquiryForm
from .google_fonts import GOOGLE_FONTS
from .models import CaseStudy, Inquiry, Service, SiteSettings
from .services import create_inquiry

COLOUR_RE = re.compile(r'^#[0-9a-fA-F]{3,8}$')
# Every Google font is allowed; the name ends up in a URL and a <style> block, so only known families pass.
FONT_WHITELIST = set(GOOGLE_FONTS) | {name for name, _ in SiteSettings.FONT_CHOICES}
WANTED_WEIGHTS = (400, 500, 600, 700, 800)


def _font_weights(font):
    """Weights to request. Google rejects the whole request when one weight does not exist, so use real ones only."""
    info = GOOGLE_FONTS.get(font)
    if not info:
        return '400;500;600;700'
    have = sorted({int(w) for w in info[1].split(',') if w.strip().isdigit()})
    use = [w for w in WANTED_WEIGHTS if w in have] or have[:1] or [400]
    return ';'.join(str(w) for w in use)


def _colour(value, default):
    """Brand colours are typed by the user and end up inside a <style> block: accept only real hex colours."""
    value = (value or '').strip()
    return value if COLOUR_RE.match(value) else default


def _font_query(*fonts):
    """One Google Fonts URL fragment for the (at most two) fonts the site uses."""
    parts = []
    for font in dict.fromkeys(fonts):
        parts.append(f"{font.replace(' ', '+')}:wght@{_font_weights(font)}")
    return '&family='.join(parts)


def _load(request, slug):
    workspace = get_object_or_404(Workspace, slug=slug)
    site = SiteSettings.objects.filter(workspace=workspace).first()
    owner_preview = request.user.is_authenticated and request.user.pk == workspace.owner_id
    if site is None or not (site.is_published or owner_preview):
        raise Http404('This website is not available.')
    return workspace, site, owner_preview


def _js(value):
    """JSON that is safe to print inside a <script> block."""
    out = json.dumps(value).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    out = out.replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')
    return mark_safe(out)            # without mark_safe Django prints &quot; and the whole script breaks


def _context(request, workspace, site, owner_preview, **extra):
    agency = get_user_settings(workspace.owner)
    body_font = site.body_font if site.body_font in FONT_WHITELIST else (
        agency.font_family if agency.font_family in FONT_WHITELIST else 'Plus Jakarta Sans')
    heading_font = site.heading_font if site.heading_font in FONT_WHITELIST else 'Space Grotesk'
    whatsapp_number = site.whatsapp_number or agency.whatsapp_number
    agency_name = site.site_title or agency.display_agency_name
    logo_url = ''
    if site.logo_file:
        try:
            logo_url = site.logo_file.url
        except ValueError:
            logo_url = ''
    logo_url = logo_url or agency.get_logo
    favicon_url = ''
    if site.favicon_file:
        try:
            favicon_url = site.favicon_file.url
        except ValueError:
            favicon_url = ''
    ctx = {
        'workspace': workspace, 'slug': workspace.slug, 'site': site, 'agency': agency, 'agency_name': agency_name,
        'owner_preview': owner_preview and not site.is_published,
        'brand': _colour(site.brand_color, '') or _colour(agency.brand_color, '#6366f1'),
        'accent': _colour(site.accent_color, '') or _colour(agency.accent_color, '#06b6d4'),
        'body_font': body_font, 'heading_font': heading_font, 'font_query': _font_query(body_font, heading_font),
        'heading_scale': round(max(36, min(96, site.heading_size or 70)) / 70, 3),
        'body_size': max(14, min(20, site.body_size or 16)),
        'heading_color': _colour(site.heading_color, ''), 'text_color': _colour(site.text_color, ''),
        'show_site_name': site.show_site_name,
        'logo_height': max(20, min(120, site.logo_height or 36)),
        'logo_url': logo_url, 'favicon_url': favicon_url or logo_url,
        'nav_services': list(Service.objects.filter(workspace=workspace, is_published=True)),
        'contact_email': site.contact_email or agency.reply_to or workspace.owner.email,
        'whatsapp_number': whatsapp_number,
        'whatsapp_url': whatsapp_link(whatsapp_number, f'Hi {agency_name}, I found your website and would like to discuss a project.'),
        'has_case_studies': CaseStudy.objects.filter(workspace=workspace, is_published=True).exists(),
        'page_title': site.seo_title or f'{agency_name} - Websites, Software, Apps & SEO',
        'page_description': site.seo_description or site.hero_subtitle[:160],
        'canonical': request.build_absolute_uri(request.path),
        'chat_enabled': site.chat_enabled,
        'chat_slug_json': _js(workspace.slug),
        'chat_greeting_json': _js(site.chat_greeting or f'Hi! Welcome to {agency_name}. How can we help you today?'),
    }
    ctx.update(extra)
    return ctx


@xframe_options_sameorigin
@gzip_page
def home_view(request, slug):
    workspace, site, preview = _load(request, slug)
    from apps.portfolio.models import PortfolioFAQ, PortfolioItem, PortfolioTestimonial
    services = list(Service.objects.filter(workspace=workspace, is_published=True))
    testimonials = list(PortfolioTestimonial.objects.filter(workspace=workspace, is_published=True)[:6])
    return render(request, 'website/home.html', _context(
        request, workspace, site, preview,
        services=[s for s in services if s.is_featured] or services,
        case_studies=list(CaseStudy.objects.filter(workspace=workspace, is_published=True, is_featured=True)[:3]),
        projects=list(PortfolioItem.objects.filter(workspace=workspace, is_published=True)[:6]),
        testimonials=testimonials,
        faqs=list(PortfolioFAQ.objects.filter(workspace=workspace, is_published=True)[:6]),
    ))


def root_view(request):
    """The root address: visitors see the primary agency website, logged-in users go to their dashboard."""
    if not request.user.is_authenticated:
        site = SiteSettings.objects.filter(is_published=True, is_primary=True).select_related('workspace').first()
        if site:
            return home_view(request, site.workspace.slug)
    return redirect('dashboard:index')


@xframe_options_sameorigin
@gzip_page
def about_view(request, slug):
    workspace, site, preview = _load(request, slug)
    from apps.portfolio.models import PortfolioTestimonial
    return render(request, 'website/about.html', _context(
        request, workspace, site, preview,
        page_title=f'About us - {get_user_settings(workspace.owner).display_agency_name}',
        testimonials=list(PortfolioTestimonial.objects.filter(workspace=workspace, is_published=True)[:3]),
    ))


@xframe_options_sameorigin
@gzip_page
def services_view(request, slug):
    workspace, site, preview = _load(request, slug)
    return render(request, 'website/services.html', _context(
        request, workspace, site, preview, services=list(Service.objects.filter(workspace=workspace, is_published=True)),
        page_title='Our services'))


@xframe_options_sameorigin
@gzip_page
def service_detail_view(request, slug, service_slug):
    workspace, site, preview = _load(request, slug)
    service = get_object_or_404(Service, workspace=workspace, slug=service_slug, is_published=True)
    return render(request, 'website/service_detail.html', _context(
        request, workspace, site, preview, service=service, page_title=service.title,
        page_description=service.short_description,
        related=list(Service.objects.filter(workspace=workspace, is_published=True).exclude(pk=service.pk)[:3]),
        case_studies=list(service.case_studies.filter(is_published=True)[:3])))


@xframe_options_sameorigin
@gzip_page
def portfolio_view(request, slug):
    workspace, site, preview = _load(request, slug)
    from apps.portfolio.models import PortfolioFAQ, PortfolioItem, PortfolioTestimonial
    items = list(PortfolioItem.objects.filter(workspace=workspace, is_published=True))
    return render(request, 'website/portfolio.html', _context(
        request, workspace, site, preview, items=items,
        industries=sorted({i.industry for i in items if i.industry}), page_title='Portfolio',
        testimonials=list(PortfolioTestimonial.objects.filter(workspace=workspace, is_published=True)),
        faqs=list(PortfolioFAQ.objects.filter(workspace=workspace, is_published=True))))


@xframe_options_sameorigin
@gzip_page
def case_studies_view(request, slug):
    workspace, site, preview = _load(request, slug)
    return render(request, 'website/case_studies.html', _context(
        request, workspace, site, preview,
        case_studies=list(CaseStudy.objects.filter(workspace=workspace, is_published=True).select_related('service')),
        page_title='Case studies'))


@xframe_options_sameorigin
@gzip_page
def case_study_detail_view(request, slug, case_slug):
    workspace, site, preview = _load(request, slug)
    case = get_object_or_404(CaseStudy, workspace=workspace, slug=case_slug, is_published=True)
    return render(request, 'website/case_study_detail.html', _context(
        request, workspace, site, preview, case=case, page_title=case.title, page_description=case.summary,
        more=list(CaseStudy.objects.filter(workspace=workspace, is_published=True).exclude(pk=case.pk)[:3])))


@xframe_options_sameorigin
def contact_view(request, slug, kind=None):
    workspace, site, preview = _load(request, slug)
    kind = kind or ({'audit': 'AUDIT', 'contact': 'CONTACT'}.get(request.GET.get('kind', ''), 'QUOTE'))
    services = list(Service.objects.filter(workspace=workspace, is_published=True))
    error = ''
    if request.method == 'POST':
        form = InquiryForm(request.POST)
        ip = security.client_ip(request)
        if form.is_valid():
            data = form.cleaned_data
            if data.get('nickname'):                                    # honeypot: pretend it worked
                return redirect('site:thanks', slug=slug)
            if not security.form_token_ok(data.get('form_token')):
                error = 'Please wait a few seconds and press send again.'
            elif not (security.hit(f'ip:{ip}', 5, 3600) and security.hit(f'mail:{data["email"].lower()}', 3, 86400)):
                response = render(request, 'website/contact.html', _context(
                    request, workspace, site, preview, form=form, services=services, kind=kind, budgets=Inquiry.BUDGET_CHOICES,
                    form_token=security.make_form_token(), page_title='Contact us',
                    error='You have sent several messages already. Please try again later or contact us on WhatsApp.'))
                response.status_code = 429
                return response
            else:
                create_inquiry(workspace, data, ip_hash=security.ip_hash(ip), source_page=request.META.get('HTTP_REFERER', '')[:200])
                return redirect(f"{reverse('site:thanks', args=[slug])}?k={data['kind'].lower()}")
    else:
        initial = {'service': request.GET.get('service', ''), 'kind': kind}
        form = InquiryForm(initial=initial)
    return render(request, 'website/contact.html', _context(
        request, workspace, site, preview, form=form, services=services, kind=kind, error=error, budgets=Inquiry.BUDGET_CHOICES,
        form_token=security.make_form_token(), page_title='Free website audit' if kind == 'AUDIT' else 'Contact us / Get a quote'))


def audit_view(request, slug):
    return contact_view(request, slug, kind='AUDIT')


def thanks_view(request, slug):
    workspace, site, preview = _load(request, slug)
    return render(request, 'website/thanks.html', _context(
        request, workspace, site, preview, kind=request.GET.get('k', ''), page_title='Thank you'))


def legacy_portfolio_redirect(request, slug):
    """Portfolio links already sent to prospects keep working: they land on the new portfolio page."""
    workspace = get_object_or_404(Workspace, slug=slug)
    if SiteSettings.objects.filter(workspace=workspace, is_published=True).exists():
        return redirect('site:portfolio', slug=slug)
    from apps.portfolio.views import public_portfolio_view      # no website created yet: keep the old page working
    return public_portfolio_view(request, slug)


def robots_view(request):
    lines = ['User-agent: *', 'Disallow: /dashboard/', 'Disallow: /admin/', 'Disallow: /my-website/', 'Disallow: /p/', 'Disallow: /u/']
    return HttpResponse('\n'.join(lines) + '\n', content_type='text/plain')
