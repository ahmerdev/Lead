"""Spam protection and safety helpers for the public (no-login) forms."""
import hashlib
import ipaddress
import os
import socket
import time
from urllib.parse import urlparse

from django.conf import settings
from django.core import signing
from django.core.cache import cache

FORM_SALT = 'website.inquiry.form'
MIN_FILL_SECONDS = 3          # a human cannot fill the form faster
MAX_FORM_AGE_SECONDS = 6 * 3600


def client_ip(request):
    """Real client address. X-Forwarded-For is trusted only when the app runs behind a proxy (BEHIND_PROXY=True)."""
    if os.getenv('BEHIND_PROXY', 'False') == 'True':
        forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
        if forwarded:
            return forwarded.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR', '') or '0.0.0.0'


def ip_hash(ip):
    return hashlib.sha256(f'{settings.SECRET_KEY}:{ip}'.encode()).hexdigest()


def hit(key, limit, window_seconds):
    """Count one event for `key`; True while still within `limit` per window, False when exceeded."""
    cache_key = f'site-rl:{key}'
    if cache.add(cache_key, 1, window_seconds):
        return True
    try:
        count = cache.incr(cache_key)
    except ValueError:  # expired between add() and incr()
        cache.set(cache_key, 1, window_seconds)
        return True
    return count <= limit


def make_form_token():
    return signing.dumps({'t': int(time.time())}, salt=FORM_SALT)


def form_token_ok(token, now=None):
    """Token must be genuine, at least MIN_FILL_SECONDS old and not stale."""
    try:
        data = signing.loads(token or '', salt=FORM_SALT, max_age=MAX_FORM_AGE_SECONDS)
    except signing.BadSignature:
        return False
    age = (now or time.time()) - data.get('t', 0)
    return age >= MIN_FILL_SECONDS


def is_public_url(url):
    """False for anything that points at a private / loopback / link-local / reserved address (SSRF guard).

    Used before the server fetches a website a visitor typed into a public form.
    """
    try:
        parsed = urlparse(url if '://' in (url or '') else f'https://{url}')
    except ValueError:
        return False
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        return False
    host = parsed.hostname
    if host.lower() in ('localhost',) or host.lower().endswith(('.local', '.internal', '.localhost')):
        return False
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == 'https' else 80), proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        return False
    if not infos:
        return False
    for info in infos:
        addr = ipaddress.ip_address(info[4][0])
        if (addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved
                or addr.is_multicast or addr.is_unspecified):
            return False
    return True
