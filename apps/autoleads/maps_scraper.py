"""Google Maps reader for the Auto Lead Agent (Playwright).

It opens a real browser, searches Google Maps ("restaurant in Karachi, Pakistan"), scrolls the result list and opens each
place to read: name, category, rating, reviews, address, phone and website. It only READS what any visitor can see.

A persistent browser profile is used, so a Google login done once with `python manage.py maps_login` is remembered.

Honest limits
-------------
* Google changes the Maps page from time to time. Every selector is kept in the SELECTORS table below, with fallbacks
  based on aria-labels, so a layout change is a one-line fix.
* Heavy use can trigger Google's "unusual traffic" page. The scraper stops with a clear error instead of fighting it.
* Reading Maps automatically is against Google's Terms of Service. Keep volumes low and use it for your own research.
"""
import logging
import os
import random
import re
import time
from hashlib import sha1
from urllib.parse import quote_plus, unquote

log = logging.getLogger(__name__)


class ScrapeError(Exception):
    """A problem the owner can read and act on (not installed, blocked by Google ...)."""


# Everything that depends on Google's page layout lives here.
SELECTORS = {
    'feed': 'div[role="feed"]',
    'cards': 'div[role="feed"] a.hfpxzc, div[role="feed"] a[href*="/maps/place/"]',
    'end_marker': 'text=/reached the end of the list/i',
    'consent': 'button:has-text("Accept all"), button:has-text("Reject all"), button:has-text("I agree"), form[action*="consent"] button',
}

# JS run inside the place page. Returns raw strings; Python cleans them.
EXTRACT_JS = r"""
() => {
  const text = (el) => el ? (el.innerText || el.textContent || '').trim() : '';
  const attr = (el, a) => el ? (el.getAttribute(a) || '') : '';
  const q = (s) => document.querySelector(s);
  const byLabel = (prefix) => {
    const el = Array.from(document.querySelectorAll('[aria-label]')).find(e => (e.getAttribute('aria-label') || '').toLowerCase().startsWith(prefix));
    return el ? el.getAttribute('aria-label') : '';
  };
  const h1 = q('h1.DUwDvf') || q('h1');
  const phoneBtn = q('button[data-item-id^="phone:tel:"]');
  const siteLink = q('a[data-item-id="authority"]');
  const addrBtn = q('button[data-item-id="address"]');
  const catBtn = q('button.DkEOxe') || q('button[jsaction*="category"]');
  const ratingEl = q('div.F7nice span[aria-hidden="true"]');
  const reviewEl = q('div.F7nice span[aria-label*="review"]') || q('span[aria-label*="reviews"]');
  const starEl = q('span[role="img"][aria-label*="star"]');
  const body = document.body ? document.body.innerText : '';
  return {
    name: text(h1),
    category: text(catBtn),
    rating_text: text(ratingEl) || attr(starEl, 'aria-label'),
    reviews_text: attr(reviewEl, 'aria-label') || text(reviewEl),
    address: attr(addrBtn, 'aria-label') || byLabel('address:'),
    phone: attr(phoneBtn, 'data-item-id') || attr(phoneBtn, 'aria-label') || byLabel('phone:'),
    website: attr(siteLink, 'href') || '',
    closed: /permanently closed/i.test(body),
    temp_closed: /temporarily closed/i.test(body),
    url: location.href,
  };
}
"""


# --------------------------------------------------------------------------
# Cleaning helpers (pure Python, unit-tested)
# --------------------------------------------------------------------------
def parse_rating(text):
    m = re.search(r'(\d+(?:[.,]\d+)?)', text or '')
    if not m:
        return None
    try:
        value = float(m.group(1).replace(',', '.'))
    except ValueError:
        return None
    return value if 0 < value <= 5 else None


def parse_reviews(text):
    """'1,234 reviews' -> 1234, '(87)' -> 87, '2.1K reviews' -> 2100."""
    text = (text or '').strip()
    m = re.search(r'(\d[\d,.\s]*)\s*([kK])?', text)
    if not m:
        return 0
    raw = m.group(1).replace(',', '').replace(' ', '')
    try:
        value = float(raw)
    except ValueError:
        return 0
    if m.group(2):
        value *= 1000
    return int(value)


def clean_phone(text):
    """'phone:tel:+92 300 1234567' / 'Phone: 0300 1234567' -> '+923001234567' (digits and a leading +)."""
    text = (text or '').strip()
    text = re.sub(r'^(phone:tel:|phone:|tel:)\s*', '', text, flags=re.I)
    plus = text.startswith('+')
    digits = re.sub(r'\D', '', text)
    if len(digits) < 6:
        return ''
    return ('+' if plus else '') + digits[:15]


def clean_address(text):
    return re.sub(r'^address:\s*', '', (text or '').strip(), flags=re.I)[:300]


def clean_website(url):
    """Maps sometimes wraps the link in a google.com/url?q= redirect."""
    url = (url or '').strip()
    if not url:
        return ''
    if 'google.com/url' in url:
        m = re.search(r'[?&](?:q|url)=([^&]+)', url)
        if m:
            url = unquote(m.group(1))
    return url[:500]


def place_key(href, name='', address=''):
    """A stable id for a place: Google's feature id when the URL has it, else a hash of name + address."""
    m = re.search(r'(0x[0-9a-f]+:0x[0-9a-f]+)', href or '', re.I)
    if m:
        return m.group(1).lower()
    m = re.search(r'!1s([^!?]+)', href or '')
    if m:
        return m.group(1)[:80]
    return sha1(f'{name}|{address}'.lower().encode()).hexdigest()[:20]


def build_search_url(query, language='en'):
    return f'https://www.google.com/maps/search/{quote_plus(query)}?hl={language}'


def normalise_place(raw, href=''):
    """Turn the raw strings from EXTRACT_JS into a clean dict. Returns None when it is not a usable business."""
    name = (raw.get('name') or '').strip()
    if not name or raw.get('closed'):
        return None
    address = clean_address(raw.get('address'))
    return {
        'name': name[:255],
        'category': (raw.get('category') or '').strip()[:100],
        'rating': parse_rating(raw.get('rating_text')),
        'reviews': parse_reviews(raw.get('reviews_text')),
        'address': address,
        'phone': clean_phone(raw.get('phone')),
        'website': clean_website(raw.get('website')),
        'maps_url': (raw.get('url') or href or '')[:500],
        'place_key': place_key(href or raw.get('url') or '', name, address),
        'temp_closed': bool(raw.get('temp_closed')),
    }


# --------------------------------------------------------------------------
# Browser
# --------------------------------------------------------------------------
def playwright_available():
    try:
        import playwright  # noqa: F401  (only checking that it can be imported)
        return True
    except ImportError:
        return False


def _settings():
    from django.conf import settings
    base = getattr(settings, 'BASE_DIR', os.getcwd())
    return {
        'profile_dir': str(getattr(settings, 'AUTOLEADS_PROFILE_DIR', '') or os.path.join(str(base), '.browser_profile', 'maps')),
        'headless': bool(getattr(settings, 'AUTOLEADS_HEADLESS', True)),
        'channel': getattr(settings, 'AUTOLEADS_BROWSER_CHANNEL', '') or None,
        'max_seconds': int(getattr(settings, 'AUTOLEADS_MAX_SECONDS', 900)),
        'delay_min': float(getattr(settings, 'AUTOLEADS_DELAY_MIN', 1.2)),
        'delay_max': float(getattr(settings, 'AUTOLEADS_DELAY_MAX', 2.8)),
        'language': getattr(settings, 'AUTOLEADS_LANGUAGE', 'en'),
        'grow_wait': float(getattr(settings, 'AUTOLEADS_GROW_WAIT', 6)),
    }


def open_browser(playwright, headless=None, opts=None):
    """Persistent context = cookies and the Google login survive between runs."""
    opts = opts or _settings()
    os.makedirs(opts['profile_dir'], exist_ok=True)
    kwargs = dict(
        user_data_dir=opts['profile_dir'],
        headless=opts['headless'] if headless is None else headless,
        locale='en-US',
        viewport={'width': 1366, 'height': 900},
        args=['--disable-blink-features=AutomationControlled', '--no-first-run', '--no-default-browser-check'],
    )
    if opts['channel']:
        kwargs['channel'] = opts['channel']
    try:
        return playwright.chromium.launch_persistent_context(**kwargs)
    except Exception as exc:
        msg = str(exc)
        if 'Executable doesn' in msg or 'playwright install' in msg:
            raise ScrapeError('The browser is not installed yet. Run once:  playwright install chromium') from exc
        if 'user data directory is already in use' in msg.lower() or 'ProcessSingleton' in msg:
            raise ScrapeError('The agent browser window is already open (another run or maps_login). Close it and try again.') from exc
        raise ScrapeError(f'Could not start the browser: {msg[:200]}') from exc


def _blocked(page):
    url = page.url or ''
    if '/sorry/' in url or 'google.com/sorry' in url:
        return True
    try:
        return bool(page.locator('text=/unusual traffic/i').count())
    except Exception:
        return False


def _accept_consent(page):
    """The EU/Pakistan cookie page: click through so the Maps page can load."""
    try:
        if 'consent.google' in (page.url or ''):
            page.locator(SELECTORS['consent']).first.click(timeout=4000)
            page.wait_for_load_state('domcontentloaded', timeout=10000)
    except Exception:
        pass


def _collect_cards(page):
    """[(href, label)] for every place currently loaded in the result list."""
    try:
        return page.eval_on_selector_all(
            SELECTORS['cards'],
            "els => els.map(e => [e.href || e.getAttribute('href') || '', e.getAttribute('aria-label') || ''])")
    except Exception:
        return []


def _scroll_results(page, want, deadline, delay_range, grow_wait=6.0):
    """Scroll the result list until `want` places are loaded, the list ends, nothing new loads, or time is up.

    After every scroll we wait up to `grow_wait` seconds for new cards (Google loads them over the network)."""
    cards = _collect_cards(page)
    misses = 0
    while len(cards) < want and time.time() < deadline:
        try:
            marker = page.locator(SELECTORS['end_marker'])
            if marker.count() and marker.first.is_visible():
                break
        except Exception:
            pass
        try:
            page.eval_on_selector(SELECTORS['feed'], 'el => el.scrollBy(0, el.scrollHeight)')
        except Exception:
            page.mouse.wheel(0, 4000)
        grew = False
        wait_until = min(time.time() + grow_wait, deadline)
        while time.time() < wait_until:
            page.wait_for_timeout(300)
            now_cards = _collect_cards(page)
            if len(now_cards) > len(cards):
                cards, grew = now_cards, True
                break
        misses = 0 if grew else misses + 1
        if misses >= 2:
            break
        page.wait_for_timeout(int(random.uniform(*delay_range) * 1000))
    return cards


def search_places(query, limit=30, opts=None, context=None, log_fn=None):
    """Yield one clean place dict at a time for a Maps search. Closing the generator closes the browser.

    `context` lets tests (or maps_login) supply an already-open browser context.
    """
    opts = opts or _settings()
    log_fn = log_fn or (lambda msg: None)
    deadline = time.time() + opts['max_seconds']
    delay_range = (opts['delay_min'], opts['delay_max'])

    own_pw = None
    ctx = context
    if ctx is None:
        if not playwright_available():
            raise ScrapeError('Playwright is not installed. Run:  pip install playwright  and then  playwright install chromium')
        from playwright.sync_api import sync_playwright
        own_pw = sync_playwright().start()
        ctx = open_browser(own_pw, opts=opts)
    try:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.set_default_timeout(15000)
        page.goto(build_search_url(query, opts['language']), wait_until='domcontentloaded')
        _accept_consent(page)
        if _blocked(page):
            raise ScrapeError('Google asked for a human check ("unusual traffic"). Open the agent browser with `python manage.py maps_login`, '
                              'solve it / sign in, then run again later with a smaller number of leads.')
        try:
            page.wait_for_selector(f"{SELECTORS['feed']}, h1", timeout=15000)
        except Exception:
            log_fn(f'No results list appeared for "{query}".')
            return

        cards = _scroll_results(page, max(limit, 1), deadline, delay_range, opts.get('grow_wait', 6.0))
        if not cards:
            # a search with exactly one match opens the place directly
            raw = page.evaluate(EXTRACT_JS)
            place = normalise_place(raw, page.url)
            if place:
                yield place
            return
        log_fn(f'"{query}": {len(cards)} places in the list, reading up to {limit}.')

        detail = ctx.new_page()
        detail.set_default_timeout(15000)
        done = 0
        seen_keys = set()
        for href, label in cards:
            if done >= limit or time.time() > deadline:
                break
            key = place_key(href, label)
            if not href or key in seen_keys:
                continue
            seen_keys.add(key)
            try:
                detail.goto(href, wait_until='domcontentloaded')
                if _blocked(detail):
                    raise ScrapeError('Google asked for a human check ("unusual traffic") while reading places. Try again later.')
                detail.wait_for_selector('h1', timeout=10000)
                detail.wait_for_timeout(int(random.uniform(*delay_range) * 1000))
                raw = detail.evaluate(EXTRACT_JS)
            except ScrapeError:
                raise
            except Exception as exc:
                log_fn(f'Skipped a place ({label[:40] or href[-30:]}): {str(exc)[:80]}')
                continue
            place = normalise_place(raw, href)
            if place is None:
                continue
            place['place_key'] = place_key(href, place['name'], place['address'])
            done += 1
            yield place
    finally:
        if context is None:
            try:
                ctx.close()
            except Exception:
                pass
            if own_pw is not None:
                try:
                    own_pw.stop()
                except Exception:
                    pass


def login_session(url='https://accounts.google.com/', opts=None):
    """Open a visible browser on the agent profile so the owner can sign in to Google once. Returns when the window is closed."""
    opts = opts or _settings()
    if not playwright_available():
        raise ScrapeError('Playwright is not installed. Run:  pip install playwright  and then  playwright install chromium')
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        ctx = open_browser(pw, headless=False, opts=opts)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(url)
            # wait until the owner closes the window
            while True:
                try:
                    if not ctx.pages:
                        break
                    ctx.pages[0].wait_for_timeout(1000)
                except Exception:
                    break
        finally:
            try:
                ctx.close()
            except Exception:
                pass
