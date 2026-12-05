"""One place that decides "is this business already in the workspace?".

A business is identified by hard identifiers, never by a similar-looking name:

  1. source record id   (e.g. "node/123", "gmaps:<key>")           -> same business
  2. website domain     (www./scheme/path/port ignored)             -> same business
  3. phone number       (last 9 digits)                             -> same business
  4. exact name + city  when the candidate has no website and no phone to compare
                        (a source id alone cannot match a record from another source)
                                                                  -> "possible duplicate": reported, never merged

Social / map / link-in-bio addresses are not business websites, so they are never used as an identity.
"""
import re
from urllib.parse import urlparse

from .models import Lead

NON_BUSINESS_HOSTS = (
    'facebook.com', 'fb.com', 'instagram.com', 'twitter.com', 'x.com', 'linkedin.com', 'youtube.com', 'tiktok.com',
    'linktr.ee', 'wa.me', 'whatsapp.com', 'google.com', 'goo.gl', 'maps.app', 'g.page', 'business.site',
)


def normalize_domain(url):
    """'https://www.Acme.com:443/menu?x=1' -> 'acme.com'. Returns '' for empty input or a social / map address."""
    raw = (url or '').strip().lower()
    if not raw:
        return ''
    if '//' not in raw:
        raw = '//' + raw
    host = (urlparse(raw).hostname or '').strip('.')
    if host.startswith('www.'):
        host = host[4:]
    if '.' not in host or ' ' in host:
        return ''
    if any(host == h or host.endswith('.' + h) for h in NON_BUSINESS_HOSTS):
        return ''
    return host[:255]


def normalize_phone(phone):
    """Last 9 digits of the number ('' when there are fewer than 7 digits, i.e. not a real number)."""
    digits = re.sub(r'\D', '', phone or '')
    return digits[-9:] if len(digits) >= 7 else ''


def normalize_name(name):
    return re.sub(r'[^a-z0-9]+', ' ', (name or '').lower()).strip()


def find_existing(workspace, external_id='', website='', phone='', name='', city=''):
    """Return (lead_or_None, reason). reason is 'source_id', 'domain', 'phone', 'possible_name' or ''.

    'possible_name' means an exact name+city match with no hard identifier on either side: the caller must NOT merge
    or overwrite that lead (it is only a hint that the business may already be saved).
    """
    qs = Lead.objects.filter(workspace=workspace)
    if external_id:
        hit = qs.filter(external_id=external_id).first()
        if hit:
            return hit, 'source_id'
    domain = normalize_domain(website)
    if domain:
        hit = qs.filter(domain_key=domain).first()
        if hit:
            return hit, 'domain'
    key = normalize_phone(phone)
    if key:
        hit = qs.filter(phone_key=key).first()
        if hit:
            return hit, 'phone'
    if name and city and not (domain or key):
        norm = normalize_name(name)
        for hit in qs.filter(business_name__iexact=name.strip(), city__iexact=city.strip())[:5]:
            if normalize_name(hit.business_name) == norm:
                return hit, 'possible_name'
    return None, ''


class WorkspaceIndex:
    """In-memory version of find_existing for loops that check many candidates (same rules, no query per place)."""

    def __init__(self, workspace):
        self.ext, self.domains, self.phones, self.names = set(), set(), set(), set()
        rows = Lead.objects.filter(workspace=workspace).values_list(
            'external_id', 'domain_key', 'phone_key', 'business_name', 'city')
        for ext, dom, ph, name, city in rows:
            self.add(ext, dom, ph, name, city, already_normalized=True)

    def add(self, ext='', website='', phone='', name='', city='', already_normalized=False):
        dom = website if already_normalized else normalize_domain(website)
        key = phone if already_normalized else normalize_phone(phone)
        if ext:
            self.ext.add(ext)
        if dom:
            self.domains.add(dom)
        if key:
            self.phones.add(key)
        if name:
            self.names.add((normalize_name(name), (city or '').strip().lower()))

    def check(self, ext='', website='', phone='', name='', city=''):
        """Returns '' (new), or the reason it is a duplicate / possible duplicate (same values as find_existing)."""
        if ext and ext in self.ext:
            return 'source_id'
        dom = normalize_domain(website)
        if dom and dom in self.domains:
            return 'domain'
        key = normalize_phone(phone)
        if key and key in self.phones:
            return 'phone'
        if name and city and not (dom or key) and (normalize_name(name), city.strip().lower()) in self.names:
            return 'possible_name'
        return ''
