"""Audience building and throttled sending for email campaigns. Run by run_automation (cron) or the 'Send next batch' button."""
import hashlib
import json
import logging
import time
from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from apps.accounts.services import MailerError, base_public_url, compose_message, get_user_settings
from apps.automation.models import Enrollment
from apps.automation.rendering import first_name_for, render_text
from apps.automation.services import STOP_LEAD_STATUSES, in_send_window, is_suppressed, send_raw_email, suppress
from apps.crm.models import CRMActivity
from apps.leads.models import Lead
from apps.outreach.models import LeadMessage

from . import compliance
from .models import CampaignRecipient, EmailCampaign

log = logging.getLogger(__name__)

DEFAULT_STATUSES = ('NEW', 'CONTACTED')


def site_url(workspace):
    """Public address of the agency website (what {{website_link}} points to), '' when it cannot be built."""
    base = base_public_url(workspace.owner)
    site = getattr(workspace, 'site', None)
    if not base or site is None:
        return ''
    return f'{base}/site/{workspace.slug}/'


def _split(value):
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [v.strip() for v in (value or '').split(',') if v.strip()]


def audience_queryset(workspace, countries=(), cities=(), industries=(), statuses=DEFAULT_STATUSES, min_score=0, skip_in_sequences=True):
    """Leads with a usable email that match the filters (suppressed addresses are removed later, per address)."""
    qs = Lead.objects.filter(workspace=workspace).exclude(email='')
    countries, cities, industries, statuses = _split(countries), _split(cities), _split(industries), _split(statuses)
    if countries:
        q = Q()
        for c in countries:
            q |= Q(country__iexact=c)
        qs = qs.filter(q)
    if cities:
        q = Q()
        for c in cities:
            q |= Q(city__iexact=c)
        qs = qs.filter(q)
    if industries:
        qs = qs.filter(industry__in=industries)
    qs = qs.filter(status__in=[s for s in statuses if s not in STOP_LEAD_STATUSES] or DEFAULT_STATUSES)
    if min_score:
        qs = qs.filter(opportunity_score__gte=int(min_score))
    if skip_in_sequences:
        qs = qs.exclude(enrollments__status='ACTIVE')
    return qs.distinct()


def campaign_audience(campaign):
    return audience_queryset(campaign.workspace, campaign.country_list, campaign.city_list, campaign.industry_list,
                             campaign.status_list, campaign.min_score, campaign.skip_in_sequences)


def audience_summary(workspace, **filters):
    """(count of addresses that can really be emailed, up to 5 sample leads). Dedupes by address and drops suppressed ones."""
    seen, sample, count = set(), [], 0
    suppressed = set(e.lower() for e in workspace.suppressions.values_list('email', flat=True))
    for lead in audience_queryset(workspace, **filters).order_by('-opportunity_score', 'id').iterator():
        email = lead.email.strip().lower()
        if email in seen or email in suppressed:
            continue
        seen.add(email)
        count += 1
        if len(sample) < 5:
            sample.append(lead)
    return count, sample


def start_problems(campaign, count):
    """Reasons this campaign must not start yet (empty list = good to go)."""
    problems = []
    s = get_user_settings(campaign.workspace.owner)
    if not s.smtp_ready:
        problems.append('Email is not set up. Open Settings > Email and add your SMTP details.')
    if not base_public_url(campaign.workspace.owner):
        problems.append('Set your Public site URL (Settings > Agency). Every marketing email must contain a working unsubscribe link.')
    if count == 0:
        problems.append('No lead matches this audience (they need an email, must not have unsubscribed, and must be in the chosen stages).')
    if not (get_user_settings(campaign.workspace.owner).postal_address or '').strip():
        problems.append('Add your business postal address (Settings > Email). Anti-spam laws require it in every marketing email.')
    if not campaign.confirmed_lawful:
        problems.append('Tick the box confirming you may email these contacts.')
    if not (campaign.body or '').strip() or not (campaign.subject or '').strip():
        problems.append('Write a subject and a message first.')
    return problems


def filters_of(campaign):
    return dict(countries=campaign.country_list, cities=campaign.city_list, industries=campaign.industry_list,
                statuses=campaign.status_list, min_score=campaign.min_score, skip_in_sequences=campaign.skip_in_sequences)


def fingerprint(campaign):
    """A hash of everything the owner approves: the message, the audience rules, the limits and the sender footer.
    If any of it changes afterwards, the approval no longer matches and the campaign cannot send."""
    s = get_user_settings(campaign.workspace.owner)
    payload = {
        'subject': campaign.subject, 'body': campaign.body, 'countries': campaign.countries, 'cities': campaign.cities,
        'industries': campaign.industries, 'statuses': campaign.statuses, 'min_score': campaign.min_score,
        'skip': campaign.skip_in_sequences, 'daily': campaign.daily_limit,
        'scheduled': campaign.scheduled_at.isoformat() if campaign.scheduled_at else '',
        'footer': s.email_footer, 'signature': s.email_signature, 'postal': s.postal_address,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode('utf-8')).hexdigest()


def audience_countries(workspace, **filters):
    """One country string per person who would really be emailed (same de-duplication as the audience count)."""
    suppressed = set(e.lower() for e in workspace.suppressions.values_list('email', flat=True))
    seen, countries = set(), []
    for email, country in audience_queryset(workspace, **filters).order_by('-opportunity_score', 'id').values_list('email', 'country').iterator():
        email = (email or '').strip().lower()
        if not email or email in seen or email in suppressed:
            continue
        seen.add(email)
        countries.append(country)
    return countries


def regional_notes(campaign):
    if campaign.status == 'DRAFT' or campaign.status == 'APPROVED':
        countries = audience_countries(campaign.workspace, **filters_of(campaign))
    else:
        countries = list(campaign.recipients.filter(status='PENDING').values_list('lead__country', flat=True))
    return compliance.regional_notes(countries)


def preview(campaign):
    """Exactly what a recipient gets, using the first real person of the audience (or a sample when there is none yet)."""
    lead = None
    if campaign.status in ('DRAFT', 'APPROVED'):
        lead = audience_queryset(campaign.workspace, **filters_of(campaign)).order_by('-opportunity_score', 'id').first()
    if lead is None:
        lead = Lead(workspace=campaign.workspace, business_name='Sample Business', city='Karachi', industry='Other', email='sample@example.com')
    recipient = CampaignRecipient(campaign=campaign, lead=lead, email=(lead.email or 'sample@example.com').strip().lower())
    subject, body, _unsub, _link = render_for(recipient)
    return {'subject': subject, 'body': body, 'business': lead.business_name, 'email': recipient.email}


def approval_is_current(campaign):
    """True when an approval exists and the content still matches it (legacy campaigns without a fingerprint count as approved)."""
    if campaign.approved_at is None:
        return False
    return (not campaign.approval_fingerprint) or campaign.approval_fingerprint == fingerprint(campaign)


def approve_campaign(campaign, user, confirm_lawful=False, confirm_reviewed=False, confirm_regional=False, now=None):
    """The owner approves this exact message and audience. Returns (ok, message). Nothing can send before this."""
    now = now or timezone.now()
    if campaign.status not in ('DRAFT', 'PAUSED'):
        return False, 'Only a draft, or a paused campaign whose content changed, can be approved.'
    if campaign.status == 'DRAFT':
        count, _sample = audience_summary(campaign.workspace, **filters_of(campaign))
    else:
        count = campaign.recipients.filter(status='PENDING').count()
    notes = regional_notes(campaign)
    must_ack = compliance.needs_regional_ack(notes)

    campaign.confirmed_lawful = bool(confirm_lawful)
    problems = start_problems(campaign, count)
    if not confirm_reviewed:
        problems.append('Tick the box confirming you read the message preview.')
    if must_ack and not confirm_regional:
        problems.append('Confirm the consent points for: ' + ', '.join(n['label'] for n in must_ack) + '.')
    if problems:
        return False, ' '.join(problems)

    acks = '; '.join(f"{n['label']} ({n['count']})" for n in must_ack) or 'none needed'
    campaign.approved_at, campaign.approved_by = now, user
    campaign.approval_fingerprint = fingerprint(campaign)
    campaign.approved_audience = count
    campaign.approval_notes = (f"Approved by {user.email or user.username} on {timezone.localtime(now):%Y-%m-%d %H:%M}. "
                               f"Lawful basis confirmed; preview read; regional consent acknowledged: {acks}.")
    campaign.last_error = ''
    if campaign.status == 'DRAFT':
        campaign.status = 'APPROVED'
    campaign.save()
    return True, ('Approved. Review it once more and press Start when you are ready.' if campaign.status == 'APPROVED'
                  else 'Approved again. You can resume sending.')


def revoke_approval(campaign):
    """Back to a draft. Used when the owner edits an approved campaign or withdraws the approval."""
    if campaign.status == 'APPROVED':
        campaign.status = 'DRAFT'
    campaign.approved_at, campaign.approved_by = None, None
    campaign.approval_fingerprint, campaign.approved_audience, campaign.approval_notes = '', 0, ''
    campaign.save(update_fields=['status', 'approved_at', 'approved_by', 'approval_fingerprint', 'approved_audience', 'approval_notes'])


def start_campaign(campaign, now=None):
    """Freeze the audience into recipients and switch to SENDING. Only an approved campaign can start. Returns (ok, message)."""
    now = now or timezone.now()
    if campaign.status in ('SENDING', 'PAUSED', 'DONE'):
        return False, 'This campaign was already started.'
    if campaign.status != 'APPROVED' or campaign.approved_at is None:
        return False, 'Approve the campaign first. Nothing is sent without your approval.'
    if not approval_is_current(campaign):
        revoke_approval(campaign)
        return False, 'The message, audience rules or footer changed after you approved it. Review it and approve again.'
    count, _sample = audience_summary(campaign.workspace, **filters_of(campaign))
    if count > campaign.approved_audience:
        approved = campaign.approved_audience
        revoke_approval(campaign)
        return False, f'The audience grew after you approved it ({approved} people then, {count} now). Review it and approve again.'
    problems = start_problems(campaign, count)
    if problems:
        return False, ' '.join(problems)
    seen = set()
    suppressed = set(e.lower() for e in campaign.workspace.suppressions.values_list('email', flat=True))
    rows = []
    for lead in campaign_audience(campaign).order_by('-opportunity_score', 'id').iterator():
        email = lead.email.strip().lower()
        if email in seen or email in suppressed:
            continue
        seen.add(email)
        rows.append(CampaignRecipient(campaign=campaign, lead=lead, email=email))
    CampaignRecipient.objects.bulk_create(rows, ignore_conflicts=True)
    campaign.status, campaign.started_at, campaign.last_error = 'SENDING', now, ''
    campaign.save(update_fields=['status', 'started_at', 'last_error'])
    return True, f'Started. {len(rows)} people will receive it, {campaign.daily_limit} per day at most.'


def render_for(recipient):
    """(subject, text body with footer + unsubscribe link, unsubscribe url, click-tracked website url)."""
    campaign = recipient.campaign
    ws = campaign.workspace
    user = ws.owner
    base = base_public_url(user)
    unsub = f'{base}/m/u/{recipient.token}/' if base else ''
    site = site_url(ws)
    link = f'{base}/m/c/{recipient.token}/' if (base and site) else (site or '')
    lead = recipient.lead
    ctx = {
        'first_name': first_name_for(lead) if lead.pk else 'there', 'business_name': lead.business_name, 'city': lead.city or 'your city',
        'industry': (lead.industry or 'local').lower(), 'website_link': link or (base or ''),
        'sender_name': user.full_name or user.username, 'unsubscribe_link': unsub,
    }
    subject = render_text(campaign.subject, ctx)
    text = render_text(campaign.body, ctx)
    full = compose_message(user, text, '')
    postal = (get_user_settings(user).postal_address or '').strip()
    if postal:
        full += f'\n{postal}'
    full += f'\n\nIf you do not want these emails, unsubscribe here: {unsub}'
    return subject, full, unsub, link


def _sent_today(campaign, now):
    start = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    return campaign.recipients.filter(status='SENT', sent_at__gte=start).count()


def _finish_if_done(campaign, now):
    if campaign.status == 'SENDING' and not campaign.recipients.filter(status='PENDING').exists():
        campaign.status, campaign.finished_at = 'DONE', now
        campaign.save(update_fields=['status', 'finished_at'])


def send_recipient(recipient, now, sender=None):
    """Send one email. Returns 'sent' | 'skipped' | 'failed' | 'auth'."""
    sender = sender or send_raw_email
    campaign = recipient.campaign
    ws = campaign.workspace
    user = ws.owner
    lead = recipient.lead
    if getattr(lead, 'email_status', '') == 'invalid' and getattr(settings, 'EMAIL_VERIFIER_BLOCK_INVALID', True):
        recipient.status, recipient.error = 'SKIPPED', 'Email verified as invalid'
        recipient.save(update_fields=['status', 'error'])
        return 'skipped'
    if is_suppressed(ws, recipient.email) or lead.status in STOP_LEAD_STATUSES or (lead.email or '').strip().lower() != recipient.email:
        recipient.status, recipient.error = 'SKIPPED', 'Unsubscribed, in conversation, or email changed'
        recipient.save(update_fields=['status', 'error'])
        return 'skipped'
    subject, body, unsub, _link = render_for(recipient)
    s = get_user_settings(user)
    mailto = f'<mailto:{s.reply_to or user.email}?subject=unsubscribe>, ' if (s.reply_to or user.email) else ''
    headers = {'List-Unsubscribe': f'{mailto}<{unsub}>', 'List-Unsubscribe-Post': 'List-Unsubscribe=One-Click', 'Precedence': 'bulk'}
    try:
        sender(user, recipient.email, subject, body, headers=headers)
    except MailerError as exc:
        text = str(exc)
        if 'recipient address was refused' in text:
            suppress(ws, recipient.email, 'BOUNCED')
            recipient.status, recipient.error = 'FAILED', text[:300]
            recipient.save(update_fields=['status', 'error'])
            return 'failed'
        recipient.status, recipient.error = 'FAILED', text[:300]
        recipient.save(update_fields=['status', 'error'])
        return 'auth' if ('username/password' in text or 'not set up yet' in text) else 'failed'
    recipient.status, recipient.sent_at, recipient.error = 'SENT', now, ''
    recipient.save(update_fields=['status', 'sent_at', 'error'])
    LeadMessage.objects.create(lead=lead, channel='EMAIL', direction='OUTBOUND', sender=user.email, recipient=recipient.email,
                               subject=subject, body=body)
    CRMActivity.objects.create(lead=lead, user=user, activity_type='EMAIL_SENT',
                               description=f"Email campaign '{campaign.name}' sent to {recipient.email}")
    if lead.status == 'NEW':
        lead.status = 'CONTACTED'
        lead.save(update_fields=['status'])
    return 'sent'


def send_batch(campaign=None, workspace=None, now=None, max_emails=None, sender=None, ignore_window=False, pause=0):
    """Send the next emails of every running campaign, respecting window, daily limits and a per-run cap."""
    now = now or timezone.now()
    sender = sender or send_raw_email
    per_run = max_emails if max_emails is not None else getattr(settings, 'MARKETING_BATCH_PER_RUN', 15)
    stats = {'sent': 0, 'failed': 0, 'skipped': 0, 'outside_window': False, 'paused': 0}
    if not (ignore_window or in_send_window(now)):
        stats['outside_window'] = True
        return stats
    qs = EmailCampaign.objects.filter(status='SENDING', approved_at__isnull=False).filter(Q(scheduled_at__isnull=True) | Q(scheduled_at__lte=now))
    qs = qs.select_related('workspace__owner')
    if campaign is not None:
        qs = qs.filter(pk=campaign.pk)
    if workspace is not None:
        qs = qs.filter(workspace=workspace)
    for c in qs:
        if not approval_is_current(c):
            c.status, c.last_error = 'PAUSED', 'The message, audience rules or footer changed after approval. Approve it again to continue.'
            c.save(update_fields=['status', 'last_error'])
            stats['paused'] += 1
            continue
        room = min(c.daily_limit - _sent_today(c, now), per_run - stats['sent'])
        consecutive_fail = 0
        while room > 0:
            rec = (c.recipients.filter(status='PENDING').select_related('lead', 'campaign__workspace__owner').order_by('id').first())
            if rec is None:
                break
            result = send_recipient(rec, now, sender=sender)
            if result == 'sent':
                stats['sent'] += 1
                room -= 1
                consecutive_fail = 0
                if pause:
                    time.sleep(pause)
            elif result == 'skipped':
                stats['skipped'] += 1
            else:
                stats['failed'] += 1
                consecutive_fail += 1
                if result == 'auth' or consecutive_fail >= 5:
                    c.status, c.last_error = 'PAUSED', (rec.error or 'Too many failures in a row')[:300]
                    c.save(update_fields=['status', 'last_error'])
                    stats['paused'] += 1
                    break
        _finish_if_done(c, now)
    return stats


def send_test(campaign, to_email, sender=None):
    """One real email to the owner so they can see exactly what recipients get. Uses a dummy lead for the placeholders."""
    sender = sender or send_raw_email
    ws = campaign.workspace
    user = ws.owner
    fake_lead = Lead(workspace=ws, business_name='Sample Business', city='Karachi', industry='Other', email=to_email)
    fake = CampaignRecipient(campaign=campaign, lead=fake_lead, email=to_email)
    subject, body, unsub, _ = render_for(fake)
    sender(user, to_email, f'[TEST] {subject}', body, headers={'List-Unsubscribe': f'<{unsub}>', 'List-Unsubscribe-Post': 'List-Unsubscribe=One-Click'} if unsub else None)


def record_click(recipient):
    now = timezone.now()
    recipient.click_count += 1
    recipient.clicked_at = recipient.clicked_at or now
    recipient.save(update_fields=['click_count', 'clicked_at'])


def unsubscribe_recipient(recipient):
    ws = recipient.campaign.workspace
    suppress(ws, recipient.email, 'UNSUBSCRIBED')
    recipient.unsubscribed_at = timezone.now()
    recipient.save(update_fields=['unsubscribed_at'])
    CampaignRecipient.objects.filter(campaign__workspace=ws, email=recipient.email, status='PENDING').update(
        status='SKIPPED', error='Unsubscribed')
    Enrollment.objects.filter(lead__workspace=ws, lead__email__iexact=recipient.email, status__in=('ACTIVE', 'PAUSED')).update(
        status='UNSUBSCRIBED', next_send_at=None)


def stats(campaign):
    qs = campaign.recipients
    sent = qs.filter(status='SENT').count()
    clicked = qs.filter(click_count__gt=0).count()
    return {
        'total': qs.count(), 'sent': sent, 'pending': qs.filter(status='PENDING').count(),
        'failed': qs.filter(status='FAILED').count(), 'skipped': qs.filter(status='SKIPPED').count(),
        'clicked': clicked, 'unsubscribed': qs.filter(unsubscribed_at__isnull=False).count(),
        'click_rate': round(100 * clicked / sent, 1) if sent else 0,
        'sent_today': _sent_today(campaign, timezone.now()),
    }


def picker_data(workspace):
    """Everything the country / city pickers on the campaign form need.

    Countries: every country plus any spelling your own leads use, with how many emailable leads you have there.
    Cities: well-known cities per country, plus the cities your own leads are in (with counts).
    Only leads that have an email count, because those are the only people a campaign can reach.
    """
    from django.db.models import Count
    from apps.leads.world_cities import PRESET_CITIES
    from apps.leads.worldwide import COUNTRIES

    rows = (Lead.objects.filter(workspace=workspace).exclude(email='')
            .values('country', 'city').annotate(n=Count('id')))
    by_country, by_city = {}, {}
    for r in rows:
        country, city = (r['country'] or '').strip(), (r['city'] or '').strip()
        if country:
            by_country[country.lower()] = by_country.get(country.lower(), 0) + r['n']
        if city:
            key = (country.lower(), city.lower())
            by_city[key] = {'city': city, 'country': country, 'leads': by_city.get(key, {}).get('leads', 0) + r['n']}
    known = {c.lower() for c in COUNTRIES}
    countries = [{'name': c, 'leads': by_country.get(c.lower(), 0)} for c in COUNTRIES]
    seen = {}
    for r in rows:  # spellings used by your own leads that are not in the standard list (e.g. "UAE")
        c = (r['country'] or '').strip()
        if c and c.lower() not in known and c.lower() not in seen:
            seen[c.lower()] = {'name': c, 'leads': by_country[c.lower()]}
    countries += list(seen.values())
    # well-known cities: the curated list first, then every other city we know for that country (no duplicates)
    from apps.autoleads.locations import LOCATIONS
    presets = {k: list(vals) for k, vals in PRESET_CITIES.items()}
    for loc in LOCATIONS:
        have = presets.setdefault(loc['name'], [])
        known_cities = {c.lower() for c in have}
        have.extend(c for c in loc['cities'] if c.lower() not in known_cities)
    return {'countries': countries, 'preset_cities': presets, 'lead_cities': list(by_city.values())}
