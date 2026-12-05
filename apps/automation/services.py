"""
Outreach automation engine: enrol leads in a sequence, send each due step from the user's OWN mailbox,
stop the moment someone replies, and never email anyone who unsubscribed or bounced.

Run it on a schedule:   python manage.py run_automation
"""
import logging
import time
from datetime import timedelta
from email.utils import make_msgid

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.utils import timezone

from apps.accounts.services import (
    MailerError, _connection, _explain, _from_header, attach_html, base_public_url, compose_message, get_user_settings,
)
from apps.crm.models import CRMActivity
from apps.leads.models import Lead
from apps.outreach.models import LeadMessage
from .library import default_steps
from .models import Enrollment, PendingEmail, Sequence, SequenceStep, SentEmail, Suppression
from .rendering import build_context, render_text

log = logging.getLogger(__name__)

# Lead stages that mean "a human conversation has started": automation must not keep emailing.
STOP_LEAD_STATUSES = {'REPLIED', 'INTERESTED', 'PROPOSAL', 'WON', 'LOST'}


# ---------------------------------------------------------------------------
# Sequences & enrolment
# ---------------------------------------------------------------------------
def create_sequence(workspace, name, service='GENERAL', daily_limit=None):
    seq = Sequence.objects.create(
        workspace=workspace, name=name, service=service,
        daily_limit=daily_limit or getattr(settings, 'AUTOMATION_DAILY_SEND_LIMIT', 30),
    )
    for order, delay, subject, body in default_steps(service):
        SequenceStep.objects.create(sequence=seq, order=order, delay_days=delay, subject=subject, body=body)
    return seq


def is_suppressed(workspace, email):
    return bool(email) and Suppression.objects.filter(workspace=workspace, email__iexact=email.strip()).exists()


def suppress(workspace, email, reason='UNSUBSCRIBED'):
    if not email:
        return None
    obj, _ = Suppression.objects.get_or_create(
        workspace=workspace, email=email.strip().lower(), defaults={'reason': reason})
    return obj


def enroll_leads(sequence, leads, now=None):
    """Enrol leads that have an email, are not suppressed and are not already in this sequence.
    Returns {'enrolled': n, 'skipped_no_email': n, 'skipped_suppressed': n, 'skipped_existing': n}."""
    now = now or timezone.now()
    out = {'enrolled': 0, 'skipped_no_email': 0, 'skipped_suppressed': 0, 'skipped_existing': 0, 'skipped_invalid': 0}
    first = sequence.steps.order_by('order').first()
    if first is None:
        return out
    for lead in leads:
        if not (lead.email or '').strip():
            out['skipped_no_email'] += 1
        elif is_suppressed(sequence.workspace, lead.email):
            out['skipped_suppressed'] += 1
        elif getattr(lead, 'email_status', '') == 'invalid' and getattr(settings, 'EMAIL_VERIFIER_BLOCK_INVALID', True):
            out['skipped_invalid'] += 1
        elif Enrollment.objects.filter(sequence=sequence, lead=lead).exists():
            out['skipped_existing'] += 1
        else:
            Enrollment.objects.create(
                sequence=sequence, lead=lead, current_step=first.order,
                next_send_at=now + timedelta(days=first.delay_days),
            )
            out['enrolled'] += 1
    return out


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------
def send_raw_email(user, to_email, subject, body, headers=None, in_reply_to='', references=''):
    """Send from the user's own SMTP mailbox. Returns the Message-ID. Raises MailerError."""
    from apps.accounts.services import suppression_reason
    from apps.leads.email_verification import blocked_reason
    blocked = suppression_reason(user, to_email) or blocked_reason(user, to_email)
    if blocked:
        raise MailerError(blocked)
    s = get_user_settings(user)
    if not s.smtp_ready:
        raise MailerError("Email is not set up yet. Open Settings > Email and add your SMTP details first.")
    from_header = _from_header(user, s)
    domain = from_header.rsplit('@', 1)[-1].strip('<> ') or 'localhost'
    message_id = make_msgid(domain=domain)
    extra = dict(headers or {})
    extra['Message-ID'] = message_id
    if in_reply_to:
        extra['In-Reply-To'] = in_reply_to
        extra['References'] = references or in_reply_to
    message = EmailMultiAlternatives(
        subject=subject, body=body, from_email=from_header, to=[to_email],
        reply_to=[s.reply_to or user.email], headers=extra, connection=_connection(s),
    )
    attach_html(message, user, subject, body)
    try:
        message.send(fail_silently=False)
    except Exception as exc:
        raise MailerError(_explain(exc)) from exc
    return message_id


def in_send_window(now=None):
    local = timezone.localtime(now or timezone.now())
    start = getattr(settings, 'AUTOMATION_SEND_START_HOUR', 8)
    end = getattr(settings, 'AUTOMATION_SEND_END_HOUR', 18)
    return start <= local.hour < end


def _start_of_today(now):
    return timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)


def sent_today(now, workspace=None, sequence=None):
    qs = SentEmail.objects.filter(status='SENT', sent_at__gte=_start_of_today(now))
    if workspace is not None:
        qs = qs.filter(enrollment__sequence__workspace=workspace)
    if sequence is not None:
        qs = qs.filter(enrollment__sequence=sequence)
    return qs.count()


def unsubscribe_url(user, enrollment):
    base = base_public_url(user)
    return f"{base}/u/{enrollment.unsubscribe_token}/" if base else ''


def _compose(user, body, unsub_url):
    s = get_user_settings(user)
    full = compose_message(user, body, '')
    if unsub_url:
        full += f"\n\nTo stop receiving these emails: {unsub_url}"
    elif not s.email_footer.strip():
        full += '\n\n--\nIf you would rather not hear from me, just reply "stop" and I will not contact you again.'
    return full


def _first_subject(enrollment):
    first = enrollment.sent_emails.filter(status='SENT', step_order=1).first()
    return first.subject if first else ''


def _stop(enrollment, status, error=''):
    enrollment.status = status
    enrollment.next_send_at = None
    if error:
        enrollment.last_error = error[:300]
    enrollment.save(update_fields=['status', 'next_send_at', 'last_error'])


def render_step(enrollment, step):
    """The subject and message text a step would send to this lead right now. Returns (subject, text, unsubscribe_url)."""
    lead = enrollment.lead
    user = enrollment.sequence.workspace.owner
    unsub = unsubscribe_url(user, enrollment)
    ctx = build_context(lead, enrollment.sequence, user, unsubscribe_url=unsub)
    subject = render_text(step.subject, ctx)
    if not subject:
        first = _first_subject(enrollment)
        subject = f"Re: {first}" if first and not first.lower().startswith('re:') else (first or f"Following up: {lead.business_name}")
    return subject, render_text(step.body, ctx), unsub


def approved_draft(enrollment, step):
    return PendingEmail.objects.filter(enrollment=enrollment, step_order=step.order, status='APPROVED').first()


def create_draft(enrollment, step):
    """Write the email for approval and park the enrolment until the owner decides."""
    draft = PendingEmail.objects.filter(enrollment=enrollment, step_order=step.order, status='PENDING').first()
    if draft is None:
        subject, text, _ = render_step(enrollment, step)
        draft = PendingEmail.objects.create(enrollment=enrollment, step_order=step.order, subject=subject, body=text)
    enrollment.next_send_at = None
    enrollment.save(update_fields=['next_send_at'])
    return draft


def send_step(enrollment, step, now, sender=send_raw_email, draft=None):
    """Send one step. Returns 'sent' | 'failed' | 'bounced' | 'auth'. Updates all related records.
    `draft` is an approved PendingEmail whose (possibly edited) text is sent instead of the template."""
    lead = enrollment.lead
    workspace = enrollment.sequence.workspace
    user = workspace.owner
    to_email = lead.email.strip()

    subject, message_text, unsub = render_step(enrollment, step)
    if draft is not None:
        subject, message_text = draft.subject, draft.body
    body = _compose(user, message_text, unsub)

    headers = {}
    if unsub:
        s = get_user_settings(user)
        mailto = f"<mailto:{s.reply_to or user.email}?subject=unsubscribe>, " if (s.reply_to or user.email) else ''
        headers['List-Unsubscribe'] = f"{mailto}<{unsub}>"
        headers['List-Unsubscribe-Post'] = 'List-Unsubscribe=One-Click'

    try:
        message_id = sender(
            user, to_email, subject, body, headers=headers,
            in_reply_to=enrollment.thread_message_id if step.order > 1 else '',
        )
    except MailerError as exc:
        text = str(exc)
        SentEmail.objects.create(enrollment=enrollment, step_order=step.order, subject=subject, status='FAILED', error=text[:300])
        if 'recipient address was refused' in text:
            suppress(workspace, to_email, 'BOUNCED')
            _stop(enrollment, 'BOUNCED', text)
            return 'bounced'
        if 'verified as invalid' in text:          # blocked by the email verifier: do not retry, do not suppress
            _stop(enrollment, 'BOUNCED', text)
            return 'bounced'
        enrollment.failures += 1
        enrollment.last_error = text[:300]
        if enrollment.failures >= getattr(settings, 'AUTOMATION_MAX_FAILURES', 3):
            enrollment.status = 'PAUSED'
            enrollment.next_send_at = None
        else:
            enrollment.next_send_at = now + timedelta(hours=1)
        enrollment.save(update_fields=['failures', 'last_error', 'status', 'next_send_at'])
        return 'auth' if 'username/password' in text or 'not set up yet' in text else 'failed'

    SentEmail.objects.create(enrollment=enrollment, step_order=step.order, subject=subject, message_id=message_id or '')
    if draft is not None:
        draft.status = 'SENT'
        draft.save(update_fields=['status'])
    LeadMessage.objects.create(
        lead=lead, channel='EMAIL', direction='OUTBOUND', sender=user.email, recipient=to_email,
        subject=subject, body=body,
    )
    CRMActivity.objects.create(
        lead=lead, user=user, activity_type='EMAIL_SENT',
        description=f"Sequence '{enrollment.sequence.name}' step {step.order} sent to {to_email}",
    )
    if lead.status == 'NEW':
        lead.status = 'CONTACTED'
        lead.save(update_fields=['status'])

    enrollment.failures = 0
    enrollment.last_error = ''
    enrollment.last_sent_at = now
    if step.order == 1 or not enrollment.thread_message_id:
        enrollment.thread_message_id = message_id or ''
    following = enrollment.sequence.steps.filter(order__gt=step.order).order_by('order').first()
    if following:
        enrollment.current_step = following.order
        enrollment.next_send_at = now + timedelta(days=following.delay_days)
    else:
        enrollment.status = 'COMPLETED'
        enrollment.next_send_at = None
    enrollment.save()
    return 'sent'


def process_due(workspace=None, now=None, max_emails=None, sender=send_raw_email, ignore_window=False, pause=0):
    """Draft / send every step that is due. Safe to run as often as you like (cron every 15 minutes is fine).

    Steps that need approval are only drafted here (even outside the send window); they are sent on a later run
    after the owner approves them. Everything else is sent inside the send window, within the daily limits."""
    now = now or timezone.now()
    window_open = ignore_window or in_send_window(now)
    stats = {'sent': 0, 'failed': 0, 'stopped': 0, 'skipped_limit': 0, 'drafted': 0,
             'outside_window': not window_open, 'blocked_users': []}

    due = (Enrollment.objects
           .filter(status='ACTIVE', next_send_at__lte=now, sequence__is_active=True)
           .select_related('sequence__workspace__owner', 'lead')
           .order_by('next_send_at'))
    if workspace is not None:
        due = due.filter(sequence__workspace=workspace)

    blocked = set()
    workspace_cap = getattr(settings, 'AUTOMATION_DAILY_SEND_LIMIT', 30)
    for enrollment in due:
        if max_emails is not None and stats['sent'] >= max_emails:
            break
        seq = enrollment.sequence
        ws = seq.workspace
        user = ws.owner
        lead = enrollment.lead
        email = (lead.email or '').strip()

        if lead.status in STOP_LEAD_STATUSES:
            _stop(enrollment, 'REPLIED' if lead.status in ('REPLIED', 'INTERESTED') else 'STOPPED')
            stats['stopped'] += 1
            continue
        if not email:
            _stop(enrollment, 'STOPPED', 'Lead has no email address')
            stats['stopped'] += 1
            continue
        if is_suppressed(ws, email):
            _stop(enrollment, 'UNSUBSCRIBED')
            stats['stopped'] += 1
            continue
        step = seq.steps.filter(order=enrollment.current_step).first()
        if step is None:
            _stop(enrollment, 'COMPLETED')
            continue

        draft = None
        if seq.needs_approval(step.order):
            draft = approved_draft(enrollment, step)
            if draft is None:
                create_draft(enrollment, step)
                stats['drafted'] += 1
                continue

        if not window_open:
            continue
        if user.id in blocked:
            continue
        if not get_user_settings(user).smtp_ready:
            blocked.add(user.id)
            stats['blocked_users'].append(user.email)
            continue
        if sent_today(now, workspace=ws) >= workspace_cap or sent_today(now, sequence=seq) >= seq.daily_limit:
            stats['skipped_limit'] += 1
            continue

        result = send_step(enrollment, step, now, sender=sender, draft=draft)
        if result == 'sent':
            stats['sent'] += 1
            if pause:
                time.sleep(pause)
        else:
            stats['failed'] += 1
            if result == 'auth':
                blocked.add(user.id)
                stats['blocked_users'].append(user.email)
    return stats


# ---------------------------------------------------------------------------
# Approval queue
# ---------------------------------------------------------------------------
def pending_drafts(workspace):
    return (PendingEmail.objects.filter(enrollment__sequence__workspace=workspace, status='PENDING')
            .select_related('enrollment__lead', 'enrollment__sequence'))


def approve_draft(draft, subject=None, body=None, now=None):
    """Mark approved (optionally with the owner's edits). The next run sends it."""
    now = now or timezone.now()
    if draft.status != 'PENDING':
        return False
    if subject is not None and subject.strip():
        draft.subject = subject.strip()[:255]
    if body is not None and body.strip():
        draft.body = body.strip()
    draft.status = 'APPROVED'
    draft.decided_at = now
    draft.save()
    enrollment = draft.enrollment
    if enrollment.status in ('ACTIVE', 'PAUSED'):
        enrollment.status = 'ACTIVE'
        enrollment.next_send_at = now
        enrollment.save(update_fields=['status', 'next_send_at'])
    return True


def reject_draft(draft, now=None):
    if draft.status != 'PENDING':
        return False
    draft.status = 'REJECTED'
    draft.decided_at = now or timezone.now()
    draft.save(update_fields=['status', 'decided_at'])
    _stop(draft.enrollment, 'STOPPED', 'Email rejected by you')
    return True
