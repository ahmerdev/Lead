import re
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.views.decorators.http import require_POST
from .models import Lead
from .forms import LeadForm, LeadCSVImportForm
from .services import import_leads_from_csv
from .discovery import discover_real_leads, DiscoveryError, split_terms
from apps.accounts.services import get_user_settings, portfolio_link

def get_user_workspace(request):
    from apps.accounts.models import Workspace
    ws_id = request.session.get('active_workspace_id')
    if ws_id:
        ws = Workspace.objects.filter(id=ws_id, owner=request.user).first()
        if ws:
            return ws
    ws = Workspace.objects.filter(owner=request.user).first()
    if not ws:
        ws = Workspace.objects.create(name=f"{request.user.username}'s Agency", owner=request.user)
    request.session['active_workspace_id'] = ws.id
    return ws


def _auto_verify(lead):
    """Check a freshly saved / edited email right away (never lets a failed check break the page)."""
    from . import email_verification
    if not email_verification.auto_verify_enabled() or not (lead.email or '').strip() or lead.email_status:
        return
    try:
        email_verification.verify_lead(lead)
    except Exception:
        pass


@login_required
def lead_list_view(request):
    workspace = get_user_workspace(request)
    queryset = Lead.objects.filter(workspace=workspace)

    # Filters
    search_query = request.GET.get('q', '').strip()
    if search_query:
        queryset = queryset.filter(
            Q(business_name__icontains=search_query) |
            Q(email__icontains=search_query) |
            Q(city__icontains=search_query) |
            Q(phone__icontains=search_query)
        )

    industry = request.GET.get('industry', '')
    if industry:
        queryset = queryset.filter(industry=industry)

    status = request.GET.get('status', '')
    if status:
        queryset = queryset.filter(status=status)

    live = request.GET.get('live', '')
    if live == 'yes':
        queryset = queryset.filter(is_website_live=True)
    elif live == 'no':
        queryset = queryset.filter(is_website_live=False)
    elif live == 'unchecked':
        queryset = queryset.filter(is_website_live__isnull=True)

    level = request.GET.get('level', '')
    if level:
        queryset = queryset.filter(opportunity_level=level)

    email_filter = request.GET.get('email', '')
    if email_filter == 'unchecked':
        queryset = queryset.exclude(email='').filter(email_status='')
    elif email_filter == 'noemail':
        queryset = queryset.filter(email='')
    elif email_filter in ('valid', 'risky', 'invalid', 'unknown'):
        queryset = queryset.filter(email_status=email_filter)

    # Worldwide Client Finder filters (options below come from the leads you really have)
    country = request.GET.get('country', '').strip()
    if country:
        queryset = queryset.filter(country__iexact=country)
    state = request.GET.get('state', '').strip()
    if state:
        queryset = queryset.filter(state_province__iexact=state)
    source = request.GET.get('source', '')
    if source in dict(Lead.SOURCE_CHOICES):
        queryset = queryset.filter(source=source)
    website_status = request.GET.get('website', '')
    if website_status in dict(Lead.WEBSITE_STATUS_CHOICES):
        queryset = queryset.filter(website_status=website_status)
    client_type = request.GET.get('client_type', '')
    if client_type == 'none':
        queryset = queryset.filter(client_type='')
    elif client_type in ('INTENT', 'WEB_GAP', 'SOFTWARE'):
        queryset = queryset.filter(client_type=client_type)
    min_score = request.GET.get('min_score', '')
    if min_score.isdigit():
        queryset = queryset.filter(opportunity_score__gte=min(int(min_score), 100))

    _qs = request.GET.copy()
    _qs.pop('page', None)
    filter_qs = _qs.urlencode()          # keeps the active filters when going to the next page

    all_leads = Lead.objects.filter(workspace=workspace)
    countries = list(all_leads.exclude(country='').order_by('country').values_list('country', flat=True).distinct())
    states = list(all_leads.exclude(state_province='').order_by('state_province').values_list('state_province', flat=True).distinct())

    # Statistics for filter bar
    total_leads = Lead.objects.filter(workspace=workspace).count()
    high_opps = Lead.objects.filter(workspace=workspace, opportunity_level='HIGH').count()
    unverified_count = Lead.objects.filter(workspace=workspace, email_status='').exclude(email='').count()

    paginator = Paginator(queryset, 15)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    context = {
        'leads': page_obj,
        'industries': Lead.INDUSTRY_CHOICES,
        'statuses': Lead.STATUS_CHOICES,
        'levels': Lead.OPPORTUNITY_LEVEL_CHOICES,
        'selected_industry': industry,
        'selected_status': status,
        'selected_level': level,
        'selected_live': live,
        'selected_email': email_filter,
        'countries': countries, 'states': states,
        'sources': Lead.SOURCE_CHOICES, 'website_statuses': Lead.WEBSITE_STATUS_CHOICES,
        'client_types': [c for c in Lead.CLIENT_TYPE_CHOICES if c[0]],
        'selected_country': country, 'selected_state': state, 'selected_source': source,
        'selected_website': website_status, 'selected_client_type': client_type, 'selected_min_score': min_score,
        'worldwide_filters_active': bool(country or state or source or website_status or client_type or min_score),
        'filter_qs': filter_qs,
        'unverified_count': unverified_count,
        'search_query': search_query,
        'total_count': total_leads,
        'high_count': high_opps,
    }
    return render(request, 'leads/list.html', context)


def _whatsapp_draft(lead, pitch):
    """A short WhatsApp message made from the latest AI pitch (one greeting only, no email sign-off)."""
    name = lead.business_name
    body = (pitch.email_body if pitch else '') or ''
    body = body.replace('\r\n', '\n').strip()
    if not body:
        return (f"Hi {name} Team! I was reviewing your website and noticed you don't currently have a direct WhatsApp & online ordering "
                f"system. We help {lead.industry} businesses increase direct orders without changing their website. "
                f"Would you like a quick 2-minute demo?")
    body = re.sub(r'\n\s*(best regards|kind regards|warm regards|regards|sincerely|thanks|thank you|best|cheers)[,!.]?\s*\n.*$', '', body,
                  flags=re.IGNORECASE | re.DOTALL).strip()
    if not re.match(r'^\s*(hi|hello|hey|dear|assalam)', body, re.IGNORECASE):
        body = f"Hi {name} Team!\n\n{body}"
    return body


STAGE_STEPS = (('NEW', 'New'), ('CONTACTED', 'Contacted'), ('REPLIED', 'Replied'), ('INTERESTED', 'Interested'),
               ('PROPOSAL', 'Proposal sent'), ('WON', 'Won'))


def _stage_steps(status):
    """The pipeline as a stepper: steps before the current one are 'done', the current one is 'current'."""
    keys = [k for k, _ in STAGE_STEPS]
    at = keys.index(status) if status in keys else -1
    return [{'key': k, 'label': label, 'state': 'current' if i == at else ('done' if i < at else 'todo')}
            for i, (k, label) in enumerate(STAGE_STEPS)]


def _audit_groups(audit):
    """The website audit as grouped rows (state: ok / warn / bad / na) plus a pass count, so the page can show a health score.

    When the scanner could not reach the website (status 0 or a simulated fallback) nothing was really measured:
    every row is 'na' and no score is given, so a guess is never shown (or pitched) as a fact.
    """
    if audit is None:
        return [], False, 0, 0, None
    unreachable = bool(getattr(audit, 'is_simulated', False)) or not audit.status_code

    def row(label, ok, good, bad, tip='', warn=False):
        if unreachable:
            return {'label': label, 'state': 'na', 'text': 'Not verified', 'tip': ''}
        if ok:
            return {'label': label, 'state': 'ok', 'text': good, 'tip': ''}
        return {'label': label, 'state': 'warn' if warn else 'bad', 'text': bad, 'tip': tip}

    broken = audit.broken_links_count or 0
    no_alt = audit.images_missing_alt or 0
    if unreachable:
        page = {'label': 'Page status', 'state': 'bad', 'text': 'Could not load', 'tip': 'The scanner could not open this website.'}
    elif audit.page_status_ok:
        page = {'label': 'Page status', 'state': 'ok', 'text': '200 OK', 'tip': ''}
    else:
        page = {'label': 'Page status', 'state': 'bad', 'text': f'{audit.status_code} error', 'tip': 'The page returned an error when scanned.'}
    groups = [
        ('Technical', 'shield-check', [
            row('SSL certificate', audit.is_ssl, 'Secure (HTTPS)', 'Missing SSL', 'Visitors may see a "Not secure" warning.'),
            row('Mobile responsive', audit.is_mobile_responsive, 'Viewport OK', 'Not optimized', 'May be hard to use on a phone.'),
            page,
            row('Broken links', broken == 0, 'Clean', f'{broken} detected', 'Visitors can hit dead ends.', warn=True),
        ]),
        ('Search (SEO)', 'search', [
            row('Meta description', audit.has_meta_description, 'Found', 'Missing', 'Search results show a random snippet instead of your own text.'),
            row('Main H1 heading', audit.has_h1, 'Configured', 'Missing H1', 'Search engines get a weaker signal of what the page is about.'),
            row('Image ALT text', no_alt == 0, 'All images covered', f'{no_alt} missing', 'Images are invisible to search and screen readers.', warn=True),
        ]),
        ('Conversion', 'mouse-pointer-click', [
            row('WhatsApp quick contact', audit.has_whatsapp_cta, 'Present', 'Missing', 'Visitors cannot message in one tap.'),
            row('Online booking', audit.has_online_booking, 'Integrated', 'Missing', 'No way to book online.'),
            row('Online ordering / catalog', audit.has_online_ordering, 'Integrated', 'No direct ordering', 'No way to order online.'),
        ]),
    ]
    out, passed, total = [], 0, 0
    for title, icon, rows in groups:
        ok = sum(1 for r in rows if r['state'] == 'ok')
        passed, total = passed + ok, total + len(rows)
        out.append({'title': title, 'icon': icon, 'rows': rows, 'passed': ok, 'total': len(rows),
                    'pct': None if unreachable else round(100 * ok / len(rows))})
    return out, unreachable, passed, total, (None if unreachable else round(100 * passed / total))



@login_required
def lead_detail_view(request, pk):
    workspace = get_user_workspace(request)
    lead = get_object_or_404(Lead, id=pk, workspace=workspace)

    # Fetch related audit, opportunities, AI pitches, CRM notes
    audit = getattr(lead, 'audit', None)
    opportunities = lead.opportunities.all()
    ai_pitches = lead.ai_pitches.all().order_by('-created_at')
    activities = lead.crm_activities.all().order_by('-created_at')
    followups = lead.followups.all().order_by('scheduled_date')
    lead_messages = lead.messages.all().order_by('created_at')
    latest_pitch = ai_pitches.first()

    from apps.outreach.models import EmailTemplate
    email_templates = EmailTemplate.objects.filter(user=request.user).order_by('-is_default', 'name')

    audit_groups, audit_unreachable, audit_passed, audit_total, audit_pct = _audit_groups(audit)
    insight = getattr(lead, 'insight', None)
    context = {
        'lead': lead,
        'insight': insight,
        'audit': audit,
        'audit_groups': audit_groups,
        'audit_unreachable': audit_unreachable,
        'audit_passed': audit_passed,
        'audit_total': audit_total,
        'audit_pct': audit_pct,
        'stage_steps': _stage_steps(lead.status),
        'fit_count': len(getattr(insight, 'fit_services', None) or []),
        'opportunities': opportunities,
        'ai_pitches': ai_pitches,
        'latest_pitch': latest_pitch,
        'activities': activities,
        'followups': followups,
        'lead_messages': lead_messages,
        'whatsapp_draft': _whatsapp_draft(lead, latest_pitch),
        'wa_count': lead_messages.filter(channel='WHATSAPP').count(),
        'email_count': lead_messages.filter(channel='EMAIL').count(),
        'email_templates': email_templates,
        'email_ready': get_user_settings(request.user).smtp_ready,
        'portfolio_ready': bool(portfolio_link(request, request.user, workspace)),
    }
    return render(request, 'leads/detail.html', context)


def _location_data():
    """Countries and their cities, used by the searchable country / city suggestions on the lead form."""
    try:
        from apps.autoleads.locations import LOCATIONS
        return LOCATIONS
    except Exception:
        return []


@login_required
def lead_create_view(request):
    workspace = get_user_workspace(request)
    if request.method == 'POST':
        form = LeadForm(request.POST)
        if form.is_valid():
            lead = form.save(commit=False)
            lead.workspace = workspace
            lead.source = 'MANUAL'
            lead.save()
            from apps.crm.models import CRMActivity
            CRMActivity.objects.create(lead=lead, user=request.user, activity_type='NOTE',
                                       description=f"Lead '{lead.business_name}' added manually")
            _auto_verify(lead)
            messages.success(request, f"Lead '{lead.business_name}' added successfully!")
            return redirect('leads:detail', pk=lead.pk)
    else:
        form = LeadForm()

    return render(request, 'leads/form.html', {'form': form, 'lead': None, 'title': 'Add New Lead', 'location_data': _location_data()})


@login_required
def lead_update_view(request, pk):
    workspace = get_user_workspace(request)
    lead = get_object_or_404(Lead, id=pk, workspace=workspace)
    if request.method == 'POST':
        form = LeadForm(request.POST, instance=lead)
        if form.is_valid():
            form.save()
            _auto_verify(lead)
            messages.success(request, f"Lead '{lead.business_name}' updated successfully.")
            return redirect('leads:detail', pk=lead.pk)
    else:
        form = LeadForm(instance=lead)

    return render(request, 'leads/form.html', {'form': form, 'lead': lead, 'title': 'Edit Lead', 'location_data': _location_data()})


@login_required
def lead_delete_view(request, pk):
    workspace = get_user_workspace(request)
    lead = get_object_or_404(Lead, id=pk, workspace=workspace)
    if request.method == 'POST':
        name = lead.business_name
        lead.delete()
        messages.success(request, f"Lead '{name}' deleted.")
        return redirect('leads:list')
    return render(request, 'leads/confirm_delete.html', {'lead': lead})


@login_required
def lead_csv_import_view(request):
    workspace = get_user_workspace(request)
    if request.method == 'POST':
        form = LeadCSVImportForm(request.POST, request.FILES)
        if form.is_valid():
            csv_file = request.FILES['csv_file']
            created, errors = import_leads_from_csv(csv_file, workspace)
            if created > 0:
                messages.success(request, f"Successfully imported {created} leads from CSV!")
                if errors:
                    messages.warning(request, f"Encountered {len(errors)} warnings during import.")
                return redirect('leads:list')
            else:
                messages.error(request, "No leads were imported. Please check CSV formatting.")
    else:
        form = LeadCSVImportForm()

    return render(request, 'leads/import_csv.html', {'form': form})


@login_required
def find_leads_view(request):
    workspace = get_user_workspace(request)
    if request.method == 'POST':
        industry = request.POST.get('industry', 'Restaurant')
        country = request.POST.get('country', 'United Arab Emirates')
        count = request.POST.get('count', 10)
        country = (country or '').strip()[:100] or 'United Arab Emirates'
        state = (request.POST.get('state', '') or '').strip()[:100]
        include_no_website = request.POST.get('include_no_website') == 'on'
        # Several cities and several business types may be typed, separated by commas (every pair is searched).
        cities = split_terms(request.POST.get('city', 'Dubai'), limit=5) or [country]
        keywords = split_terms(request.POST.get('keyword', ''), limit=4, max_len=60) or ['']
        combos = [(c, k) for c in cities for k in keywords][:12]

        created, duplicates, errors = [], 0, []
        try:
            total = max(1, min(int(count), 50))
        except (TypeError, ValueError):
            total = 10
        for city, kw in combos:
            remaining = total - len(created)
            if remaining <= 0:
                break
            try:
                result = discover_real_leads(workspace, industry, country, city,
                                             count if len(combos) == 1 else remaining, keyword=kw, state=state,
                                             include_no_website=include_no_website)
            except DiscoveryError as exc:
                errors.append(f'{city}: {exc}')
                continue
            created.extend(result.get('created', []))
            duplicates += result.get('duplicates', 0)
        if errors and not created and len(errors) == len(combos):
            messages.error(request, errors[0] if len(errors) == 1 else ' | '.join(errors[:3]))
            return redirect('leads:find_leads')
        for err in errors:
            messages.warning(request, f'Skipped - {err}')

        where = ', '.join(cities)
        what = ', '.join(k for k in keywords if k) or industry
        if created:
            messages.success(
                request,
                f"Successfully discovered and saved {len(created)} real {what} businesses in {where}, {country}."
                + ("" if include_no_website else " Each one has a verified, working website.")
            )
            return redirect('leads:list')

        if duplicates > 0:
            messages.info(
                request,
                f"Found {duplicates} active {what} businesses in {where}, but they are already in your Leads directory."
            )
            return redirect('leads:list')

        messages.warning(
            request,
            f"No new {what} businesses could be found in {where}. "
            + ("" if include_no_website else "Tick \"Also include businesses without a working website\" to widen the search, or ")
            + "try another nearby city or industry."
        )
        return redirect('leads:find_leads')

    from .worldwide import COUNTRIES, EXTRA_CHOICES
    return render(request, 'leads/find_leads.html', {
        'industries': Lead.INDUSTRY_CHOICES,
        'extra_industries': EXTRA_CHOICES,
        'all_countries': COUNTRIES,
    })


@login_required
@require_POST
def seed_sample_leads_view(request):
    """Loads FICTIONAL demo businesses so the pipeline can be tried. They are clearly marked and never counted as real leads."""
    workspace = get_user_workspace(request)
    samples = [
        {
            'business_name': 'ABC Restaurant & Grill',
            'website': 'https://abcrestaurant.com',
            'email': 'orders@abcrestaurant.com',
            'phone': '+971 4 332 1199',
            'city': 'Dubai',
            'country': 'United Arab Emirates',
            'industry': 'Restaurant',
            'status': 'NEW',
        },
        {
            'business_name': 'XYZ Dental & Implant Clinic',
            'website': 'https://xyzdentalclinic.ae',
            'email': 'appointments@xyzdentalclinic.ae',
            'phone': '+971 4 456 7890',
            'city': 'Dubai',
            'country': 'United Arab Emirates',
            'industry': 'Dental',
            'status': 'CONTACTED',
        },
        {
            'business_name': 'Dubai Fitness & CrossFit Arena',
            'website': 'https://dubaifitnessarena.com',
            'email': 'membership@dubaifitnessarena.com',
            'phone': '+971 50 882 3451',
            'city': 'Dubai',
            'country': 'United Arab Emirates',
            'industry': 'Fitness',
            'status': 'INTERESTED',
        },
        {
            'business_name': 'Skyline Luxury Real Estate',
            'website': 'https://skylinedubaiproperties.com',
            'email': 'invest@skylinedubaiproperties.com',
            'phone': '+971 4 220 9000',
            'city': 'Dubai',
            'country': 'United Arab Emirates',
            'industry': 'Real Estate',
            'status': 'PROPOSAL',
        },
        {
            'business_name': 'Gulf Home Care & Repairs',
            'website': 'https://gulfhomecare.ae',
            'email': 'help@gulfhomecare.ae',
            'phone': '+971 55 911 2233',
            'city': 'Abu Dhabi',
            'country': 'United Arab Emirates',
            'industry': 'Home Services',
            'status': 'NEW',
        }
    ]

    loaded = 0
    for item in samples:
        if not Lead.objects.filter(workspace=workspace, business_name=item['business_name']).exists():
            item = dict(item, status='NEW')          # a demo lead must not fake pipeline progress
            Lead.objects.create(workspace=workspace, source='MANUAL',
                                notes='[DEMO DATA] Fictional business for testing only - not a real lead. Do not email.', **item)
            loaded += 1

    messages.success(request, f"Loaded {loaded} fictional demo leads (marked [DEMO DATA] in their notes). Delete them before real outreach.")
    return redirect('leads:list')


GAP_MAX_CITIES = 5          # each city is its own map lookup, so one search is capped


def _to_int(value, default=0):
    try:
        return int(value or default)
    except (TypeError, ValueError):
        return default


@login_required
def gap_finder_view(request):
    """Find businesses that need a website / SEO / marketing: search an area, or audit a pasted list."""
    from . import gap_finder
    from apps.autoleads.locations import LOCATIONS
    workspace = get_user_workspace(request)
    if request.method == 'POST':
        mode = 'list' if request.POST.get('mode') == 'list' else 'area'
        country = (request.POST.get('country', '') or '').strip()[:100] or 'Pakistan'
        industry = request.POST.get('industry', 'Other' if mode == 'list' else 'Restaurant')
        remembered = {'mode': mode, 'country': country, 'industry': industry}
        try:
            if mode == 'list':
                result = gap_finder.run_list_audit(workspace, request.POST.get('names', ''), industry=industry, country=country)
            else:
                # several cities may be sent, separated by commas
                cities = split_terms(request.POST.get('city', ''), limit=GAP_MAX_CITIES)
                state = (request.POST.get('state', '') or '').strip()[:100]
                count = request.POST.get('count', 15)
                min_size = _to_int(request.POST.get('min_size', 0))
                remembered.update({'city': ', '.join(cities), 'state': state, 'count': str(count), 'min_size': str(min_size)})
                result = {'created': [], 'refreshed': 0, 'skipped': 0, 'found': 0, 'possible_duplicates': []}
                errors = []
                for city in cities or ['']:
                    try:
                        part = gap_finder.run_area_search(
                            workspace, industry, city, country, count=count, min_size=min_size, state=state)
                    except DiscoveryError as exc:
                        errors.append(str(exc))
                        continue
                    result['created'] += part['created']
                    result['possible_duplicates'] += part['possible_duplicates']
                    for key in ('refreshed', 'skipped', 'found'):
                        result[key] += part[key]
                if errors and len(errors) == len(cities or ['']):
                    raise DiscoveryError(errors[0])
                for err in errors:
                    messages.warning(request, f'Skipped - {err}')
        except DiscoveryError as exc:
            request.session['gap_last'] = remembered          # keep what was typed so it can be fixed and retried
            messages.error(request, str(exc))
            return redirect('leads:gap_finder')
        total = len(result['created']) + result['refreshed']
        if total:
            messages.success(request, f"Gap Finder checked {result['found']} businesses: {len(result['created'])} new and {result['refreshed']} updated leads saved, best prospects first.")
        else:
            messages.warning(request, 'No usable businesses found. For area search: map data is thin in some cities - try another city/industry, or paste your own list.')
        if result.get('possible_duplicates'):
            messages.info(request, f"{len(result['possible_duplicates'])} business(es) look like ones you already saved (same name and city, nothing else to compare) - they were left untouched.")
        request.session['gap_last'] = remembered
        request.session['gap_result'] = {
            'found': result.get('found', 0), 'created': len(result['created']), 'refreshed': result.get('refreshed', 0),
            'skipped': result.get('skipped', 0), 'duplicates': len(result.get('possible_duplicates') or []), 'mode': mode}
        return redirect('leads:gap_finder')                    # a refresh must not run the search again

    last = request.session.get('gap_last') or {}
    summary = request.session.pop('gap_result', None)
    leads = list(Lead.objects.filter(workspace=workspace, source='GAP_FINDER').order_by('-opportunity_score')[:60])
    stats = {
        'total': len(leads),
        'no_site': sum(1 for l in leads if not l.website),
        'high_gap': sum(1 for l in leads if (l.gap_score or 0) >= 60),
    }
    return render(request, 'leads/gap_finder.html', {
        'industries': Lead.INDUSTRY_CHOICES, 'leads': leads, 'summary': summary, 'last': last, 'stats': stats,
        'location_data': LOCATIONS, 'max_cities': GAP_MAX_CITIES,
        'service_labels': gap_finder_labels()})


def gap_finder_labels():
    from .gap_finder import SERVICE_LABELS
    return SERVICE_LABELS


@login_required
@require_POST
def verify_all_view(request):
    """Verify the workspace's emails (only the unchecked ones unless force=1). Works in batches so the page never hangs."""
    from . import email_verification
    workspace = get_user_workspace(request)
    force = request.POST.get('force') == '1'
    qs = Lead.objects.filter(workspace=workspace).exclude(email='')
    if not force:
        qs = qs.filter(email_status='')
    result = email_verification.verify_leads(qs.order_by('-opportunity_score')[:200], max_seconds=40)
    counts = result['counts']
    if not result['checked'] and not result['remaining']:
        messages.info(request, 'Every lead with an email has already been verified.')
    else:
        bits = ', '.join(f"{n} {k}" for k, n in sorted(counts.items()))
        msg = f"Verified {result['checked']} email(s): {bits or 'nothing to report'}."
        if result['remaining']:
            msg += f" {result['remaining']} more left - click Verify emails again to continue."
        messages.success(request, msg)
    return redirect('leads:list')


@login_required
@require_POST
def verify_one_view(request, pk):
    from . import email_verification
    lead = get_object_or_404(Lead, id=pk, workspace=get_user_workspace(request))
    result = email_verification.verify_lead(lead)
    if result is None:
        messages.warning(request, 'This lead has no email address to verify.')
    else:
        messages.info(request, f"{lead.email}: {result['status'].upper()} - {result['reason']}")
    return redirect('leads:detail', pk=lead.pk)
