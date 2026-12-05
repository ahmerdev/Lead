"""Fills {{placeholders}} in sequence emails for one lead."""
import re

from apps.ai_engine.catalog import service_label, service_pitch
from apps.ai_engine.models import LeadInsight

PLACEHOLDER_RE = re.compile(r'\{\{\s*([a-z_]+)\s*\}\}')


def first_name_for(lead):
    insight = LeadInsight.objects.filter(lead=lead).only('contact_name').first()
    name = (insight.contact_name if insight else '').strip()
    return name.split()[0] if name else 'there'


def build_context(lead, sequence, user, unsubscribe_url=''):
    insight = LeadInsight.objects.filter(lead=lead).first()
    top = insight.top_service if insight else None
    service_key = (top['key'] if top else '') or (sequence.service if sequence.service != 'GENERAL' else '')

    business = lead.business_name
    opening = (insight.personal_opening if insight and insight.personal_opening else '').strip() or (
        f"I came across {business} while looking at {lead.industry.lower()} businesses in {lead.city or 'your area'}."
    )
    return {
        'first_name': first_name_for(lead),
        'business_name': business,
        'website': lead.website or 'your website',
        'city': lead.city or 'your city',
        'industry': (lead.industry or 'local').lower(),
        'sender_name': user.full_name or user.username,
        'service': service_label(service_key).lower() if service_key else 'digital services',
        'service_pitch': service_pitch(service_key) if service_key else 'a better digital presence',
        'opening': opening,
        'unsubscribe_link': unsubscribe_url,
    }


def render_text(text, context):
    """Replace known placeholders; unknown ones are left visible so mistakes are easy to spot."""
    def sub(match):
        key = match.group(1)
        return str(context[key]) if key in context else match.group(0)

    out = PLACEHOLDER_RE.sub(sub, text or '')
    out = re.sub(r'[ \t]+\n', '\n', out)
    return re.sub(r'\n{3,}', '\n\n', out).strip()
