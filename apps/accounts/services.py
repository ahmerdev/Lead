"""Helpers for per-user settings, sending e-mail from the user's own mailbox, WhatsApp links and public URLs."""
import re
import smtplib
import socket
import urllib.parse
from email.utils import formataddr

from django.core.mail import EmailMessage, EmailMultiAlternatives, get_connection
from django.urls import reverse

from .models import UserSettings


class MailerError(Exception):
    """Raised with a message that is safe to show to the user."""


def get_user_settings(user):
    obj, _ = UserSettings.objects.get_or_create(user=user)
    return obj


# --------------------------------------------------------------------------
# Public links (what the CLIENT opens)
# --------------------------------------------------------------------------
def base_public_url(user):
    """Configured public address: the user's Settings value first, then SITE_URL from .env ('' if none)."""
    from django.conf import settings
    configured = (get_user_settings(user).public_base_url or "").strip() or getattr(settings, "SITE_URL", "")
    return configured.rstrip("/")


def public_url(request, user, path):
    base = base_public_url(user)
    if request is None:
        return f"{base}{path}" if base else ""
    return f"{base}{path}" if base else request.build_absolute_uri(path)


def is_local_link(request, user):
    """True when links we generate would point at this computer (clients can't open those)."""
    if base_public_url(user):
        return False
    host = request.get_host().split(":")[0]
    return host in ("localhost", "127.0.0.1", "0.0.0.0", "[::1]") or host.startswith(("192.168.", "10."))


def public_url_info(request, user):
    """Where the address inside our public links comes from (so Settings can say so and let the user change it).

    source: 'settings' (typed in Settings), 'env' (SITE_URL in .env), 'local' (this computer) or 'request' (the address in the browser bar).
    default_base is what the links use when nothing is typed in Settings.
    """
    from django.conf import settings
    own = (get_user_settings(user).public_base_url or "").strip().rstrip("/")
    env = (getattr(settings, "SITE_URL", "") or "").strip().rstrip("/")
    here = request.build_absolute_uri("/").rstrip("/") if request is not None else ""
    if own:
        source, base = "settings", own
    elif env:
        source, base = "env", env
    else:
        source, base = ("local" if request is not None and is_local_link(request, user) else "request"), here
    return {"base": base, "source": source, "own": own, "env": env, "default_base": env or here}


def portfolio_link(request, user, workspace):
    """Public portfolio URL, or '' when disabled / nothing published yet."""
    s = get_user_settings(user)
    if not s.portfolio_enabled or not workspace:
        return ""
    if not workspace.portfolio_items.filter(is_published=True).exists():
        return ""
    return public_url(request, user, reverse("public_portfolio", args=[workspace.slug]))


# --------------------------------------------------------------------------
# WhatsApp (opens the user's own WhatsApp with the message pre-filled)
# --------------------------------------------------------------------------
def clean_whatsapp_number(phone, default_country_code=""):
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("00"):
        digits = digits[2:]
    elif digits.startswith("0") and default_country_code:
        digits = re.sub(r"\D", "", default_country_code) + digits[1:]
    return digits


def whatsapp_link(number, text=""):
    digits = re.sub(r"\D", "", number or "")
    if not digits:
        return ""
    url = f"https://wa.me/{digits}"
    return f"{url}?text={urllib.parse.quote(text)}" if text else url


# --------------------------------------------------------------------------
# E-mail from the user's own mailbox
# --------------------------------------------------------------------------
def _connection(s):
    return get_connection(
        backend="django.core.mail.backends.smtp.EmailBackend",
        host=s.smtp_host,
        port=s.smtp_port,
        username=s.smtp_username,
        password=s.smtp_password,
        use_tls=(s.smtp_security == "TLS"),
        use_ssl=(s.smtp_security == "SSL"),
        timeout=20,
        fail_silently=False,
    )


def _from_header(user, s):
    address = s.from_email or (s.smtp_username if "@" in s.smtp_username else user.email)
    name = s.from_name or user.full_name
    return formataddr((name, address)) if name else address


def _explain(exc):
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return ("Your mail provider rejected the username/password. For Gmail or Outlook with 2-step verification "
                "you must create an 'App Password' and use that instead of your normal password.")
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "The recipient address was refused by the mail server. Check the client's email address."
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return "Your mail provider refused the sender address. Set 'Sender email' to your own mailbox address in Settings."
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "Connecting to your mail server timed out. Check the SMTP host, port and security type."
    if isinstance(exc, (socket.gaierror, ConnectionRefusedError)):
        return "Could not reach your mail server. Check the SMTP host and port."
    return f"Sending failed: {exc}"


def attach_html(message, user, subject, body):
    """Add the professional HTML version of the email. The plain text stays as the fallback; a problem here never blocks sending."""
    try:
        from .email_html import build_html_email
        message.attach_alternative(build_html_email(user, subject, body), "text/html")
    except Exception:  # noqa: BLE001
        import logging
        logging.getLogger(__name__).exception("Could not build the HTML email; sending plain text only")


def suppression_reason(user, email):
    """'' when the address may be emailed, else a message saying why not (unsubscribed / bounced / on your do-not-email list)."""
    from apps.automation.models import Suppression
    email = (email or '').strip()
    if not email:
        return ''
    hit = Suppression.objects.filter(workspace__owner=user, email__iexact=email).first()
    if hit is None:
        return ''
    why = {'UNSUBSCRIBED': 'unsubscribed', 'BOUNCED': 'bounced earlier', 'MANUAL': 'is on your do-not-email list'}.get(hit.reason, 'is suppressed')
    return f'{email} {why}, so no email was sent. Manage the list under Email Marketing > Suppression & Compliance.'


def send_user_email(user, to_email, subject, body):
    """Send from the user's own SMTP mailbox. Raises MailerError (never pretends it worked)."""
    from apps.leads.email_verification import blocked_reason
    blocked = suppression_reason(user, to_email) or blocked_reason(user, to_email)
    if blocked:
        raise MailerError(blocked)
    s = get_user_settings(user)
    if not s.smtp_ready:
        raise MailerError("Email is not set up yet. Open Settings > Email and add your SMTP details first.")
    message = EmailMultiAlternatives(
        subject=subject,
        body=body,
        from_email=_from_header(user, s),
        to=[to_email],
        reply_to=[s.reply_to or user.email],
        connection=_connection(s),
    )
    attach_html(message, user, subject, body)
    try:
        message.send(fail_silently=False)
    except Exception as exc:  # smtplib / socket / ssl errors
        raise MailerError(_explain(exc)) from exc


def compose_message(user, body, portfolio_url=""):
    """Add portfolio link, signature and opt-out line to an outgoing email body."""
    s = get_user_settings(user)
    parts = [body.rstrip()]
    if portfolio_url:
        parts.append(f"You can see some of my recent live projects here:\n{portfolio_url}")
    if s.email_signature.strip():
        parts.append(s.email_signature.strip())
    if s.email_footer.strip():
        parts.append(f"--\n{s.email_footer.strip()}")
    return "\n\n".join(parts)


def platform_mail_config():
    """Return (connection, sender_header) from PlatformSettings, or (None, fallback_sender) for .env SMTP."""
    from django.conf import settings
    from .models import PlatformSettings, User

    ps = PlatformSettings.load()
    if ps.smtp_ready:
        address = ps.from_email or (ps.smtp_username if "@" in ps.smtp_username else "")
        sender = formataddr((ps.from_name or "LeadRadar AI", address)) if ps.from_name and address else (address or settings.DEFAULT_FROM_EMAIL)
        return _connection(ps), sender

    if getattr(settings, "EMAIL_BACKEND", "").endswith("smtp.EmailBackend") and getattr(settings, "EMAIL_HOST_USER", ""):
        return None, settings.DEFAULT_FROM_EMAIL

    admin_user = User.objects.filter(is_superuser=True).order_by("id").first()
    if admin_user:
        admin_s = get_user_settings(admin_user)
        if admin_s.smtp_ready:
            return _connection(admin_s), _from_header(admin_user, admin_s)
    return None, None


def send_system_email(to_email, subject, body, raise_on_error=False):
    """Send a platform notification (password reset, approval alert, test email) via admin system SMTP."""
    import logging
    from django.conf import settings

    conn, sender = platform_mail_config()
    if conn is None and sender is None:
        msg = "System email is not set up yet. Configure SMTP in Super Admin HQ > Admin Settings."
        if raise_on_error:
            raise MailerError(msg)
        logging.getLogger(__name__).info("Skipped system email to %s: %s", to_email, msg)
        return False

    try:
        EmailMultiAlternatives(
            subject=subject,
            body=body,
            from_email=sender or settings.DEFAULT_FROM_EMAIL,
            to=[to_email],
            connection=conn,
        ).send(fail_silently=False)
        return True
    except Exception as exc:
        if raise_on_error:
            raise MailerError(_explain(exc)) from exc
        logging.getLogger(__name__).exception("System email to %s failed", to_email)
        return False

