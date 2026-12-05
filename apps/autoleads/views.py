from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.automation.models import Sequence
from apps.leads.models import Lead
from apps.leads.views import get_user_workspace

from .locations import LOCATIONS, MAX_CITIES
from .maps_scraper import playwright_available
from .models import AgentRun, LeadAgent
from .runner import SOURCE, mark_stale_runs, spawn_run

PRESETS = (
    ('Restaurants & cafes', 'restaurant\ncafe\nbakery'),
    ('Clinics & dentists', 'dental clinic\nprivate clinic\ndiagnostic laboratory'),
    ('Real estate', 'real estate agency\nproperty dealer\nbuilders and developers'),
    ('Shops & retail', 'clothing store\nelectronics shop\nsupermarket\njewellery shop'),
    ('Schools & academies', 'private school\ncoaching academy\ntraining institute'),
    ('Factories & wholesale', 'garment factory\nwholesale distributor\nmanufacturing company'),
    ('Agencies', 'digital marketing agency\nweb design company\nsoftware house\nSEO company'),
)


def _int(value, default, lo, hi):
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def _clean_cities(text):
    """'Karachi, Lahore' -> 'Karachi, Lahore': trimmed, de-duplicated, at most MAX_CITIES, never cut in the middle of a name."""
    out, size = [], 0
    for city in LeadAgent._split(text)[:MAX_CITIES]:
        size += len(city) + 2
        if size > 300:
            break
        out.append(city)
    return ', '.join(out)


def _form_context(**extra):
    """Everything the shared agent form (templates/autoleads/_agent_fields.html) needs."""
    return dict({
        'presets': PRESETS,
        'mode_choices': LeadAgent.MODE_CHOICES,
        'every_choices': LeadAgent.EVERY_CHOICES,
        'location_data': LOCATIONS,
        'max_cities': MAX_CITIES,
    }, **extra)


def _fill_agent(request, workspace, agent):
    """Copy the posted form onto an agent (new or existing). Returns an error text or ''."""
    p = request.POST
    keywords = p.get('keywords', '').strip()
    if not keywords:
        return 'Write at least one thing to search for, e.g. "restaurant".'
    city = _clean_cities(p.get('city', ''))
    if not city:
        return 'Write at least one city.'
    agent.workspace = workspace
    agent.keywords = keywords[:1000]
    agent.city = city
    agent.country = p.get('country', '').strip()[:100] or 'Pakistan'
    agent.name = p.get('name', '').strip()[:150] or f"{agent.keyword_list[0].title()} in {agent.city_list[0]}"
    agent.mode = p.get('mode') if p.get('mode') in dict(LeadAgent.MODE_CHOICES) else 'NEEDS'
    agent.per_run = _int(p.get('per_run'), 15, 1, 50)
    agent.min_gap = _int(p.get('min_gap'), 30, 0, 100)
    try:
        agent.min_rating = max(Decimal('0'), min(Decimal('5'), Decimal(p.get('min_rating') or '0').quantize(Decimal('0.1'))))
    except (InvalidOperation, ValueError):
        agent.min_rating = Decimal('0')
    agent.min_reviews = _int(p.get('min_reviews'), 0, 0, 100000)
    agent.require_contact = bool(p.get('require_contact'))
    agent.auto_research = bool(p.get('auto_research'))
    every = _int(p.get('run_every_hours'), 24, 1, 720)
    agent.run_every_hours = every if every in dict(LeadAgent.EVERY_CHOICES) else 24
    agent.sequence = Sequence.objects.filter(workspace=workspace, pk=p.get('sequence') or 0).first()
    agent.is_active = bool(p.get('is_active', 'on')) if agent.pk is None else bool(p.get('is_active'))
    return ''


def _agent_or_404(request, pk):
    return get_object_or_404(LeadAgent, pk=pk, workspace__owner=request.user)


@login_required
def dashboard_view(request):
    workspace = get_user_workspace(request)
    mark_stale_runs(workspace)
    agents = list(LeadAgent.objects.filter(workspace=workspace).select_related('sequence'))
    running_ids = set(AgentRun.objects.filter(agent__workspace=workspace, status='RUNNING').values_list('agent_id', flat=True))
    for agent in agents:
        agent.is_running = agent.pk in running_ids
    leads = Lead.objects.filter(workspace=workspace, source=SOURCE).order_by('-created_at')[:40]
    return render(request, 'autoleads/dashboard.html', _form_context(
        agents=agents,
        active_count=sum(1 for a in agents if a.is_active),
        running=bool(running_ids),
        runs=AgentRun.objects.filter(agent__workspace=workspace).select_related('agent')[:10],
        leads=leads,
        lead_total=Lead.objects.filter(workspace=workspace, source=SOURCE).count(),
        sequences=Sequence.objects.filter(workspace=workspace),
        playwright_ok=playwright_available(),
    ))


@login_required
@require_POST
def agent_create_view(request):
    workspace = get_user_workspace(request)
    agent = LeadAgent()
    error = _fill_agent(request, workspace, agent)
    if error:
        messages.error(request, error)
        return redirect('autoleads:dashboard')
    agent.save()
    messages.success(request, f'Agent "{agent.name}" created. Press "Run now" to find leads, or let the daily automation do it.')
    return redirect('autoleads:dashboard')


@login_required
def agent_edit_view(request, pk):
    agent = _agent_or_404(request, pk)
    if request.method == 'POST':
        error = _fill_agent(request, agent.workspace, agent)
        if error:
            messages.error(request, error)
        else:
            agent.save()
            messages.success(request, 'Agent saved.')
            return redirect('autoleads:dashboard')
    return render(request, 'autoleads/agent_edit.html', _form_context(
        agent=agent,
        sequences=Sequence.objects.filter(workspace=agent.workspace),
    ))


@login_required
@require_POST
def agent_action_view(request, pk):
    agent = _agent_or_404(request, pk)
    action = request.POST.get('action')
    if action == 'run':
        if not playwright_available():
            if request.user.is_superuser:
                messages.error(request, 'Playwright is not installed on the server. Run:  pip install playwright   then:  playwright install chromium')
            else:
                messages.error(request, 'The Maps agent is not switched on for this server yet, so it cannot run. Please contact support.')
            return redirect('autoleads:dashboard')
        run, err = spawn_run(agent)
        if err:
            messages.error(request, err)
        else:
            messages.success(request, 'Agent started. It is browsing Google Maps now - this page refreshes by itself; it takes a few minutes.')
    elif action == 'toggle':
        agent.is_active = not agent.is_active
        agent.save(update_fields=['is_active'])
        messages.success(request, f"Agent {'resumed' if agent.is_active else 'paused'}.")
    elif action == 'delete':
        agent.delete()
        messages.info(request, 'Agent deleted. Leads it already found are kept.')
    return redirect('autoleads:dashboard')


@login_required
def run_detail_view(request, pk):
    run = get_object_or_404(AgentRun.objects.select_related('agent'), pk=pk, agent__workspace__owner=request.user)
    mark_stale_runs(run.agent.workspace)
    run.refresh_from_db()
    leads = Lead.objects.filter(pk__in=run.lead_ids or [], workspace=run.agent.workspace).order_by('-opportunity_score')
    stats = [('Read', run.scraped), ('Saved', run.saved), ('Duplicates', run.duplicates), ('Skipped', run.skipped),
             ('Researched', run.researched), ('Enrolled', run.enrolled)]
    return render(request, 'autoleads/run_detail.html', {'run': run, 'leads': leads, 'stats': stats})


@login_required
def run_status_view(request, pk):
    run = get_object_or_404(AgentRun, pk=pk, agent__workspace__owner=request.user)
    mark_stale_runs(run.agent.workspace)
    run.refresh_from_db()
    return JsonResponse({'status': run.status, 'scraped': run.scraped, 'saved': run.saved, 'duplicates': run.duplicates,
                         'skipped': run.skipped, 'error': run.error})
