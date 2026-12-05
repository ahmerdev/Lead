"""Turning a website inquiry into a Lead (and telling the owner about it)."""
import logging
from datetime import timedelta

from django.utils import timezone

from apps.accounts.services import MailerError, get_user_settings, send_user_email
from apps.crm.models import CRMActivity, FollowUp
from apps.leads.models import Lead

from .models import Inquiry
from .security import is_public_url

log = logging.getLogger(__name__)

INBOUND_SCORE = 90   # someone asked us for help: that is the hottest lead there is
OPEN_STAGES = ('NEW', 'CONTACTED')


def _lead_for(inquiry):
    existing = Lead.objects.filter(workspace=inquiry.workspace, email__iexact=inquiry.email).first()
    note = (f"[Website {inquiry.get_kind_display()}] {inquiry.service_label or 'No service chosen'}"
            f"{' | budget ' + inquiry.get_budget_display() if inquiry.budget else ''}\n{inquiry.message}".strip())
    if existing:
        existing.notes = f"{existing.notes}\n\n{note}".strip()
        update = ['notes', 'updated_at']
        if existing.status in OPEN_STAGES:
            existing.status = 'REPLIED'
            update.append('status')
        if not existing.phone and inquiry.phone:
            existing.phone = inquiry.phone
            update.append('phone')
        if not existing.website and inquiry.website:
            existing.website = inquiry.website
            update.append('website')
        existing.save(update_fields=update)
        return existing
    return Lead.objects.create(
        workspace=inquiry.workspace,
        business_name=(inquiry.company or inquiry.name)[:255],
        website=inquiry.website,
        email=inquiry.email,
        phone=inquiry.phone,
        country=inquiry.country or 'Not specified',
        industry='Other',
        status='INTERESTED',          # they contacted us - skip the cold stages
        source='INBOUND',
        opportunity_score=INBOUND_SCORE,
        notes=note,
    )


def create_inquiry(workspace, data, ip_hash='', source_page=''):
    """Store the inquiry, create/update the Lead, log it in the CRM and schedule a same-day follow-up."""
    from .models import Service

    service = None
    label = (data.get('service') or '').strip()
    if label:
        service = Service.objects.filter(workspace=workspace, slug=label).first()
        label = service.title if service else label[:120]
    inquiry = Inquiry.objects.create(
        workspace=workspace, kind=data.get('kind') or 'QUOTE', name=data['name'], email=data['email'].lower(),
        phone=data.get('phone', ''), company=data.get('company', ''), website=data.get('website', ''),
        country=data.get('country', ''), service=service, service_label=label, budget=data.get('budget', ''),
        message=data.get('message', ''), source_page=source_page[:200], ip_hash=ip_hash)

    lead = _lead_for(inquiry)
    inquiry.lead = lead
    inquiry.save(update_fields=['lead'])
    CRMActivity.objects.create(
        lead=lead, user=workspace.owner, activity_type='NOTE',
        description=f"Inbound website {inquiry.get_kind_display().lower()} from {inquiry.name}"
                    f"{' about ' + inquiry.service_label if inquiry.service_label else ''}.")
    FollowUp.objects.get_or_create(
        lead=lead, is_completed=False, scheduled_date=timezone.localdate(),
        defaults={'notes': 'Inbound website inquiry - reply today'})
    notify_owner(inquiry)
    send_auto_reply(inquiry)
    return inquiry


def notify_owner(inquiry):
    site = getattr(inquiry.workspace, 'site', None)
    if site is not None and not site.notify_owner:
        return False
    owner = inquiry.workspace.owner
    s = get_user_settings(owner)
    to = s.reply_to or owner.email
    body = (f"New {inquiry.get_kind_display().lower()} from your website\n\n"
            f"Name: {inquiry.name}\nEmail: {inquiry.email}\nPhone: {inquiry.phone or '-'}\nCompany: {inquiry.company or '-'}\n"
            f"Website: {inquiry.website or '-'}\nService: {inquiry.service_label or '-'}\n"
            f"Budget: {inquiry.get_budget_display() or '-'}\n\n{inquiry.message}\n\n"
            "Open your dashboard > My Website > Inquiries to answer. The lead is already in your pipeline.")
    try:
        send_user_email(owner, to, f"New website inquiry: {inquiry.name}", body)
        return True
    except MailerError as exc:       # mailbox not set up: the dashboard still shows the inquiry
        log.info('Owner notification not sent: %s', exc)
        return False


def send_auto_reply(inquiry):
    site = getattr(inquiry.workspace, 'site', None)
    if site is None or not site.auto_reply_enabled:
        return False
    owner = inquiry.workspace.owner
    agency = get_user_settings(owner).display_agency_name
    body = (f"Hi {inquiry.name.split()[0]},\n\nThanks for contacting {agency}. We received your message and "
            "will reply personally within one business day.\n\n"
            f"Regards,\n{agency}")
    try:
        send_user_email(owner, inquiry.email, f"We received your message - {agency}", body)
        return True
    except MailerError as exc:
        log.info('Auto reply not sent: %s', exc)
        return False


def audit_inbound_leads(workspace=None, limit=5, scan=None):
    """Audit websites that visitors typed into the form. Skips anything that is not a public address.

    Returns the number of audits run. Run from run_automation so the public request is never slowed down.
    """
    if scan is None:
        from apps.scanner.services import scan_lead_website as scan
    leads = Lead.objects.filter(source='INBOUND').exclude(website='').filter(website_checked_at__isnull=True)
    if workspace is not None:
        leads = leads.filter(workspace=workspace)
    done = 0
    for lead in leads.order_by('created_at')[:limit]:
        if not is_public_url(lead.website):
            lead.website_checked_at = timezone.now()
            lead.is_website_live = False
            lead.save(update_fields=['website_checked_at', 'is_website_live'])
            continue
        try:
            scan(lead)
            done += 1
        except Exception:                       # one bad site must not stop the run
            log.exception('Audit of inbound lead %s failed', lead.pk)
    return done
