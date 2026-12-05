"""Glue between the pure verifier (email_verifier.py) and the Lead model / Django settings."""
import time

from django.conf import settings
from django.utils import timezone

from . import email_verifier as ev
from .models import Lead


def verifier_options():
    """Everything the verifier reads from settings (.env)."""
    return dict(
        dns_check=getattr(settings, 'EMAIL_VERIFIER_DNS', True),
        smtp_check=getattr(settings, 'EMAIL_VERIFIER_SMTP', False),
        api_provider=getattr(settings, 'EMAIL_VERIFIER_API_PROVIDER', ''),
        api_key=getattr(settings, 'EMAIL_VERIFIER_API_KEY', ''),
        role_is_risky=getattr(settings, 'EMAIL_VERIFIER_ROLE_IS_RISKY', False),
        helo=getattr(settings, 'EMAIL_VERIFIER_HELO', 'verifier.local'),
        mail_from=getattr(settings, 'EMAIL_VERIFIER_MAIL_FROM', 'verify@verifier.local'),
        timeout=getattr(settings, 'EMAIL_VERIFIER_TIMEOUT', 8),
    )


def verify_lead(lead, save=True, mx_cache=None, verify=ev.verify_email):
    """Verify lead.email and store the result on the lead. Returns the result dict (or None when there is no email)."""
    if not (lead.email or '').strip():
        _clear(lead)
        if save and lead.pk:
            lead.save(update_fields=_FIELDS)
        return None
    result = verify(lead.email, mx_cache=mx_cache, **verifier_options())
    lead.email_status = result['status']
    lead.email_score = result['score']
    lead.email_reason = (result['reason'] or '')[:250]
    lead.email_is_role = bool(result['is_role'])
    lead.email_is_catchall = bool(result['is_catchall'])
    lead.email_suggestion = (result.get('suggestion') or '')[:254]
    lead.email_checked_at = timezone.now()
    if save and lead.pk:
        lead.save(update_fields=_FIELDS)
    return result


_FIELDS = ['email_status', 'email_score', 'email_reason', 'email_is_role', 'email_is_catchall',
           'email_suggestion', 'email_checked_at', 'updated_at']


def _clear(lead):
    lead.email_status = ''
    lead.email_score = None
    lead.email_reason = ''
    lead.email_is_role = False
    lead.email_is_catchall = False
    lead.email_suggestion = ''
    lead.email_checked_at = None


def verify_leads(leads, max_seconds=None, only_unchecked=False, verify=ev.verify_email):
    """Verify many leads in one go (one DNS lookup per domain). Stops after max_seconds so a web request cannot hang.
    Returns {'checked': n, 'remaining': n, 'counts': {status: n}}."""
    started = time.time()
    cache = {}
    counts = {}
    checked = 0
    leads = list(leads)
    for index, lead in enumerate(leads):
        if max_seconds and time.time() - started > max_seconds:
            return {'checked': checked, 'remaining': len(leads) - index, 'counts': counts}
        if only_unchecked and lead.email_status:
            continue
        result = verify_lead(lead, mx_cache=cache, verify=verify)
        if result:
            counts[result['status']] = counts.get(result['status'], 0) + 1
            checked += 1
    return {'checked': checked, 'remaining': 0, 'counts': counts}


def auto_verify_enabled():
    return getattr(settings, 'EMAIL_VERIFIER_AUTO', True)


def default_verifier(leads):
    """Used by background runs (Auto Lead Agent) right after new leads are saved. Never raises."""
    if not auto_verify_enabled():
        return
    try:
        verify_leads(leads, max_seconds=120)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Sending guard
# ---------------------------------------------------------------------------
def blocked_reason(user, email):
    """Why we must NOT send to this address ('' = fine). Only addresses verified as invalid are blocked."""
    if not getattr(settings, 'EMAIL_VERIFIER_BLOCK_INVALID', True):
        return ''
    email = (email or '').strip()
    if not email:
        return ''
    qs = Lead.objects.filter(email__iexact=email)
    if user is not None:
        qs = qs.filter(workspace__owner=user)
    if qs.filter(email_status=ev.INVALID).exists() and not qs.exclude(email_status=ev.INVALID).exists():
        why = qs.filter(email_status=ev.INVALID).values_list('email_reason', flat=True).first() or 'verified as invalid'
        return f'{email} is verified as invalid ({why}). Fix the address on the lead, or run Verify again.'
    return ''
