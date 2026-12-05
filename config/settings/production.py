"""
Production settings.  Used by wsgi.py / asgi.py by default
(override with DJANGO_SETTINGS_MODULE=config.settings.development for a local run).

Required in .env on the server:
    SECRET_KEY=<long random value>      (never the built-in default)
    SITE_URL=https://your-domain.com    (its host is allowed automatically)
    ALLOWED_HOSTS=your-domain.com,www.your-domain.com   (optional extra hosts)

Optional switches:
    BEHIND_PROXY=True      app sits behind nginx / cPanel Passenger that sets X-Forwarded-Proto
    FORCE_HTTPS=True       redirect all http:// requests to https://
    SECURE_HSTS_SECONDS=31536000   turn on HSTS once HTTPS works everywhere
"""
import os
import warnings
from urllib.parse import urlparse

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F401,F403
from .base import SECRET_KEY, SITE_URL, ALLOWED_HOSTS as _BASE_HOSTS

DEBUG = False

# --- Secret key -----------------------------------------------------------
# NOTE: SECRET_KEY also encrypts saved SMTP passwords / API keys (apps/accounts/crypto.py).
# Do not change it casually; to rotate it, put the old value in SECRET_KEY_FALLBACKS.
if SECRET_KEY == 'insecure-default-key-for-leadradar-ai':
    raise ImproperlyConfigured(
        "SECRET_KEY is not set. Add a real SECRET_KEY to the server's .env "
        "(if you already have saved SMTP passwords, keep the key you have been using)."
    )
if SECRET_KEY.startswith('django-insecure') or len(SECRET_KEY) < 32:
    warnings.warn(
        "SECRET_KEY looks weak or like a placeholder. Rotate it using SECRET_KEY_FALLBACKS "
        "so saved SMTP passwords / API keys stay readable (see .env.example).",
        RuntimeWarning,
    )

# --- Hosts ----------------------------------------------------------------
_hosts = [h for h in _BASE_HOSTS if h != '*']
_site_host = urlparse(SITE_URL).hostname if SITE_URL else None
if _site_host and _site_host not in _hosts:
    _hosts.append(_site_host)
if not _hosts or _hosts == ['localhost', '127.0.0.1']:
    if not _site_host:
        raise ImproperlyConfigured(
            "Set ALLOWED_HOSTS (e.g. your-domain.com) or SITE_URL (e.g. https://your-domain.com) in .env."
        )
ALLOWED_HOSTS = _hosts

# --- Cookies / browser protections -----------------------------------------
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'
X_FRAME_OPTIONS = 'SAMEORIGIN'   # same-site frames power the in-app tabs; other sites still cannot frame us

# --- HTTPS -----------------------------------------------------------------
# Off by default so a proxy without X-Forwarded-Proto cannot cause a redirect loop.
SECURE_SSL_REDIRECT = os.getenv('FORCE_HTTPS', 'False') == 'True'
SECURE_HSTS_SECONDS = int(os.getenv('SECURE_HSTS_SECONDS', '0') or 0)
if SECURE_HSTS_SECONDS:
    SECURE_HSTS_INCLUDE_SUBDOMAINS = os.getenv('SECURE_HSTS_INCLUDE_SUBDOMAINS', 'False') == 'True'
    SECURE_HSTS_PRELOAD = False
