"""Gap Finder: find businesses that clearly need a website, SEO, design or marketing.

Two ways in
-----------
1. Search an area: businesses from OpenStreetMap that have NO website listed (or only a Facebook/Instagram page),
   ranked by a size estimate so the bigger ones come first.
2. Audit a list you paste (name | website | city): every site is visited and its digital presence is scored.

Everything is measured, nothing is invented: a signal is only reported when the page (or the map data) shows it.
The size score is an ESTIMATE built from public map tags (branches, opening hours, rooms, brand ...), not revenue.
"""
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from django.utils import timezone

from apps.website.security import is_public_url

from . import dedupe
from . import discovery as disc
from .models import Lead

log = logging.getLogger(__name__)

SOCIAL_ONLY_HOSTS = ('facebook.com', 'fb.com', 'instagram.com', 'linktr.ee', 'wa.me', 'whatsapp.com', 'tiktok.com', 'google.com', 'goo.gl', 'maps.app')
ANALYTICS_MARKERS = ('googletagmanager.com', 'google-analytics.com', 'gtag(', 'fbq(', 'connect.facebook.net', 'hotjar', 'clarity.ms', 'matomo', 'plausible.io', 'analytics.js', 'ga.js')
PIXEL_MARKERS = ('fbq(', 'connect.facebook.net/en_us/fbevents', 'snap.licdn.com', 'analytics.tiktok.com', 'googleadservices.com', 'ads-twitter')
SOCIAL_LINK_MARKERS = ('facebook.com/', 'instagram.com/', 'linkedin.com/', 'twitter.com/', 'x.com/', 'youtube.com/', 'tiktok.com/')
BUILDER_MARKERS = {'wix.com': 'Wix', 'weebly.com': 'Weebly', 'blogspot.com': 'Blogger', 'wordpress.com': 'WordPress.com (free)', 'sites.google.com': 'Google Sites'}

# service -> why (shown to the owner as the pitch angle)
SERVICE_LABELS = {
    'website': 'Website Development',
    'redesign': 'Website Redesign / Mobile-friendly rebuild',
    'seo': 'SEO & Google visibility',
    'marketing': 'Digital Marketing & Ads tracking',
    'social': 'Social media management',
    'booking': 'Online booking / ordering system',
    'software': 'Custom Software / POS / ERP / CRM',
}


# --------------------------------------------------------------------------
# Size estimate (from map tags)
# --------------------------------------------------------------------------
def size_from_tags(tags, branch_count=1):
    """0-100 estimate of how big/established a business is, using only public map data. Returns (score, reasons)."""
    score, why = 0, []

    def add(points, reason):
        nonlocal score
        score += points
        why.append(reason)

    if branch_count >= 2:
        add(min(15 + 5 * branch_count, 35), f'{branch_count} branches found in this area')
    if tags.get('brand') or tags.get('brand:wikidata') or tags.get('network'):
        add(15, 'part of a brand / network')
    if tags.get('operator'):
        add(6, 'run by a named operator')
    for key, label, pts in (('rooms', 'rooms', 12), ('beds', 'beds', 12), ('capacity', 'seating capacity', 8), ('stars', 'star rating', 8)):
        if tags.get(key):
            add(pts, f'has {label} listed')
    try:
        if int(re.sub(r'\D', '', tags.get('building:levels', '') or '0') or 0) >= 4:
            add(8, 'multi-storey building')
    except ValueError:
        pass
    if tags.get('opening_hours'):
        add(5, 'opening hours listed')
    if tags.get('phone') or tags.get('contact:phone'):
        add(5, 'phone listed')
    for key in ('delivery', 'takeaway', 'outdoor_seating', 'internet_access', 'air_conditioning', 'drive_through'):
        if tags.get(key) in ('yes', 'wlan', 'wired'):
            add(2, key.replace('_', ' '))
    if tags.get('wheelchair') == 'yes':
        add(2, 'wheelchair access')
    if tags.get('payment:cards') == 'yes' or tags.get('payment:credit_cards') == 'yes':
        add(3, 'takes cards')
    return min(score, 100), why


# --------------------------------------------------------------------------
# Presence audit (website / social)
# --------------------------------------------------------------------------
def _fetch(url, timeout=7):
    started = time.time()
    try:
        resp = requests.get(url, headers=disc.BROWSER_HEADERS, timeout=timeout, allow_redirects=True)
    except requests.RequestException:
        return None, round(time.time() - started, 2)
    return resp, round(time.time() - started, 2)


def _exists(url, timeout=5):
    try:
        resp = requests.get(url, headers=disc.BROWSER_HEADERS, timeout=timeout, allow_redirects=True)
        return resp.status_code == 200 and len(resp.content) > 20
    except requests.RequestException:
        return False


def audit_presence(url, source=''):
    """Visit a website and report what is missing. Returns dict(gap, findings[], services[], live, kind).

    An empty url means the SOURCE (`source`, e.g. "OpenStreetMap") lists no website - that is not proof the business has none.
    """
    url = (url or '').strip()
    findings, services = [], []

    def need(points, text, *svc):
        findings.append((points, text))
        for s in svc:
            if s not in services:
                services.append(s)

    if not url:
        need(60, f'No website listed in {source}' if source else 'No website listed', 'website', 'seo', 'marketing')
        return _result(findings, services, live=False, kind='none')

    if not url.lower().startswith(('http://', 'https://')):
        url = 'https://' + url
    host = (urlparse(url).hostname or '').lower()
    if any(host == h or host.endswith('.' + h) for h in SOCIAL_ONLY_HOSTS):
        need(55, 'Only a social-media/map page - no real website of its own', 'website', 'seo', 'marketing')
        return _result(findings, services, live=False, kind='social_only')
    if not is_public_url(url):
        need(0, 'Address is not a public website, so it was not scanned')
        return _result(findings, services, live=False, kind='skipped')

    resp, seconds = _fetch(url)
    if resp is None and url.startswith('https://'):
        resp, seconds = _fetch('http://' + url[len('https://'):])
    if resp is None or resp.status_code >= 400 or disc.is_parked_url(resp.url) or not disc.is_live_response(resp.status_code, resp.text[:400000]):
        need(50, 'Website is down, expired or parked', 'website', 'seo')
        return _result(findings, services, live=False, kind='dead')

    html = resp.text[:400000]
    low = html.lower()
    soup = BeautifulSoup(html, 'html.parser')
    final = resp.url

    if not final.startswith('https://'):
        need(8, 'Not secure (no HTTPS)', 'redesign')
    if not soup.find('meta', attrs={'name': lambda x: x and x.lower() == 'viewport'}):
        need(10, 'Not mobile friendly (no viewport tag)', 'redesign')
    title = (soup.title.string or '').strip() if soup.title and soup.title.string else ''
    if len(title) < 10:
        need(4, 'Missing or very short page title', 'seo')
    desc = soup.find('meta', attrs={'name': lambda x: x and x.lower() == 'description'})
    if not (desc and (desc.get('content') or '').strip()):
        need(6, 'No meta description for Google', 'seo')
    if not (soup.find('h1') and soup.find('h1').get_text(strip=True)):
        need(4, 'No main heading (H1)', 'seo')
    if not soup.find('meta', property='og:title'):
        need(2, 'No social sharing preview (Open Graph)', 'social')
    if 'application/ld+json' not in low:
        need(3, 'No structured data (rich Google results)', 'seo')
    if not any(m in low for m in ANALYTICS_MARKERS):
        need(8, 'No analytics - owner cannot see visitors or leads', 'marketing')
    if not any(m in low for m in PIXEL_MARKERS):
        need(3, 'No ad pixel - cannot run retargeting ads', 'marketing')
    if not any(m in low for m in SOCIAL_LINK_MARKERS):
        need(4, 'Website links to no social media profiles', 'social')
    base = f'{urlparse(final).scheme}://{urlparse(final).netloc}'
    if not _exists(urljoin(base, '/sitemap.xml')):
        need(3, 'No sitemap.xml', 'seo')
    imgs = soup.find_all('img')
    if imgs and sum(1 for i in imgs if not i.get('alt')) / len(imgs) > 0.5:
        need(3, 'Most images have no alt text', 'seo')
    text = soup.get_text(' ', strip=True).lower()
    if not any(k in text for k in ('book', 'appointment', 'reserv', 'order online', 'add to cart', 'whatsapp', 'wa.me')) and 'wa.me' not in low:
        need(4, 'No booking, ordering or WhatsApp call-to-action', 'booking')
    years = [int(y) for y in re.findall(r'(?:©|&copy;|copyright)\s*(?:\d{4}\s*[-–]\s*)?(20\d{2})', low)]
    if years and max(years) <= date.today().year - 3:
        need(6, f'Looks outdated (footer says {max(years)})', 'redesign')
    if seconds > 4:
        need(6, f'Slow to load ({seconds}s)', 'redesign')
    for marker, name in BUILDER_MARKERS.items():
        if marker in host or marker in low[:6000]:
            need(4, f'Built on a free/basic builder ({name})', 'redesign')
            break
    return _result(findings, services, live=True, kind='site')


def _result(findings, services, live, kind):
    gap = min(sum(p for p, _ in findings), 100)
    return {'gap': gap, 'findings': [t for _, t in findings], 'services': services, 'live': live, 'kind': kind}


def unknown_presence():
    """No website was given and nothing says whether one exists: nothing is checked and nothing is claimed."""
    return {'gap': 0, 'findings': ['Website status unknown - no website was provided, so nothing was checked'],
            'services': [], 'live': None, 'kind': 'unknown'}


# --------------------------------------------------------------------------
# Combine + save
# --------------------------------------------------------------------------
def combined_score(gap, size):
    """How attractive the prospect is: a big gap matters most, size makes it worth the effort."""
    return min(100, round(gap * 0.65 + size * 0.35))


def report_text(audit, size_reasons, size):
    lines = [f"Digital gap {audit['gap']}/100 - what is missing:"]
    lines += [f'- {f}' for f in audit['findings']] or ['- Nothing major found']
    if audit['services']:
        lines.append('Pitch: ' + ', '.join(SERVICE_LABELS[s] for s in audit['services'] if s in SERVICE_LABELS))
    if size is not None:
        lines.append(f"Size estimate {size}/100 (from public map data, not revenue)" + (': ' + '; '.join(size_reasons) if size_reasons else ''))
    return '\n'.join(lines)


def save_candidate(workspace, cand, audit, size, size_reasons):
    """Create (or refresh) the Lead for one scored business. Returns (lead, created).

    Duplicates are found by source id, website domain or phone (see dedupe.py). A name-only match is NOT merged:
    the existing lead is returned untouched with `lead._possible_duplicate = True` so the caller can report it.
    """
    ext = cand.get('external_id') or ''
    lead, reason = dedupe.find_existing(workspace, ext, cand.get('website', ''), cand.get('phone', ''),
                                        cand['business_name'], cand.get('city', ''))
    if reason == 'possible_name':
        lead._possible_duplicate = True
        return lead, False
    created = lead is None
    if created:
        lead = Lead(workspace=workspace, business_name=cand['business_name'][:255], source='GAP_FINDER', status='NEW',
                    client_type=cand.get('client_type', 'WEB_GAP'))
    elif audit['kind'] == 'unknown':          # nothing new was learned: do not overwrite earlier audit data
        return lead, False
    lead.website = cand.get('website', '') if audit['kind'] not in ('none', 'social_only', 'unknown') else (lead.website or '')
    lead.phone = lead.phone or cand.get('phone', '')
    lead.email = lead.email or cand.get('email', '')
    lead.city = lead.city or cand.get('city', '')
    lead.state_province = lead.state_province or (cand.get('state_province') or '')[:100]
    lead.country = cand.get('country') or lead.country
    lead.industry = cand.get('industry') or lead.industry
    lead.external_id = lead.external_id or ext
    lead.source_url = lead.source_url or (cand.get('source_url') or '')[:500]
    # website status: never "none" unless the source itself says there is no website
    if not lead.website and lead.website_status != 'CONFIRMED_NONE':
        if audit['kind'] in ('none', 'social_only'):
            lead.website_status = 'NOT_LISTED'
            lead.website_status_source = (cand.get('website_source') or 'source listing')[:60]
        elif audit['kind'] == 'unknown' and lead.website_status != 'NOT_LISTED':
            lead.website_status = 'UNKNOWN'
    lead.gap_score = audit['gap']
    lead.size_score = size or 0
    lead.gap_report = report_text(audit, size_reasons, size)
    lead.gap_services = ','.join(audit['services'])
    lead.opportunity_score = combined_score(audit['gap'], size) if size is not None else audit['gap']
    if audit['live'] is not None and lead.website:
        lead.is_website_live = audit['live']
        lead.website_checked_at = timezone.now()
    lead.save()
    return lead, created


# --------------------------------------------------------------------------
# Mode 1: search an area for businesses with no / weak web presence
# --------------------------------------------------------------------------
def _nowebsite_query(industry, bbox, limit):
    s, w, n, e = bbox
    filters = disc.OSM_FILTERS.get(industry) or disc.OSM_FILTERS['Other']
    parts = [f'nwr{flt}["name"][!"website"][!"contact:website"][!"url"]({s},{w},{n},{e});' for flt in filters]
    return f'[out:json][timeout:25];({"".join(parts)});out tags center {limit};'


def _norm_name(name):
    return re.sub(r'[^a-z0-9]+', ' ', (name or '').lower()).strip()


def find_area_candidates(industry, city, country, limit=60, state=''):
    """Return [(candidate, size, reasons)] for businesses with no website in the map data, biggest first."""
    bbox = disc._geocode(city, country, state) if state else disc._geocode(city, country)
    if not bbox:
        raise disc.DiscoveryError(f'Could not find "{city}" on the map. Check the spelling or try a nearby city.')
    elements = disc._fetch_overpass_elements(_nowebsite_query(industry, bbox, min(limit * 4, 400)))
    rows = [el for el in elements if (el.get('tags') or {}).get('name')]
    counts = {}
    for el in rows:
        key = _norm_name(el['tags']['name'])
        counts[key] = counts.get(key, 0) + 1
    out, seen = [], set()
    for el in rows:
        tags = el['tags']
        key = _norm_name(tags['name'])
        if key in seen:
            continue
        seen.add(key)
        size, reasons = size_from_tags(tags, counts.get(key, 1))
        social = ' '.join(str(tags.get(k, '')) for k in ('contact:facebook', 'facebook', 'contact:instagram', 'instagram'))
        cand = {
            'external_id': f"{el.get('type', 'node')}/{el.get('id')}",
            'business_name': tags['name'][:255],
            'website': '',
            'phone': (tags.get('phone') or tags.get('contact:phone') or '').split(';')[0].strip()[:50],
            'email': (tags.get('email') or tags.get('contact:email') or '').split(';')[0].strip(),
            'city': (tags.get('addr:city') or city or '')[:100],
            'state_province': (tags.get('addr:state') or tags.get('addr:province') or state or '')[:100],
            'country': country,
            'industry': industry,
            'has_social': bool(social.strip()),
            'website_source': 'OpenStreetMap',
            'source_url': f"https://www.openstreetmap.org/{el.get('type', 'node')}/{el.get('id')}",
        }
        out.append((cand, size, reasons))
    out.sort(key=lambda row: (row[1], bool(row[0]['phone'])), reverse=True)
    return out


def run_area_search(workspace, industry, city, country, count=15, min_size=0, state=''):
    count = max(1, min(int(count or 15), 40))
    industry = industry if industry in disc.OSM_FILTERS else 'Restaurant'
    rows = find_area_candidates(industry, city, country, limit=count * 3, state=state)
    audit = audit_presence('', source='OpenStreetMap')
    created, refreshed, skipped, possible = [], 0, 0, []
    for cand, size, reasons in rows:
        if size < min_size:
            skipped += 1
            continue
        a = dict(audit)
        a['findings'] = list(audit['findings']) + (['Has a social-media page listed on the map'] if cand.get('has_social') else [])
        if not cand['phone'] and not cand['email']:
            skipped += 1                      # nothing to contact them with - not useful
            continue
        lead, was_new = save_candidate(workspace, cand, a, size, reasons)
        if getattr(lead, '_possible_duplicate', False):
            possible.append(lead)
        elif was_new:
            created.append(lead)
        else:
            refreshed += 1
        if len(created) >= count:
            break
    return {'created': created, 'refreshed': refreshed, 'skipped': skipped, 'found': len(rows), 'possible_duplicates': possible}


# --------------------------------------------------------------------------
# Mode 2: audit a pasted list
# --------------------------------------------------------------------------
LINE_SPLIT = re.compile(r'\s*[|,\t]\s*')
URL_LIKE = re.compile(r'^(https?://)?[\w.-]+\.[a-z]{2,}(/.*)?$', re.I)


def parse_list(text):
    """Lines like 'Acme Foods | acmefoods.pk | Karachi', or just 'acmefoods.pk', or just a name."""
    items = []
    for raw in (text or '').splitlines():
        raw = raw.strip()
        if not raw:
            continue
        parts = [p for p in LINE_SPLIT.split(raw) if p]
        name = site = city = ''
        for p in parts:
            if URL_LIKE.match(p) and not site:
                site = p
            elif not name:
                name = p
            elif not city:
                city = p
        if not name and site:
            name = (urlparse(site if '//' in site else '//' + site).hostname or site).replace('www.', '')
        if name:
            items.append({'business_name': name[:255], 'website': site, 'city': city[:100]})
    return items[:40]


def run_list_audit(workspace, text, industry='Other', country='Pakistan', min_gap=0):
    items = parse_list(text)
    if not items:
        raise disc.DiscoveryError('Paste at least one business name or website, one per line.')
    results = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(audit_presence if it['website'] else (lambda _u: unknown_presence()), it['website']): it
                   for it in items}
        for fut in as_completed(futures):
            it = futures[fut]
            try:
                results.append((it, fut.result()))
            except Exception as exc:   # one broken site must not stop the batch
                log.warning('audit failed for %s: %s', it, exc)
    created, refreshed, skipped, possible = [], 0, 0, []
    for it, audit in sorted(results, key=lambda r: r[1]['gap'], reverse=True):
        if audit['gap'] < min_gap or audit['kind'] == 'skipped':
            skipped += 1
            continue
        cand = {'external_id': '', 'business_name': it['business_name'], 'website': it['website'] if audit['kind'] not in ('none', 'social_only') else '',
                'phone': '', 'email': '', 'city': it['city'], 'country': country, 'industry': industry}
        if audit['kind'] == 'site':
            html_info = disc.check_website(it['website'] if it['website'].startswith('http') else 'https://' + it['website'])
            if html_info.get('html'):
                cand['email'] = disc._best_email(disc.extract_emails(html_info['html']), disc._domain(html_info['final_url'])) or ''
        lead, was_new = save_candidate(workspace, cand, audit, None, [])
        if getattr(lead, '_possible_duplicate', False):
            possible.append(lead)
        elif was_new:
            created.append(lead)
        else:
            refreshed += 1
    return {'created': created, 'refreshed': refreshed, 'skipped': skipped, 'found': len(items), 'possible_duplicates': possible}
