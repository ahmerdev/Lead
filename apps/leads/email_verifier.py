"""Email verification engine (no Django imports, so it can be tested and run on its own).

Layers, cheapest first:
  1. syntax            malformed address -> invalid
  2. typo              gmial.com / .con ... -> invalid + a suggested fix
  3. disposable        throw-away domains -> risky
  4. DNS / MX          domain does not exist or accepts no mail -> invalid (DNS *failure* -> unknown, never invalid)
  5. role account      info@ sales@ ... -> flagged (risky only if role_is_risky=True)
  6. mailbox check     optional: paid API (ZeroBounce / MillionVerifier / Reoon) or a direct SMTP probe
                       (the SMTP probe also detects catch-all domains). Port 25 is blocked on most home / ISP
                       connections, so a blocked probe gives "unknown", not "invalid".

Result of verify_email():  dict(email, status, score, reason, is_role, is_catchall, is_disposable, suggestion, checked_by)
  status is one of: valid | risky | invalid | unknown

Quick try:   python email_verifier.py info@example.com
"""
import random
import re
import smtplib
import socket
import string
import sys

try:                                    # optional but strongly recommended: pip install dnspython
    import dns.exception
    import dns.resolver
    HAVE_DNSPYTHON = True
except Exception:                       # pragma: no cover
    HAVE_DNSPYTHON = False

VALID, RISKY, INVALID, UNKNOWN = 'valid', 'risky', 'invalid', 'unknown'

_EMAIL_RE = re.compile(
    r"^[a-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*"
    r"@(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"
)

ROLE_LOCALPARTS = {
    'info', 'sales', 'support', 'admin', 'contact', 'hello', 'office', 'enquiry', 'enquiries', 'inquiry', 'inquiries',
    'help', 'service', 'services', 'team', 'mail', 'marketing', 'billing', 'accounts', 'hr', 'jobs', 'careers',
    'webmaster', 'postmaster', 'hostmaster', 'abuse', 'noreply', 'no-reply', 'donotreply', 'do-not-reply',
    'reception', 'booking', 'bookings', 'reservations', 'orders', 'press', 'media', 'feedback',
}

DOMAIN_TYPOS = {
    'gmial.com': 'gmail.com', 'gmai.com': 'gmail.com', 'gamil.com': 'gmail.com', 'gmail.con': 'gmail.com',
    'gmail.co': 'gmail.com', 'gmaill.com': 'gmail.com', 'gnail.com': 'gmail.com', 'gmali.com': 'gmail.com',
    'gmil.com': 'gmail.com', 'gmail.cm': 'gmail.com', 'gmail.om': 'gmail.com', 'gmeil.com': 'gmail.com',
    'hotmial.com': 'hotmail.com', 'hotmal.com': 'hotmail.com', 'hotmail.con': 'hotmail.com', 'hotmai.com': 'hotmail.com',
    'hotmil.com': 'hotmail.com', 'homtail.com': 'hotmail.com',
    'yahooo.com': 'yahoo.com', 'yaho.com': 'yahoo.com', 'yahoo.con': 'yahoo.com', 'yahou.com': 'yahoo.com',
    'yhoo.com': 'yahoo.com', 'yahoo.co': 'yahoo.com',
    'outlok.com': 'outlook.com', 'outloook.com': 'outlook.com', 'outlook.con': 'outlook.com', 'outllok.com': 'outlook.com',
    'iclod.com': 'icloud.com', 'icloud.con': 'icloud.com', 'icoud.com': 'icloud.com',
}
TLD_TYPOS = {'con': 'com', 'cmo': 'com', 'vom': 'com', 'ocm': 'com', 'comm': 'com', 'coom': 'com', 'cim': 'com'}

DISPOSABLE_DOMAINS = {
    'mailinator.com', 'guerrillamail.com', 'guerrillamail.net', 'guerrillamail.org', 'sharklasers.com', 'grr.la',
    '10minutemail.com', '10minutemail.net', 'temp-mail.org', 'tempmail.com', 'tempmail.net', 'temp-mail.io',
    'throwawaymail.com', 'yopmail.com', 'yopmail.net', 'yopmail.fr', 'trashmail.com', 'trashmail.net', 'getnada.com',
    'nada.email', 'maildrop.cc', 'dispostable.com', 'fakeinbox.com', 'mailnesia.com', 'mintemail.com', 'mytemp.email',
    'spamgourmet.com', 'tempinbox.com', 'emailondeck.com', 'mohmal.com', 'burnermail.io', 'moakt.com', 'tmail.ws',
    'discard.email', 'mailcatch.com', 'spambox.us', 'tempr.email', 'inboxkitten.com', 'mailtemp.net', 'email-fake.com',
    'fakemail.net', 'tmpmail.org', 'tmpmail.net', 'harakirimail.com', 'mail.tm', 'emailfake.com', 'luxusmail.org',
}

DEFAULT_TIMEOUT = 8


# ---------------------------------------------------------------------------
# result helper
# ---------------------------------------------------------------------------
def _result(email, status, score, reason, **extra):
    out = {
        'email': email, 'status': status, 'score': score, 'reason': reason,
        'is_role': False, 'is_catchall': False, 'is_disposable': False, 'suggestion': '', 'checked_by': 'local',
    }
    out.update(extra)
    return out


# ---------------------------------------------------------------------------
# layer helpers
# ---------------------------------------------------------------------------
def normalize(email):
    return (email or '').strip().strip('<>').strip().lower()


def check_syntax(email):
    if not email:
        return False, 'No email address'
    if len(email) > 254:
        return False, 'Address is too long'
    if email.count('@') != 1:
        return False, 'Address must contain exactly one @'
    local, domain = email.split('@')
    if not local or len(local) > 64:
        return False, 'Part before the @ is empty or too long'
    if not _EMAIL_RE.match(email):
        return False, 'Not a valid email format'
    return True, ''


def suggest_typo_fix(email):
    """Return a corrected address when the domain looks like a typo, else ''."""
    local, _, domain = email.partition('@')
    if domain in DOMAIN_TYPOS:
        return f'{local}@{DOMAIN_TYPOS[domain]}'
    head, _, tld = domain.rpartition('.')
    if head and tld in TLD_TYPOS:
        return f'{local}@{head}.{TLD_TYPOS[tld]}'
    return ''


def is_disposable(domain):
    return domain in DISPOSABLE_DOMAINS or any(domain.endswith('.' + d) for d in DISPOSABLE_DOMAINS)


def is_role_account(local):
    base = re.split(r'[+]', local)[0]
    return base in ROLE_LOCALPARTS


class DNSLookupError(Exception):
    """DNS could not be answered (network down / timeout). Never treated as 'invalid'."""


def lookup_mx(domain, timeout=DEFAULT_TIMEOUT, cache=None):
    """Return (state, hosts). state: 'ok' | 'none' (domain gone / no mail server). Raises DNSLookupError when unsure."""
    if cache is not None and domain in cache:
        value = cache[domain]
        if isinstance(value, Exception):
            raise value
        return value
    try:
        value = _lookup_mx_uncached(domain, timeout)
    except DNSLookupError as exc:
        if cache is not None:
            cache[domain] = exc
        raise
    if cache is not None:
        cache[domain] = value
    return value


def _lookup_mx_uncached(domain, timeout):
    if HAVE_DNSPYTHON:
        resolver = dns.resolver.Resolver()
        resolver.lifetime = timeout
        resolver.timeout = timeout
        try:
            answers = resolver.resolve(domain, 'MX')
            hosts = sorted(((r.preference, str(r.exchange).rstrip('.').lower()) for r in answers))
            if len(hosts) == 1 and hosts[0][1] == '':          # "null MX": the domain says it accepts no mail
                return 'none', []
            return 'ok', [h for _, h in hosts if h]
        except dns.resolver.NXDOMAIN:
            return 'none', []
        except dns.resolver.NoAnswer:
            pass                                                # no MX record: mail goes to the A record (RFC 5321)
        except (dns.resolver.NoNameservers, dns.exception.Timeout, dns.exception.DNSException) as exc:
            raise DNSLookupError(str(exc) or exc.__class__.__name__)
        for rtype in ('A', 'AAAA'):
            try:
                resolver.resolve(domain, rtype)
                return 'ok', [domain]
            except dns.resolver.NXDOMAIN:
                return 'none', []
            except dns.resolver.NoAnswer:
                continue
            except dns.exception.DNSException as exc:
                raise DNSLookupError(str(exc) or exc.__class__.__name__)
        return 'none', []
    # no dnspython: we can only see whether the name resolves at all, so a failure is "unsure", not "invalid"
    try:
        socket.getaddrinfo(domain, 25)
        return 'ok', [domain]
    except socket.gaierror:
        raise DNSLookupError('dnspython is not installed (pip install dnspython), so MX records could not be checked')


def smtp_probe(email, mx_hosts, helo='verifier.local', mail_from='verify@verifier.local', timeout=DEFAULT_TIMEOUT):
    """Ask the recipient's mail server whether the mailbox exists (RCPT TO) without sending anything.
    Returns (state, catch_all, note): state in 'accept' | 'reject' | 'unknown'."""
    domain = email.split('@')[1]
    random_local = ''.join(random.choice(string.ascii_lowercase + string.digits) for _ in range(18))
    last_note = 'No mail server answered'
    for host in mx_hosts[:2]:
        try:
            server = smtplib.SMTP(local_hostname=helo, timeout=timeout)
            server.connect(host, 25)
            server.ehlo_or_helo_if_needed()
            code, msg = server.mail(mail_from)
            if code >= 400:
                server.quit()
                return 'unknown', False, f'{host} refused the probe sender ({code})'
            code, msg = server.rcpt(email)
            text = msg.decode('utf-8', 'ignore') if isinstance(msg, bytes) else str(msg)
            catch_all = False
            if code in (250, 251):
                code2, _ = server.rcpt(f'{random_local}@{domain}')
                catch_all = code2 in (250, 251)
            try:
                server.quit()
            except Exception:
                pass
            if code in (250, 251):
                return 'accept', catch_all, ''
            if code in (550, 551, 552, 553, 554) and not _looks_like_block(text):
                return 'reject', False, text[:120]
            return 'unknown', False, f'{host} answered {code} (could be greylisting or a block)'
        except (OSError, smtplib.SMTPException, socket.timeout) as exc:
            last_note = f'Could not talk to {host}: {exc.__class__.__name__}'
            continue
    return 'unknown', False, last_note


def _looks_like_block(text):
    """Some servers answer 5xx to *us* (blocked IP / no reverse DNS) rather than to the mailbox."""
    t = text.lower()
    return any(w in t for w in ('spamhaus', 'blocked', 'blacklist', 'blocklist', 'reputation', 'policy', 'ptr', 'reverse dns',
                                 'denied', 'not allowed', 'rejected for policy'))


# ---------------------------------------------------------------------------
# paid API providers (optional)
# ---------------------------------------------------------------------------
API_PROVIDERS = ('zerobounce', 'millionverifier', 'reoon')


def api_check(email, provider, api_key, timeout=20):
    """Return (status, reason, is_catchall, is_role, is_disposable) or raise RuntimeError with a readable message.
    NOTE: MillionVerifier and Reoon field names were checked against their public docs; ZeroBounce's from its v2 API
    ('status' = valid / invalid / catch-all / unknown / spamtrap / abuse / do_not_mail) - confirm in your dashboard."""
    import requests
    provider = (provider or '').lower()
    if provider not in API_PROVIDERS:
        raise RuntimeError(f'Unknown email verifier provider "{provider}"')
    if not api_key:
        raise RuntimeError('Email verifier API key is empty')
    try:
        if provider == 'zerobounce':
            r = requests.get('https://api.zerobounce.net/v2/validate', params={'api_key': api_key, 'email': email, 'ip_address': ''}, timeout=timeout)
        elif provider == 'millionverifier':
            r = requests.get('https://api.millionverifier.com/api/v3/', params={'api': api_key, 'email': email, 'timeout': 15}, timeout=timeout)
        else:
            r = requests.get('https://emailverifier.reoon.com/api/v1/verify', params={'email': email, 'key': api_key, 'mode': 'power'}, timeout=timeout)
        data = r.json()
    except Exception as exc:
        raise RuntimeError(f'{provider} request failed: {exc.__class__.__name__}')
    if not isinstance(data, dict):
        raise RuntimeError(f'{provider} returned an unexpected answer')
    if data.get('error') and not data.get('status') and not data.get('result'):
        raise RuntimeError(f'{provider}: {data.get("error")}')

    if provider == 'zerobounce':
        s = str(data.get('status', '')).lower()
        sub = str(data.get('sub_status', '')).replace('_', ' ')
        table = {'valid': VALID, 'invalid': INVALID, 'catch-all': RISKY, 'unknown': UNKNOWN,
                 'spamtrap': INVALID, 'abuse': INVALID, 'do_not_mail': INVALID}
        status = table.get(s)
        if status is None:
            raise RuntimeError(f'zerobounce: {data.get("error") or "unrecognised status " + s}')
        role = sub == 'role based' or bool(data.get('role'))
        return status, f'ZeroBounce: {s}' + (f' ({sub})' if sub else ''), s == 'catch-all', role, sub == 'disposable'
    if provider == 'millionverifier':
        s = str(data.get('result', '')).lower()
        table = {'ok': VALID, 'invalid': INVALID, 'catch_all': RISKY, 'disposable': RISKY, 'unknown': UNKNOWN}
        status = table.get(s)
        if status is None:
            raise RuntimeError(f'millionverifier: {data.get("error") or "unrecognised result " + s}')
        return status, f'MillionVerifier: {s}', s == 'catch_all', bool(data.get('role')), s == 'disposable'
    s = str(data.get('status', '')).lower()
    table = {'safe': VALID, 'valid': VALID, 'invalid': INVALID, 'disabled': INVALID, 'spamtrap': INVALID,
             'disposable': RISKY, 'inbox_full': RISKY, 'catch_all': RISKY, 'role_account': RISKY, 'unknown': UNKNOWN}
    status = table.get(s)
    if status is None:
        raise RuntimeError(f'reoon: {data.get("reason") or "unrecognised status " + s}')
    return (status, f'Reoon: {s}', s == 'catch_all' or bool(data.get('is_catch_all')),
            s == 'role_account' or bool(data.get('is_role_account')), s == 'disposable' or bool(data.get('is_disposable')))


# ---------------------------------------------------------------------------
# main entry point
# ---------------------------------------------------------------------------
def verify_email(email, *, dns_check=True, smtp_check=False, api_provider='', api_key='', role_is_risky=False,
                 helo='verifier.local', mail_from='verify@verifier.local', timeout=DEFAULT_TIMEOUT, mx_cache=None):
    """Verify one address. Never raises: any unexpected problem becomes status 'unknown'."""
    raw = email
    email = normalize(email)
    try:
        return _verify(email, dns_check, smtp_check, api_provider, api_key, role_is_risky, helo, mail_from, timeout, mx_cache)
    except Exception as exc:        # a verifier must never crash the page / run that called it
        return _result(email or (raw or ''), UNKNOWN, 50, f'Could not finish checking ({exc.__class__.__name__})')


def _verify(email, dns_check, smtp_check, api_provider, api_key, role_is_risky, helo, mail_from, timeout, mx_cache):
    ok, why = check_syntax(email)
    if not ok:
        return _result(email, INVALID, 0, why)

    local, domain = email.split('@')
    role = is_role_account(local)
    disposable = is_disposable(domain)

    fix = suggest_typo_fix(email)
    if fix:
        return _result(email, INVALID, 5, f'Looks like a typo - did you mean {fix}?', is_role=role, suggestion=fix)

    if disposable:
        return _result(email, RISKY, 20, 'Disposable / throw-away email domain', is_role=role, is_disposable=True)

    mx_hosts = []
    dns_note = ''
    if dns_check:
        try:
            state, mx_hosts = lookup_mx(domain, timeout=timeout, cache=mx_cache)
        except DNSLookupError as exc:
            state, dns_note = 'unsure', str(exc)
        if state == 'none':
            return _result(email, INVALID, 0, 'Domain does not exist or does not accept email', is_role=role)

    # --- mailbox-level check: paid API first, then direct SMTP ---------------------------------
    api_error = ''
    if api_provider and api_key:
        try:
            status, reason, catchall, api_role, api_disp = api_check(email, api_provider, api_key)
            score = {VALID: 95, RISKY: 50, UNKNOWN: 50, INVALID: 0}[status]
            if catchall:
                score = 55
            if (role or api_role) and status == VALID and role_is_risky:
                status, score, reason = RISKY, 60, reason + ' - role account (info@, sales@ ...)'
            return _result(email, status, score, reason, is_role=role or api_role, is_catchall=catchall,
                           is_disposable=api_disp, checked_by=api_provider.lower())
        except RuntimeError as exc:
            api_error = str(exc)       # fall through to the local result, but say why the API was not used

    if smtp_check and mx_hosts:
        state, catchall, note = smtp_probe(email, mx_hosts, helo=helo, mail_from=mail_from, timeout=timeout)
        if state == 'reject':
            return _result(email, INVALID, 0, f'Mailbox does not exist ({note})' if note else 'Mailbox does not exist',
                           is_role=role, checked_by='smtp')
        if state == 'accept':
            if catchall:
                return _result(email, RISKY, 55, 'Domain accepts every address (catch-all), so the mailbox cannot be confirmed',
                               is_role=role, is_catchall=True, checked_by='smtp')
            if role and role_is_risky:
                return _result(email, RISKY, 60, 'Mailbox exists but is a role account (info@, sales@ ...)', is_role=True, checked_by='smtp')
            return _result(email, VALID, 92, 'Mailbox confirmed by the mail server', is_role=role, checked_by='smtp')
        dns_note = (dns_note + '; ' if dns_note else '') + f'SMTP check inconclusive: {note}'

    # --- local-only result ----------------------------------------------------------------------
    extra = ' ' + ' '.join(x for x in (f'({api_error})' if api_error else '', f'[{dns_note}]' if dns_note else '') if x)
    if role and role_is_risky:
        return _result(email, RISKY, 55, 'Role account (info@, sales@ ...) - replies are less likely' + extra, is_role=True)
    if dns_check and not dns_note:
        base = 'Domain accepts email; mailbox not confirmed (add an API key or enable the SMTP check to confirm it)'
        return _result(email, UNKNOWN, 70 if not role else 60, base + (extra if api_error else ''), is_role=role)
    return _result(email, UNKNOWN, 50, ('Syntax OK; domain not checked' if not dns_check else 'Syntax OK; DNS could not be checked') + extra, is_role=role)


def should_send(result):
    """True unless the address is known to be bad."""
    return (result or {}).get('status') != INVALID


if __name__ == '__main__':   # pragma: no cover
    import json
    if len(sys.argv) < 2:
        print('usage: python email_verifier.py someone@example.com [--smtp]')
        sys.exit(1)
    print(json.dumps(verify_email(sys.argv[1], smtp_check='--smtp' in sys.argv), indent=2))
