"""Where the people in an audience live, and what the usual anti-spam rules there mean for a campaign.

This is practical guidance, NOT legal advice. It never blocks on its own judgement: it asks the owner to confirm.
"""
from collections import Counter

EUROPE = {
    'austria', 'belgium', 'bulgaria', 'croatia', 'cyprus', 'czechia', 'czech republic', 'denmark', 'estonia', 'finland', 'france',
    'germany', 'greece', 'hungary', 'ireland', 'italy', 'latvia', 'lithuania', 'luxembourg', 'malta', 'netherlands', 'poland',
    'portugal', 'romania', 'slovakia', 'slovenia', 'spain', 'sweden', 'iceland', 'liechtenstein', 'norway', 'switzerland',
    'united kingdom', 'uk', 'great britain', 'england', 'scotland', 'wales', 'northern ireland',
}
ANZ = {'australia', 'new zealand'}
CANADA = {'canada'}
USA = {'united states', 'united states of america', 'usa', 'us', 'u.s.', 'u.s.a.'}

REGIONS = {
    'europe': {
        'label': 'Europe / UK',
        'needs_ack': True,
        'text': 'GDPR / PECR: marketing email to individuals (including sole traders) generally needs their prior consent. Some '
                'countries allow email to a company address on "legitimate interest", but the rules differ by country.',
    },
    'canada': {
        'label': 'Canada',
        'needs_ack': True,
        'text': 'CASL: you need express consent, or implied consent such as a published business address that is relevant '
                'to your offer. Penalties are high.',
    },
    'anz': {
        'label': 'Australia / New Zealand',
        'needs_ack': True,
        'text': 'Spam Act: consent is required. It can be inferred from a business address published in a way that relates '
                'to your offer.',
    },
    'usa': {
        'label': 'United States',
        'needs_ack': False,
        'text': 'CAN-SPAM: no prior consent needed, but you need an honest subject line, your postal address and a working '
                'opt-out that is honoured. LeadRadar adds the address and unsubscribe link for you.',
    },
    'other': {
        'label': 'Other countries',
        'needs_ack': False,
        'text': 'Rules differ by country. Check the local anti-spam and data-protection law before sending.',
    },
    'unknown': {
        'label': 'Country not recorded',
        'needs_ack': True,
        'text': 'Some contacts have no country, so the rules that apply to them cannot be checked. Add a country to those leads '
                'or filter by country.',
    },
}


def region_of(country):
    c = (country or '').strip().lower()
    if not c:
        return 'unknown'
    if c in EUROPE:
        return 'europe'
    if c in CANADA:
        return 'canada'
    if c in ANZ:
        return 'anz'
    if c in USA:
        return 'usa'
    return 'other'


def regional_notes(countries):
    """`countries` = one country string per recipient. Returns a list of dicts, biggest group first."""
    counts = Counter(region_of(c) for c in countries)
    notes = []
    for key, n in counts.most_common():
        info = REGIONS[key]
        notes.append({'key': key, 'label': info['label'], 'count': n, 'text': info['text'], 'needs_ack': info['needs_ack']})
    return notes


def needs_regional_ack(notes):
    return [n for n in notes if n['needs_ack']]
