"""
Local development settings (manage.py uses these by default).

Safety net: if this module is ever loaded on the live server by mistake, a public HTTPS SITE_URL makes DEBUG
switch itself off, so Django's debug pages (route list, settings, code) are never shown to visitors.
Set FORCE_DEBUG=True in .env if you really want DEBUG with a public SITE_URL on your own PC.
"""
import os

from .base import *  # noqa: F401,F403
from .base import SITE_URL

DEBUG = not (SITE_URL.startswith('https://') and os.getenv('FORCE_DEBUG', 'False') != 'True')

ALLOWED_HOSTS = ['*']
