"""Decide whether a Google Maps business is a *proper* lead for Avexia's services.

A place is a good lead when
  (a) it clearly needs a website / redesign / SEO / marketing / software (measured by the Gap Finder audit), or
  (b) it is an agency (web, SEO, marketing, software house) you may want to partner with or sell to,
and it passes the owner's quality rules (contact details, rating, reviews ...).

Nothing is invented: a need is only reported when the audit or the Maps data shows it.
"""
import re

from apps.leads import dedupe
from apps.leads import discovery as disc
from apps.leads import gap_finder
from apps.leads.models import Lead

AGENCY_RE = re.compile(
    r'\b(agency|agencies|marketing|advertis\w*|seo|web\s*(design|develop)\w*|website\s*(design|develop)\w*|software\s*(house|company|develop)\w*|'
    r'app\s*develop\w*|digital|it\s*(company|service|solution|consult)\w*|branding|graphic\s*design\w*|design\s*studio|creative|media\s*house|'
    r'consultan\w*|technolog\w*|solutions)\b', re.I)

# Kinds of businesses that usually run on spreadsheets and would benefit from POS / ERP / CRM / booking software.
SOFTWARE_RE = re.compile(
    r'\b(restaurant|cafe|café|bakery|supermarket|store|shop|mart|pharmacy|clinic|hospital|dental|dentist|school|academy|college|'
    r'wholesale\w*|distribut\w*|manufactur\w*|factory|garment\w*|textile|real estate|property|estate agent|hotel|gym|fitness|salon|'
    r'logistic\w*|courier|transport|garage|workshop|showroom|jewel\w*|boutique|retail\w*)\b', re.I)

INDUSTRY_HINTS = (
    # most specific first; a key is only used when it exists in Lead.INDUSTRY_CHOICES
    ('Advertising', r'advertis|marketing agency|digital marketing|seo|branding'),
    ('IT Company', r'software|web\s*(design|develop)|website|app develop|it (company|service|solution)|technolog'),
    ('Pharmacy', r'pharmacy|chemist'),
    ('Medical Lab', r'laborator|diagnostic'),
    ('Hospital', r'hospital'),
    ('Veterinary', r'veterinar|\bvet\b'),
    ('School', r'school|academy|kindergarten'),
    ('University', r'university|college|institute'),
    ('Beauty Salon', r'beauty|salon|spa\b|hair'),
    ('Bakery', r'bakery|sweets|pastry'),
    ('Supermarket', r'supermarket|grocery|mart\b'),
    ('Jewelry', r'jewel|watch'),
    ('Fashion', r'clothing|fashion|boutique|garment store|tailor'),
    ('Electronics', r'electronics|mobile shop|computer'),
    ('Furniture', r'furniture|home decor'),
    ('Architecture', r'architect|interior design'),
    ('Construction', r'construction|contractor'),
    ('Travel Agency', r'travel agen|tours'),
    ('Logistics', r'logistic|courier|cargo|freight'),
    ('Restaurant', r'restaurant|cafe|caf\u00e9|food|pizza|burger|biryani|kitchen|dhaba|catering'),
    ('Dental', r'dental|dentist|orthodont'),
    ('Healthcare', r'clinic|doctor|medical|physio|health'),
    ('Fitness', r'gym|fitness|yoga|crossfit|sports club'),
    ('Real Estate', r'real estate|property|estate agent|housing'),
    ('E-Commerce', r'store|shop|retail'),
    ('Legal', r'lawyer|law firm|attorney|advocate|legal'),
    ('Hospitality', r'hotel|resort|guest house|motel|hostel'),
    ('Automotive', r'\bcar\b|auto|garage|tyre|tire|motor|mechanic|showroom'),
    ('Home Services', r'plumb|electric|repair|cleaning|\bac\b|air condition|pest|carpent|painter|maintenance'),
    ('Manufacturing', r'factory|manufactur|industr|mill|textile'),
)

# Google review count -> rough "how established is it" score (an estimate, not revenue)
SIZE_STEPS = ((1000, 90), (500, 80), (200, 70), (100, 60), (50, 48), (20, 35), (10, 25), (5, 15), (1, 8))


def is_agency(place):
    text = f"{place.get('category', '')} {place.get('name', '')}"
    return bool(AGENCY_RE.search(text))


def needs_software(place):
    return bool(SOFTWARE_RE.search(place.get('category', '') or '')) and not is_agency(place)


def size_from_reviews(reviews, rating):
    """0-100 estimate of how active / established a business is, from its public Google reviews."""
    reasons = []
    score = 0
    for threshold, pts in SIZE_STEPS:
        if reviews >= threshold:
            score = pts
            reasons.append(f'{reviews} Google reviews')
            break
    if rating and rating >= 4.2 and reviews >= 5:
        score = min(100, score + 5)
        reasons.append(f'{rating:.1f} star rating')
    return score, reasons


def guess_industry(place, fallback='Other'):
    valid = dict(Lead.INDUSTRY_CHOICES)
    text = f"{place.get('category', '')} {place.get('name', '')}".lower()
    for key, pattern in INDUSTRY_HINTS:
        if key in valid and re.search(pattern, text):
            return key
    return fallback if fallback in valid else 'Other'


def digits_tail(phone, n=9):
    d = re.sub(r'\D', '', phone or '')
    return d[-n:] if len(d) >= 7 else ''


def norm_name(name):
    return re.sub(r'[^a-z0-9]+', ' ', (name or '').lower()).strip()


def city_from_address(address, fallback=''):
    """Best-effort city: the last comma part that is not a country / postcode."""
    parts = [p.strip() for p in (address or '').split(',') if p.strip()]
    for p in reversed(parts[:-1] if len(parts) > 1 else parts):
        cleaned = re.sub(r'\d+', '', p).strip()
        if cleaned and len(cleaned) > 2:
            return cleaned[:100]
    return fallback


class ExistingIndex:
    """What the workspace already has, so the same business is never saved twice (rules live in leads/dedupe.py)."""

    def __init__(self, workspace):
        self._index = dedupe.WorkspaceIndex(workspace)

    def add(self, ext='', site='', phone='', name='', city=''):
        self._index.add(ext, site, phone, name, city)

    def reason(self, place, city=''):
        """'' when the place is new, else why it counts as already known (source_id / domain / phone / possible_name)."""
        return self._index.check(f"gmaps:{place['place_key']}", place.get('website') or '', place.get('phone') or '',
                                 place.get('name') or '', city)

    def has(self, place, city=''):
        return bool(self.reason(place, city))


def evaluate(place, agent, index, auditor=None, emailer=None):
    """Judge one place. Returns a dict:
        ok (bool), reason (why it was skipped), duplicate (bool), audit, size, size_reasons, services, email, agency (bool), score
    `auditor(url)` and `emailer(url)` can be replaced in tests.
    """
    auditor = auditor or (lambda url: gap_finder.audit_presence(url, source='the Google Maps listing'))
    emailer = emailer or find_email
    out = {'ok': False, 'reason': '', 'duplicate': False, 'audit': None, 'size': 0, 'size_reasons': [],
           'services': [], 'email': '', 'agency': False, 'score': 0, 'city': ''}

    city = city_from_address(place.get('address'), '')
    out['city'] = city

    if place.get('temp_closed'):
        out['reason'] = 'temporarily closed'
        return out
    if index.has(place, city):
        out['duplicate'] = True
        out['reason'] = 'already in your leads'
        return out

    agency = is_agency(place)
    out['agency'] = agency
    mode = agent.mode
    if mode == 'AGENCIES' and not agency:
        out['reason'] = 'not an agency'
        return out
    if mode == 'NEEDS' and agency:
        out['reason'] = 'is an agency (use the Agencies mode for these)'
        return out

    rating = place.get('rating')
    reviews = place.get('reviews') or 0
    min_rating = float(agent.min_rating or 0)
    if min_rating and (rating is None or rating < min_rating):
        out['reason'] = f'rating below {min_rating}'
        return out
    if agent.min_reviews and reviews < agent.min_reviews:
        out['reason'] = f'fewer than {agent.min_reviews} reviews'
        return out
    if agent.require_contact and not place.get('phone'):
        # an email may still be found on the website, so only reject when there is no website either
        if not place.get('website'):
            out['reason'] = 'no phone and no website to find an email'
            return out

    # No website AND no other detail read from the listing = the page was probably not read properly.
    # Unknown must not be reported as "no website".
    if not (place.get('website') or '') and not (place.get('address') or place.get('phone') or place.get('category')):
        out['reason'] = 'listing details could not be read (website status unknown)'
        return out

    size, size_reasons = size_from_reviews(reviews, rating)
    out['size'], out['size_reasons'] = size, size_reasons

    website = place.get('website') or ''
    audit = auditor(website)
    out['audit'] = audit
    services = list(audit['services'])

    if agency:
        # An agency is a prospect for partnership / white-label work, whatever its own site looks like.
        out['services'] = []
        out['score'] = min(100, round(40 + size * 0.4 + (10 if website else 0)))
    else:
        if audit['kind'] == 'skipped':
            out['reason'] = 'website could not be checked'
            return out
        if audit['gap'] < agent.min_gap:
            out['reason'] = f"website looks fine (gap {audit['gap']} < {agent.min_gap})"
            return out
        if needs_software(place) and reviews >= 10 and 'software' not in services:
            services.append('software')
        out['services'] = services
        out['score'] = gap_finder.combined_score(audit['gap'], size)

    if audit['kind'] == 'site' and website:
        try:
            out['email'] = emailer(website) or ''
        except Exception:
            out['email'] = ''
    if agent.require_contact and not (place.get('phone') or out['email']):
        out['reason'] = 'no phone or email found'
        return out

    out['ok'] = True
    return out


def find_email(url):
    """Visit the business website and read a contact email from it (same logic as Discover Leads)."""
    target = url if url.lower().startswith(('http://', 'https://')) else 'https://' + url
    info = disc.check_website(target)
    if not info.get('html'):
        return ''
    return disc.find_contact_email(info['final_url'], info['html'])


def report_for(place, ev):
    """The plain-language report shown on the lead page."""
    lines = []
    if ev['agency']:
        lines.append('Agency prospect - a partnership / white-label / outsourcing opportunity, not a client who needs a website.')
    else:
        lines.append(gap_finder.report_text(ev['audit'], ev['size_reasons'], ev['size']))
        if 'software' in ev['services']:
            lines.append('Likely needs POS / ERP / management software (typical for this kind of business).')
    bits = []
    if place.get('category'):
        bits.append(place['category'])
    if place.get('rating'):
        bits.append(f"{place['rating']:.1f} stars ({place.get('reviews', 0)} reviews)")
    if bits:
        lines.append('Google Maps: ' + ' - '.join(bits))
    if place.get('address'):
        lines.append('Address: ' + place['address'])
    if place.get('maps_url'):
        lines.append('Maps: ' + place['maps_url'])
    return '\n'.join(lines)
