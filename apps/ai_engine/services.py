from django.conf import settings
from . import llm
from .catalog import service_label, service_pitch
from .models import AIPitch, LeadInsight

# Opportunity titles are written for an internal checklist ("Missing WhatsApp Fast Contact CTA"). Pasting one
# into a sentence gave broken English, so each kind of gap gets a natural phrase for customer-facing text.
_GAP_PHRASES = (
    ('whatsapp', 'a quick way for customers to message you on WhatsApp'),
    ('ordering', 'a way for customers to order directly on your website'),
    ('booking', 'an easy way for customers to book online'),
    ('seo', 'the basic page tags that help people find you on Google'),
    ('ssl', 'a secure (HTTPS) connection, so browsers do not show a "Not Secure" warning'),
    ('https', 'a secure (HTTPS) connection, so browsers do not show a "Not Secure" warning'),
    ('technical', 'a few technical fixes that make the site faster and easier to use'),
    ('mobile', 'a layout that works well on phones'),
)


def _gap_phrase(title):
    t = (title or '').lower()
    for key, phrase in _GAP_PHRASES:
        if key in t:
            return phrase
    return 'a few simple improvements that would help turn visitors into customers'


def _join_phrases(phrases):
    phrases = [p for i, p in enumerate(phrases) if p and p not in phrases[:i]][:2]
    return ' and '.join(phrases)


def generate_ai_outreach_pitch(lead, sender_name="", user=None):
    """
    Generates a tailored outreach email based on the lead's real gaps and AI research.
    Uses Claude (ANTHROPIC_API_KEY) or Gemini when a key exists, with a clean rule-based fallback.
    Pitches are always saved as DRAFT: a human approves before anything is sent.
    """
    opportunities = list(lead.opportunities.all())
    opp_titles = [opp.title for opp in opportunities]
    opp_summary = ", ".join(opp_titles) if opp_titles else "General Digital Optimization"

    insight = LeadInsight.objects.filter(lead=lead).first()
    top = insight.top_service if insight else None
    service_key = top['key'] if top else ''
    opening = insight.personal_opening if insight else ''

    agency_name = ''
    if user is not None:
        from apps.accounts.services import get_user_settings
        user_settings = get_user_settings(user)
        agency_name = user_settings.agency_name
        sender_name = sender_name or user.full_name or user.username

    subject = f"Quick idea for {lead.business_name}"
    email_body = ""

    prompt = f"""Write a short, consultative cold email (under 110 words) from a digital agency to a business.

Business Name: {lead.business_name}
Industry: {lead.industry}
Location: {lead.city}, {lead.country}
Detected gaps:
{chr(10).join('- ' + t for t in opp_titles) if opp_titles else '- no audit data yet'}
Service to offer: {service_label(service_key) if service_key else 'whichever digital service fits the gaps'}{(' (' + service_pitch(service_key) + ')') if service_key else ''}
Why it fits: {top['reason'] if top else 'n/a'}
Real detail to open with (use it, do not invent others): {opening or 'none'}
Sender: {sender_name}{(' from ' + agency_name) if agency_name else ''}

Rules:
1. First line exactly: Subject: <catchy, low-pressure subject, no clickbait>
2. Then a blank line and the email. Friendly, specific, not salesy, no flattery, no fake urgency.
3. Mention at most 1-2 gaps without shaming them. Never claim things you were not told.
4. Offer a free 2-minute example or short call. One soft call to action.
5. Sign off with the sender name only. Do not add an unsubscribe line (it is added automatically).
6. Use the real business name and sender name. Never leave placeholders in square brackets like [business] or [Your Name]."""

    text, _provider = llm.generate_text(
        prompt,
        system="You write honest, concise B2B outreach emails. You never invent facts about the recipient.",
        user=user,
        max_tokens=500,
    )
    if text:
        if "Subject:" in text:
            parts = text.split("Subject:", 1)[1].split("\n", 1)
            subject = parts[0].strip().strip('"') or subject
            email_body = parts[1].strip() if len(parts) > 1 else text
        else:
            email_body = text

    if email_body:
        # Safety net: AI models sometimes leave template placeholders behind.
        import re
        email_body = re.sub(r'\[\s*(?:business(?: name)?|company(?: name)?|client)\s*\]', lead.business_name, email_body, flags=re.I)
        if sender_name:
            email_body = re.sub(r'\[\s*(?:your name|sender(?: name)?|name)\s*\]', sender_name, email_body, flags=re.I)

    if not email_body:
        gaps_text = _join_phrases([_gap_phrase(t) for t in opp_titles]) or 'a simple way for customers to order, book or message you directly'
        offer = f"We help {lead.industry.lower()} businesses with {service_pitch(service_key)}." if service_key else (
            f"We help {lead.industry.lower()} businesses add simple ordering, booking, and WhatsApp lead capture systems without replacing their existing website."
        )
        site = lead.website or lead.business_name
        intro = opening or f"I was looking at your website ({site}) and noticed it may be missing {gaps_text}."
        greeting = f"Hi {lead.business_name} team," if (lead.business_name or '').strip() else "Hi there,"

        email_body = f"""{greeting}

{intro}

{offer}

If this is something you're considering, I'd be happy to share a quick 2-minute example of how it looks in action.

Regards,
{sender_name}{chr(10) + agency_name if agency_name else ''}"""

    return AIPitch.objects.create(
        lead=lead,
        subject=subject,
        email_body=email_body,
        detected_opportunities_summary=opp_summary,
        status='DRAFT'
    )
