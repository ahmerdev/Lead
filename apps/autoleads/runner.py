"""Runs a LeadAgent: search Google Maps, judge every place, save the proper ones as leads.

Everything slow or external (the browser, website audits, AI research) can be replaced through arguments, which is how the
tests run without internet.
"""
import logging
import os
import queue
import subprocess
import sys
import threading
from datetime import timedelta

from django.conf import settings
from django.db import close_old_connections
from django.utils import timezone

from apps.leads import gap_finder

from . import qualify
from .maps_scraper import ScrapeError, search_places
from .models import AgentRun, LeadAgent

log = logging.getLogger(__name__)

STALE_AFTER = timedelta(minutes=12)       # a RUNNING run that has not written anything for this long is dead
MAX_RESEARCH_PER_RUN = 15
SOURCE = 'MAPS_AGENT'


# --------------------------------------------------------------------------
# Run bookkeeping
# --------------------------------------------------------------------------
def mark_stale_runs(workspace=None, now=None):
    now = now or timezone.now()
    qs = AgentRun.objects.filter(status='RUNNING', updated_at__lt=now - STALE_AFTER)
    if workspace is not None:
        qs = qs.filter(agent__workspace=workspace)
    for run in qs:
        run.status = 'FAILED'
        run.finished_at = now
        run.error = run.error or 'The run stopped unexpectedly (no activity for 12 minutes). Check the log and try again.'
        run.save(update_fields=['status', 'finished_at', 'error', 'updated_at'])


def start_run(agent):
    """Create the run record. Returns (run, None) or (None, reason) when one is already running."""
    mark_stale_runs(agent.workspace)
    if agent.runs.filter(status='RUNNING').exists():
        return None, 'This agent is already running. Wait for it to finish.'
    return AgentRun.objects.create(agent=agent), None


def spawn_run(agent):
    """Start a run in a separate process (so the website stays fast and the browser is isolated). Returns (run, error)."""
    run, err = start_run(agent)
    if err:
        return None, err
    manage = os.path.join(str(settings.BASE_DIR), 'manage.py')
    cmd = [sys.executable, manage, 'run_lead_agents', '--agent', str(agent.pk), '--run', str(run.pk)]
    log_dir = os.path.join(str(settings.BASE_DIR), 'logs')
    try:
        os.makedirs(log_dir, exist_ok=True)
        out = open(os.path.join(log_dir, f'autoleads_run_{run.pk}.log'), 'ab')
        kwargs = {'stdout': out, 'stderr': out, 'stdin': subprocess.DEVNULL, 'cwd': str(settings.BASE_DIR)}
        if os.name == 'nt':
            kwargs['creationflags'] = getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
        else:
            kwargs['start_new_session'] = True
        subprocess.Popen(cmd, **kwargs)
    except Exception as exc:
        run.status = 'FAILED'
        run.finished_at = timezone.now()
        run.error = f'Could not start the background run: {exc}'[:500]
        run.save(update_fields=['status', 'finished_at', 'error', 'updated_at'])
        return None, run.error
    return run, None


def due_agents(now=None):
    now = now or timezone.now()
    return [a for a in LeadAgent.objects.filter(is_active=True).select_related('workspace__owner', 'sequence') if a.is_due(now)]


# --------------------------------------------------------------------------
# The run itself
# --------------------------------------------------------------------------
DIAL_CODES = {   # international dial code -> country name (as used in Lead.country); longest match wins
    '971': 'United Arab Emirates', '966': 'Saudi Arabia', '974': 'Qatar', '965': 'Kuwait', '968': 'Oman', '973': 'Bahrain',
    '92': 'Pakistan', '91': 'India', '880': 'Bangladesh', '94': 'Sri Lanka', '977': 'Nepal', '93': 'Afghanistan',
    '44': 'United Kingdom', '353': 'Ireland', '49': 'Germany', '33': 'France', '39': 'Italy', '34': 'Spain', '31': 'Netherlands',
    '90': 'Turkey', '20': 'Egypt', '962': 'Jordan', '961': 'Lebanon', '964': 'Iraq', '98': 'Iran',
    '61': 'Australia', '64': 'New Zealand', '60': 'Malaysia', '65': 'Singapore', '62': 'Indonesia', '63': 'Philippines',
    '66': 'Thailand', '86': 'China', '81': 'Japan', '82': 'South Korea', '27': 'South Africa', '234': 'Nigeria', '254': 'Kenya',
}


def country_from_phone(phone):
    """Country of an international number (+971 ... / 00971 ...). '' when the number is local or unknown (+1 is ambiguous)."""
    raw = (phone or '').strip()
    if not (raw.startswith('+') or raw.startswith('00')):
        return ''
    digits = ''.join(ch for ch in raw if ch.isdigit())
    if raw.startswith('00'):
        digits = digits[2:]
    for length in (3, 2):
        name = DIAL_CODES.get(digits[:length])
        if name:
            return name
    return ''


def _save_lead(agent, place, ev):
    """Create the Lead for one accepted place (re-uses the Gap Finder's saver, then tags it as an Auto Lead Agent find)."""
    audit = ev['audit']
    target_country = agent.country or 'Pakistan'
    phone_country = country_from_phone(place.get('phone', ''))
    # A "Jeddah" search can return Dubai businesses: trust the phone's country code over the agent's target.
    aliases = {'uk': 'united kingdom', 'great britain': 'united kingdom', 'uae': 'united arab emirates', 'ksa': 'saudi arabia',
               'usa': 'united states', 'korea': 'south korea'}
    target_norm = aliases.get(target_country.strip().lower(), target_country.strip().lower())
    foreign = bool(phone_country) and phone_country.lower() != target_norm
    cand = {
        'external_id': f"gmaps:{place['place_key']}",
        'business_name': place['name'],
        'website': place.get('website', ''),
        'phone': place.get('phone', ''),
        'email': ev['email'],
        # the agent's city is only a fallback when the place really is in the target country
        'city': ev['city'] or ('' if foreign else (agent.city_list[0] if agent.city_list else '')),
        'country': phone_country if foreign else target_country,
        'industry': qualify.guess_industry(place),
        'website_source': 'Google Maps listing',
        'source_url': place.get('maps_url', ''),
        'client_type': '' if ev['agency'] else 'WEB_GAP',      # agency prospects are partners, not website-gap clients
    }
    audit_for_save = dict(audit)
    audit_for_save['services'] = ev['services']
    if ev['agency']:
        audit_for_save['gap'] = 0
    lead, created = gap_finder.save_candidate(agent.workspace, cand, audit_for_save, ev['size'], ev['size_reasons'])
    if not created:                    # an older lead matched: leave its source / notes alone
        return lead, False
    lead.source = SOURCE
    lead.gap_report = qualify.report_for(place, ev)
    lead.opportunity_score = ev['score']
    lead.notes = (lead.notes + '\n' if lead.notes else '') + f'Found by Auto Lead Agent "{agent.name}"' + (' (agency prospect)' if ev['agency'] else '')
    lead.save()
    return lead, created


# --------------------------------------------------------------------------
# Browser in its own thread
# --------------------------------------------------------------------------
def search_places_threaded(query, limit=30, log_fn=None, **kwargs):
    """Same as search_places(), but the Playwright browser runs in a helper thread.

    Playwright's sync API keeps an asyncio loop running in the thread that started it, and Django then refuses every
    database call there ("You cannot call this from an async context"). Here the browser thread only scrapes; places
    and log lines are handed to the calling thread through a queue, and ALL database work stays in the calling thread.
    """
    log_fn = log_fn or (lambda msg: None)
    box = queue.Queue(maxsize=2)
    stop = threading.Event()

    def put(item):
        while not stop.is_set():
            try:
                box.put(item, timeout=0.5)
                return True
            except queue.Full:
                continue
        return False

    def worker():
        try:
            for place in search_places(query, limit=limit, log_fn=lambda m: put(('log', m)), **kwargs):
                if not put(('place', place)):
                    break
        except BaseException as exc:          # ScrapeError and anything unexpected go back to the caller
            put(('error', exc))
        finally:
            put(('done', None))

    thread = threading.Thread(target=worker, name='autoleads-browser', daemon=True)
    thread.start()
    try:
        while True:
            kind, payload = box.get()
            if kind == 'log':
                log_fn(payload)
            elif kind == 'place':
                yield payload
            elif kind == 'error':
                raise payload
            else:
                break
    finally:
        stop.set()
        thread.join(timeout=60)


def run_agent(agent, run=None, scraper=None, auditor=None, emailer=None, researcher=None, enroller=None, now=None, verifier=None):
    """Run one agent now (blocking). Returns the finished AgentRun.
    `verifier(leads)` (optional) checks the emails of the leads that were just saved."""
    scraper = scraper or search_places_threaded
    now = now or timezone.now()
    if run is None:
        run, err = start_run(agent)
        if err:
            raise RuntimeError(err)
    run.add_log(f'Agent "{agent.name}" started - target {agent.per_run} lead(s), mode {agent.get_mode_display()}.')

    per_run = max(1, min(int(agent.per_run or 15), 50))
    queries = agent.queries()
    error = ''
    saved_leads = []
    try:
        if not queries:
            raise ScrapeError('Add at least one search keyword and a city.')
        index = qualify.ExistingIndex(agent.workspace)
        for query in queries:
            if len(saved_leads) >= per_run:
                break
            run.add_log(f'Searching Google Maps: {query}')
            # read a few more places than we need: many will be skipped (good website, duplicate ...)
            read_limit = min(max((per_run - len(saved_leads)) * 4, 20), 80)
            skip_reasons = {}
            try:
                for place in scraper(query, limit=read_limit, log_fn=lambda m: run.add_log(m)):
                    run.scraped += 1
                    ev = qualify.evaluate(place, agent, index, auditor=auditor, emailer=emailer)
                    if ev['duplicate']:
                        run.duplicates += 1
                    elif not ev['ok']:
                        run.skipped += 1
                        skip_reasons[ev['reason']] = skip_reasons.get(ev['reason'], 0) + 1
                    else:
                        lead, created = _save_lead(agent, place, ev)
                        index.add(lead.external_id, lead.website, lead.phone, lead.business_name, lead.city)
                        if created:
                            run.saved += 1
                            saved_leads.append(lead)
                            run.lead_ids = (run.lead_ids or []) + [lead.pk]
                            run.add_log(f"Saved: {lead.business_name} (score {lead.opportunity_score})" + (' [agency]' if ev['agency'] else ''), save=False)
                        else:
                            run.duplicates += 1
                    run.save()
                    if len(saved_leads) >= per_run:
                        break
            except ScrapeError as exc:
                error = str(exc)
                run.add_log(f'Stopped: {error}')
                break
            if skip_reasons:
                top = ', '.join(f'{n}x {r}' for r, n in sorted(skip_reasons.items(), key=lambda kv: -kv[1])[:4])
                run.add_log(f'Skipped for this search: {top}')

        run.save()
        owner = agent.workspace.owner
        if agent.auto_research and saved_leads:
            researcher = researcher or _default_researcher
            for lead in saved_leads[:MAX_RESEARCH_PER_RUN]:
                try:
                    researcher(lead, user=owner)
                    run.researched += 1
                except Exception:
                    log.exception('Research failed for lead %s', lead.pk)
            run.add_log(f'AI research done for {run.researched} lead(s).')
        if verifier and saved_leads:
            for lead in saved_leads:
                lead.refresh_from_db()        # research may have found an email
            verifier(saved_leads)
            bad = sum(1 for l in saved_leads if l.email_status == 'invalid')
            run.add_log(f'Emails verified for {len(saved_leads)} lead(s)' + (f' - {bad} invalid, they will not be emailed.' if bad else '.'))
        if agent.sequence_id and saved_leads:
            for lead in saved_leads:
                lead.refresh_from_db()        # research may have found an email
            enroller = enroller or _default_enroller
            run.enrolled = enroller(agent.sequence, saved_leads, now=now)['enrolled']
            run.add_log(f'Enrolled {run.enrolled} lead(s) in "{agent.sequence.name}" (first emails wait for your approval).')
    except ScrapeError as exc:
        error = str(exc)
    except Exception as exc:       # never leave a run stuck on RUNNING
        log.exception('Lead agent %s crashed', agent.pk)
        error = f'Unexpected error: {exc}'

    run.error = error[:500]
    run.status = 'FAILED' if (error and not run.saved) else 'DONE'
    run.finished_at = timezone.now()
    run.add_log(f'Finished: saved {run.saved}, duplicates {run.duplicates}, skipped {run.skipped}' + (f' - {error}' if error else ''), save=False)
    run.save()

    agent.last_run_at = run.finished_at
    agent.last_found = run.saved
    agent.total_found += run.saved
    agent.last_error = run.error
    agent.save(update_fields=['last_run_at', 'last_found', 'total_found', 'last_error'])
    return run


def _default_researcher(lead, user=None):
    from apps.ai_engine.research import research_lead
    return research_lead(lead, user=user)


def _default_enroller(sequence, leads, now=None):
    from apps.automation.services import enroll_leads
    return enroll_leads(sequence, leads, now=now)


def run_agent_by_ids(agent_id, run_id=None, **kwargs):
    """Entry point used by the management command (runs in its own process)."""
    close_old_connections()
    agent = LeadAgent.objects.select_related('workspace__owner', 'sequence').get(pk=agent_id)
    run = AgentRun.objects.filter(pk=run_id, agent=agent).first() if run_id else None
    if 'verifier' not in kwargs:
        from apps.leads.email_verification import default_verifier
        kwargs['verifier'] = default_verifier
    return run_agent(agent, run=run, **kwargs)
