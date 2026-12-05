import os
from pathlib import Path
from dotenv import load_dotenv

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Load environment variables from .env file
load_dotenv(BASE_DIR / '.env')

SECRET_KEY = os.getenv('SECRET_KEY', 'insecure-default-key-for-leadradar-ai')

# Old secret keys that are still accepted (comma separated). Django uses them to verify old
# sessions/signatures, and apps/accounts/crypto.py uses them to decrypt saved SMTP passwords
# and API keys. Use this when rotating SECRET_KEY (see .env.example).
SECRET_KEY_FALLBACKS = [k.strip() for k in os.getenv('SECRET_KEY_FALLBACKS', '').split(',') if k.strip()]

# Safe defaults: DEBUG off and localhost only. config.settings.development turns DEBUG on and
# allows every host; config.settings.production requires real hosts (see production.py).
DEBUG = os.getenv('DEBUG', 'False') == 'True'
# Never expose Django's debug pages on a real HTTPS domain, even if DEBUG=True was left in .env.
if DEBUG and os.getenv('SITE_URL', '').startswith('https://') and os.getenv('FORCE_DEBUG', 'False') != 'True':
    DEBUG = False

ALLOWED_HOSTS = [host.strip() for host in os.getenv('ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',') if host.strip()]

# Application definition
DJANGO_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
]

THIRD_PARTY_APPS = [
    'rest_framework',
]

LOCAL_APPS = [
    'apps.accounts',
    'apps.dashboard',
    'apps.leads',
    'apps.scanner',
    'apps.opportunities',
    'apps.ai_engine',
    'apps.crm',
    'apps.outreach',
    'apps.proposals',
    'apps.reports',
    'apps.portfolio',
    'apps.automation',
    'apps.website',
    'apps.social',
    'apps.livechat',
    'apps.marketing',
    'apps.guide',
    'apps.autoleads',
    'apps.media_library',
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

# In-app browser-style tabs show pages in frames of the same site. Other sites still cannot frame us.
X_FRAME_OPTIONS = 'SAMEORIGIN'

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'apps.accounts.context_processors.workspace_context',
                'apps.accounts.context_processors.nav_context',
                'apps.livechat.context_processors.chat_unread',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'
ASGI_APPLICATION = 'config.asgi.application'

# Database: SQLite as requested by user
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

# Custom User Model
AUTH_USER_MODEL = 'accounts.User'

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {'min_length': 6},
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

# Internationalization
LANGUAGE_CODE = 'en-us'
TIME_ZONE = os.getenv('TIME_ZONE', 'Asia/Karachi')
USE_I18N = True
USE_TZ = True

# Static files (CSS, JavaScript, Images)
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
# With DEBUG off Django does not serve /static/ by itself (Django admin CSS/JS then return 404).
# config/urls.py serves it from the app unless a web server already does: set SERVE_STATIC=False to turn that off.
SERVE_STATIC = os.getenv('SERVE_STATIC', 'True') == 'True'

# Media files
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'
# With DEBUG off Django does not serve /media/ by itself. config/urls.py serves it from the app unless your web server
# (nginx, Apache, cPanel) already does: set SERVE_MEDIA=False in .env to turn that off.
SERVE_MEDIA = os.getenv('SERVE_MEDIA', 'True') == 'True'

# Default primary key field type
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Authentication URLs
LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'dashboard:index'
LOGOUT_REDIRECT_URL = 'login'

# REST Framework Configuration
REST_FRAMEWORK = {
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 20,
}

# ---------------------------------------------------------------------------
# Public site URL (used in proposal / portfolio / unsubscribe links sent to clients)
# Example: SITE_URL=https://lead.bytescentral.com
# A per-user "Public site URL" in Settings > Agency still takes priority.
# ---------------------------------------------------------------------------
SITE_URL = os.getenv('SITE_URL', '').rstrip('/')

# Lead Discovery: the hand-typed sample businesses in apps/leads/discovery.py are NOT real discovery results.
# Keep this False (default) so only real map data is saved as leads.
DISCOVERY_USE_CURATED = os.getenv('DISCOVERY_USE_CURATED', 'False') == 'True'

# Facebook / Instagram / Ads (apps.social). Bump this when Meta retires the version.
META_GRAPH_VERSION = os.getenv('META_GRAPH_VERSION', 'v22.0')

# Set BEHIND_PROXY=True when the app runs behind nginx / cPanel (Passenger) so Django
# knows requests are HTTPS and builds https:// links.
if os.getenv('BEHIND_PROXY', 'False') == 'True':
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    USE_X_FORWARDED_HOST = True

_csrf_origins = [o.strip() for o in os.getenv('CSRF_TRUSTED_ORIGINS', SITE_URL).split(',') if o.strip()]
if _csrf_origins:
    CSRF_TRUSTED_ORIGINS = _csrf_origins

# ---------------------------------------------------------------------------
# AI providers.  AI_PROVIDER = auto | anthropic | gemini | none
#   auto: Claude (ANTHROPIC_API_KEY) first, then Gemini, then built-in heuristics.
# ---------------------------------------------------------------------------
AI_PROVIDER = os.getenv('AI_PROVIDER', 'auto').lower()
ANTHROPIC_API_KEY = os.getenv('ANTHROPIC_API_KEY', '')
ANTHROPIC_MODEL = os.getenv('ANTHROPIC_MODEL', 'claude-sonnet-4-5')
AI_MAX_SITE_CHARS = int(os.getenv('AI_MAX_SITE_CHARS', 6000))

# ---------------------------------------------------------------------------
# Outreach automation (sequences)
# ---------------------------------------------------------------------------
AUTOMATION_DAILY_SEND_LIMIT = int(os.getenv('AUTOMATION_DAILY_SEND_LIMIT', 30))   # per workspace per day
AUTOMATION_SEND_START_HOUR = int(os.getenv('AUTOMATION_SEND_START_HOUR', 8))      # local hours (TIME_ZONE below)
AUTOMATION_SEND_END_HOUR = int(os.getenv('AUTOMATION_SEND_END_HOUR', 18))
AUTOMATION_MAX_FAILURES = int(os.getenv('AUTOMATION_MAX_FAILURES', 3))
MARKETING_BATCH_PER_RUN = int(os.getenv('MARKETING_BATCH_PER_RUN', 15))           # campaign emails per cron run

# ---------------------------------------------------------------------------
# Auto Lead Agent (Google Maps via Playwright)
#   One-time setup:  pip install playwright   then   playwright install chromium
#   Optional login:  python manage.py maps_login     (sign in to Google once in the agent's own browser window)
# ---------------------------------------------------------------------------
AUTOLEADS_HEADLESS = os.getenv('AUTOLEADS_HEADLESS', 'True') == 'True'          # False = watch the browser work
AUTOLEADS_BROWSER_CHANNEL = os.getenv('AUTOLEADS_BROWSER_CHANNEL', '')          # '' = bundled Chromium, or 'chrome' / 'msedge'
AUTOLEADS_PROFILE_DIR = os.getenv('AUTOLEADS_PROFILE_DIR', '')                  # default: <project>/.browser_profile/maps
AUTOLEADS_MAX_SECONDS = int(os.getenv('AUTOLEADS_MAX_SECONDS', 900))            # hard time limit per search
AUTOLEADS_DELAY_MIN = float(os.getenv('AUTOLEADS_DELAY_MIN', 1.2))              # polite pause between places (seconds)
AUTOLEADS_DELAY_MAX = float(os.getenv('AUTOLEADS_DELAY_MAX', 2.8))
AUTOLEADS_LANGUAGE = os.getenv('AUTOLEADS_LANGUAGE', 'en')
AUTOLEADS_GROW_WAIT = float(os.getenv('AUTOLEADS_GROW_WAIT', 6))              # seconds to wait for more results after each scroll

# Google Gemini API Key
GEMINI_API_KEY = os.getenv('GEMINI_API_KEY', '')

# Email Configuration (Console backend by default for safety, or SMTP if configured)
EMAIL_BACKEND = os.getenv('EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend')
EMAIL_HOST = os.getenv('EMAIL_HOST', 'smtp.gmail.com')
EMAIL_PORT = int(os.getenv('EMAIL_PORT', 587))
EMAIL_USE_TLS = os.getenv('EMAIL_USE_TLS', 'True') == 'True'
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD', '')
DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL', 'Shahwaiz from LeadRadar <noreply@leadradar.ai>')

# ---------------------------------------------------------------------------
# Email verification (apps/leads/email_verifier.py)
#   Always on: syntax, typo, disposable-domain and DNS/MX checks (needs `pip install dnspython`).
#   To also confirm the MAILBOX itself, set an API provider + key (recommended) and/or EMAIL_VERIFIER_SMTP=True
#   (the SMTP probe needs outgoing port 25, which most home / ISP connections block - then results stay "unknown").
# ---------------------------------------------------------------------------
EMAIL_VERIFIER_AUTO = os.getenv('EMAIL_VERIFIER_AUTO', 'True') == 'True'               # verify new / edited leads automatically
EMAIL_VERIFIER_BLOCK_INVALID = os.getenv('EMAIL_VERIFIER_BLOCK_INVALID', 'True') == 'True'  # never send to addresses verified invalid
EMAIL_VERIFIER_DNS = os.getenv('EMAIL_VERIFIER_DNS', 'True') == 'True'
EMAIL_VERIFIER_SMTP = os.getenv('EMAIL_VERIFIER_SMTP', 'False') == 'True'
EMAIL_VERIFIER_API_PROVIDER = os.getenv('EMAIL_VERIFIER_API_PROVIDER', '').strip().lower()  # zerobounce | millionverifier | reoon | ''
EMAIL_VERIFIER_API_KEY = os.getenv('EMAIL_VERIFIER_API_KEY', '')
EMAIL_VERIFIER_ROLE_IS_RISKY = os.getenv('EMAIL_VERIFIER_ROLE_IS_RISKY', 'False') == 'True'  # info@ / sales@ ... = risky
EMAIL_VERIFIER_HELO = os.getenv('EMAIL_VERIFIER_HELO', 'verifier.local')                # for the SMTP probe: use your real domain
EMAIL_VERIFIER_MAIL_FROM = os.getenv('EMAIL_VERIFIER_MAIL_FROM', 'verify@verifier.local')
EMAIL_VERIFIER_TIMEOUT = int(os.getenv('EMAIL_VERIFIER_TIMEOUT', 8))
