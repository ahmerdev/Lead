import logging
import re
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils import timezone

from apps.accounts.services import MailerError, get_user_settings, send_user_email
from apps.crm.models import CRMActivity, FollowUp
from apps.leads.models import Lead

from .models import MAX_MESSAGE, ChatMessage, ChatSession

log = logging.getLogger(__name__)

CHAT_LEAD_SCORE = 85
OPEN_STAGES = ('NEW', 'CONTACTED')


def clean_text(value):
    value = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', (value or '')).strip()
    return value[:MAX_MESSAGE]


def clean_email(value):
    value = (value or '').strip().lower()[:254]
    if not value:
        return ''
    try:
        validate_email(value)
    except ValidationError:
        return None
    return value


def attach_lead(session):
    """A visitor who leaves an email becomes a Lead in the pipeline (stage Interested - they came to us)."""
    if session.lead_id or not session.visitor_email:
        return session.lead
    ws = session.workspace
    note = f'[Live chat] {session.messages.filter(sender="VISITOR").first().text[:300] if session.messages.exists() else ""}'
    lead = Lead.objects.filter(workspace=ws, email__iexact=session.visitor_email).first()
    if lead:
        lead.notes = f'{lead.notes}\n\n{note}'.strip()
        fields = ['notes', 'updated_at']
        if lead.status in OPEN_STAGES:
            lead.status = 'REPLIED'
            fields.append('status')
        lead.save(update_fields=fields)
    else:
        lead = Lead.objects.create(
            workspace=ws, business_name=(session.visitor_name or session.visitor_email)[:255], email=session.visitor_email,
            country='Not specified', industry='Other', status='INTERESTED', source='INBOUND',
            opportunity_score=CHAT_LEAD_SCORE, notes=note)
    CRMActivity.objects.create(lead=lead, user=ws.owner, activity_type='NOTE',
                               description=f'Started a live chat on your website ({session.display_name}).')
    FollowUp.objects.get_or_create(lead=lead, is_completed=False, scheduled_date=timezone.localdate(),
                                   defaults={'notes': 'Website live chat - reply today'})
    session.lead = lead
    session.save(update_fields=['lead'])
    return lead


def start_session(workspace, name, email, text, page='', ip_hash=''):
    session = ChatSession.objects.create(
        workspace=workspace, visitor_name=(name or '').strip()[:120], visitor_email=email or '', page=(page or '')[:200], ip_hash=ip_hash)
    add_visitor_message(session, text)
    attach_lead(session)
    return session


def add_visitor_message(session, text):
    msg = ChatMessage.objects.create(session=session, sender='VISITOR', text=text)
    ChatSession.objects.filter(pk=session.pk).update(
        status='OPEN', unread_owner=session.unread_owner + 1, last_message_at=msg.created_at, owner_notified=False)
    session.refresh_from_db()
    return msg


def add_owner_message(session, text):
    msg = ChatMessage.objects.create(session=session, sender='OWNER', text=text)
    ChatSession.objects.filter(pk=session.pk).update(unread_owner=0, last_message_at=msg.created_at, owner_notified=True)
    return msg


def serialise(msg):
    local = timezone.localtime(msg.created_at)
    return {'id': msg.id, 'who': msg.sender.lower(), 'text': msg.text, 'at': local.strftime('%H:%M'), 'day': local.strftime('%d %b %Y')}


def notify_waiting_chats(now=None, min_age_seconds=60, sender=send_user_email):
    """Cron: email the owner once about chats that have waited a minute without being opened. Returns how many emails."""
    now = now or timezone.now()
    sent = 0
    qs = (ChatSession.objects.filter(unread_owner__gt=0, owner_notified=False, last_message_at__lte=now - timedelta(seconds=min_age_seconds))
          .select_related('workspace__owner'))
    for session in qs:
        site = getattr(session.workspace, 'site', None)
        owner = session.workspace.owner
        session.owner_notified = True
        session.save(update_fields=['owner_notified'])
        if site is not None and not site.notify_owner:
            continue
        s = get_user_settings(owner)
        last = session.messages.filter(sender='VISITOR').last()
        body = (f'{session.display_name} is waiting for you in live chat.\n\n'
                f'Email: {session.visitor_email or "not given"}\nPage: {session.page or "-"}\n\n"{last.text if last else ""}"\n\n'
                'Open your dashboard > Live Chat to answer.')
        try:
            sender(owner, s.reply_to or owner.email, f'Live chat waiting: {session.display_name}', body)
            sent += 1
        except MailerError as exc:
            log.info('Live chat notification not sent: %s', exc)
    return sent
