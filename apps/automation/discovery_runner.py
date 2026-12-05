"""
Daily auto-discovery: run saved lead searches on a schedule, research the new leads, and (optionally) enrol them in a
sequence. Their first email still waits in the approval queue, so nothing is sent without the owner's yes.
"""
import logging
from datetime import timedelta

from django.utils import timezone

from apps.ai_engine.research import research_lead
from apps.leads.discovery import DiscoveryError, discover_real_leads
from .models import SavedSearch
from .services import enroll_leads

log = logging.getLogger(__name__)

MAX_RESEARCH_PER_RUN = 15


def run_saved_search(search, now=None, discover=None, research=None):
    """Run one search now. Returns {'found','researched','enrolled','error'}."""
    discover = discover or discover_real_leads
    research = research or research_lead
    now = now or timezone.now()
    out = {'found': 0, 'researched': 0, 'enrolled': 0, 'error': ''}
    workspace = search.workspace
    owner = workspace.owner
    per_run = max(1, min(int(search.per_run or 10), 30))

    try:
        result = discover(workspace, search.industry, search.country, search.city, per_run)
    except DiscoveryError as exc:
        out['error'] = str(exc)[:300]
    except Exception as exc:  # a network problem must never stop the other searches
        log.exception('Saved search %s failed', search.pk)
        out['error'] = f'Search failed: {exc}'[:300]
    else:
        leads = list(result.get('created', []))
        out['found'] = len(leads)
        if search.auto_research:
            for lead in leads[:MAX_RESEARCH_PER_RUN]:
                try:
                    research(lead, user=owner)
                    out['researched'] += 1
                except Exception:
                    log.exception('Research failed for lead %s', lead.pk)
        if search.sequence_id and leads:
            for lead in leads:
                lead.refresh_from_db()  # research may have found an email
            out['enrolled'] = enroll_leads(search.sequence, leads, now=now)['enrolled']

    search.last_run_at = now
    search.last_found = out['found']
    search.total_found += out['found']
    search.last_error = out['error']
    search.save(update_fields=['last_run_at', 'last_found', 'total_found', 'last_error'])
    return out


def run_due_searches(workspace=None, now=None, min_hours=20, **kwargs):
    """Run every active search that has not run in the last `min_hours` hours (once a day by default)."""
    now = now or timezone.now()
    qs = SavedSearch.objects.filter(is_active=True).select_related('workspace__owner', 'sequence')
    if workspace is not None:
        qs = qs.filter(workspace=workspace)
    totals = {'searches': 0, 'found': 0, 'researched': 0, 'enrolled': 0, 'errors': 0}
    cutoff = now - timedelta(hours=min_hours)
    for search in qs:
        if search.last_run_at and search.last_run_at > cutoff:
            continue
        out = run_saved_search(search, now=now, **kwargs)
        totals['searches'] += 1
        totals['found'] += out['found']
        totals['researched'] += out['researched']
        totals['enrolled'] += out['enrolled']
        totals['errors'] += 1 if out['error'] else 0
    return totals
