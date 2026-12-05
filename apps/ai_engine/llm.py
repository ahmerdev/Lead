"""
One place that talks to the AI providers: Claude (Anthropic), ChatGPT (OpenAI) and Gemini (Google).

Keys and the choice of provider come from the user's Settings page (AI & Muse tab). Keys that are
still in .env (ANTHROPIC_API_KEY, OPENAI_API_KEY, GEMINI_API_KEY) keep working as a fallback, so
nothing breaks for existing installs. AI_PROVIDER in .env is only used while the user has not
picked a provider in Settings.

Provider order: the one chosen in Settings first, then every other connected one (so a quota
error on one does not stop the work). With "Automatic": Claude, OpenAI, Gemini.
Callers must always have a heuristic fallback: every function here returns an empty result instead of raising.
"""
import json
import logging
import os
import re

from django.conf import settings

log = logging.getLogger(__name__)

PROVIDERS = ('anthropic', 'openai', 'gemini')
LABELS = {'anthropic': 'Claude (Anthropic)', 'openai': 'ChatGPT (OpenAI)', 'gemini': 'Gemini (Google)'}
DEFAULT_MODELS = {'anthropic': 'claude-sonnet-4-5', 'openai': 'gpt-4o-mini', 'gemini': 'gemini-2.5-flash'}


# --------------------------------------------------------------------------
# Where the keys and the choice come from
# --------------------------------------------------------------------------
def _user_settings(user):
    if user is None:
        return None
    try:
        from apps.accounts.services import get_user_settings
        return get_user_settings(user)
    except Exception:  # settings row problems must never break outreach
        return None


def _saved_key(provider, user):
    s = _user_settings(user)
    if s is None:
        return ''
    try:
        return getattr(s, f'{provider}_api_key', '') or ''
    except Exception:  # decrypt problems (e.g. SECRET_KEY changed) must never break outreach
        return ''


def _env_key(provider):
    if provider == 'anthropic':
        return getattr(settings, 'ANTHROPIC_API_KEY', '') or ''
    if provider == 'openai':
        return getattr(settings, 'OPENAI_API_KEY', '') or os.getenv('OPENAI_API_KEY', '')
    return getattr(settings, 'GEMINI_API_KEY', '') or ''


def get_key(provider, user=None):
    """The key Settings holds for this user, else the one in .env, else ''."""
    return _saved_key(provider, user) or _env_key(provider)


def get_model(provider, user=None):
    s = _user_settings(user)
    chosen = (getattr(s, f'{provider}_model', '') or '').strip() if s is not None else ''
    if chosen:
        return chosen
    if provider == 'anthropic':
        return getattr(settings, 'ANTHROPIC_MODEL', '') or DEFAULT_MODELS['anthropic']
    return DEFAULT_MODELS[provider]


def preferred_provider(user=None):
    """'auto', 'none' or one of PROVIDERS: Settings first, then AI_PROVIDER from .env."""
    s = _user_settings(user)
    wanted = (getattr(s, 'ai_provider', '') or 'auto') if s is not None else 'auto'
    if wanted == 'auto':
        wanted = (getattr(settings, 'AI_PROVIDER', 'auto') or 'auto').lower()
    return wanted if wanted in PROVIDERS + ('none',) else 'auto'


def available_providers(user=None):
    """Ordered list of providers that have a key. The chosen one comes first."""
    wanted = preferred_provider(user)
    if wanted == 'none':
        return []
    ready = [p for p in PROVIDERS if get_key(p, user)]
    if wanted in ready:
        ready.remove(wanted)
        ready.insert(0, wanted)
    return ready


def provider_status(user=None):
    """One row per provider for the Settings page."""
    active = available_providers(user)
    rows = []
    for p in PROVIDERS:
        saved, env = bool(_saved_key(p, user)), bool(_env_key(p))
        rows.append({
            'key': p, 'label': LABELS[p],
            'source': 'settings' if saved else ('env' if env else ''),
            'connected': saved or env,
            'default_model': get_model(p, None),
            'in_use': bool(active) and active[0] == p,
        })
    return rows


# --------------------------------------------------------------------------
# The calls
# --------------------------------------------------------------------------
def _call_anthropic(prompt, system, max_tokens, key, model):
    import anthropic
    client = anthropic.Anthropic(api_key=key, timeout=60.0, max_retries=2)
    kwargs = dict(model=model, max_tokens=max_tokens, messages=[{'role': 'user', 'content': prompt}])
    if system:
        kwargs['system'] = system
    msg = client.messages.create(**kwargs)
    return ''.join(getattr(block, 'text', '') for block in msg.content if getattr(block, 'type', '') == 'text').strip()


def _call_openai(prompt, system, max_tokens, key, model):
    import requests
    messages = ([{'role': 'system', 'content': system}] if system else []) + [{'role': 'user', 'content': prompt}]
    resp = requests.post(
        'https://api.openai.com/v1/chat/completions',
        headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'},
        json={'model': model, 'messages': messages, 'max_completion_tokens': max_tokens},
        timeout=60)
    if resp.status_code != 200:
        try:
            detail = resp.json().get('error', {}).get('message', '')
        except ValueError:
            detail = ''
        raise RuntimeError(f'OpenAI answered HTTP {resp.status_code}. {detail}'.strip())
    choices = resp.json().get('choices') or [{}]
    return ((choices[0].get('message') or {}).get('content') or '').strip()


def _call_gemini(prompt, system, max_tokens, key, model):
    from google import genai
    client = genai.Client(api_key=key)
    contents = f"{system}\n\n{prompt}" if system else prompt
    response = client.models.generate_content(model=model, contents=contents)
    return (response.text or '').strip()


_CALLERS = {'anthropic': _call_anthropic, 'openai': _call_openai, 'gemini': _call_gemini}


def _clean_error(exc, key):
    text = str(exc) or exc.__class__.__name__
    if key:
        text = text.replace(key, '***')
    return re.sub(r'\s+', ' ', text)[:300]


def generate_text(prompt, system='', user=None, max_tokens=900):
    """Returns (text, provider). ('', '') when no provider is configured or every call failed."""
    for provider in available_providers(user):
        key = get_key(provider, user)
        try:
            text = _CALLERS[provider](prompt, system, max_tokens, key, get_model(provider, user))
            if text:
                return text, provider
        except Exception as exc:  # network, quota, bad key ... fall through to the next provider
            log.warning('AI provider %s failed: %s', provider, _clean_error(exc, key))
    return '', ''


def test_provider(provider, user=None):
    """Tiny live call for the "Test" button. Returns (ok, message)."""
    if provider not in PROVIDERS:
        return False, 'Unknown AI provider.'
    key = get_key(provider, user)
    if not key:
        return False, f'No {LABELS[provider]} key is saved yet.'
    model = get_model(provider, user)
    try:
        text = _CALLERS[provider]('Reply with the single word: ready', 'You are a connection test.', 64, key, model)
    except Exception as exc:
        return False, f'{LABELS[provider]} did not accept the connection: {_clean_error(exc, key)}'
    return True, f'{LABELS[provider]} is connected (model {model}).' + (f' It replied: {text[:40]}' if text else '')


def extract_json(text):
    """Pull the first JSON object out of a model reply (handles ```json fences and chatter)."""
    if not text:
        return None
    cleaned = re.sub(r'^```(?:json)?\s*|\s*```$', '', text.strip(), flags=re.IGNORECASE)
    start, end = cleaned.find('{'), cleaned.rfind('}')
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(cleaned[start:end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def generate_json(prompt, system='', user=None, max_tokens=1400):
    """Returns (dict | None, provider)."""
    text, provider = generate_text(prompt, system=system, user=user, max_tokens=max_tokens)
    data = extract_json(text)
    if data is None and text:
        log.warning('AI reply from %s was not valid JSON', provider)
    return data, provider
