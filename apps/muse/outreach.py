"""Outreach Generator for Muse AI Leads.
Builds personalized consultative drafts (Email, LinkedIn InMail/DM, and Business Inquiry)
tailored directly to the lead's exact post text, service category, and platform.
Supports saving as AIPitch in apps.ai_engine, manual review, editing, and approval.
"""
from apps.muse.models import MuseDiscoveredLead


def generate_outreach_templates(lead: MuseDiscoveredLead) -> dict:
    """Returns a dictionary containing personalized email, LinkedIn message, and inquiry drafts."""
    author = lead.author_name or 'there'
    service = lead.service_category or 'software development'
    req_snippet = lead.requirement_text.splitlines()[0] if lead.requirement_text else ''
    platform = lead.platform

    # 1. Consultative Email Draft
    email_subject = f"Re: Your {service} requirement on {platform}"
    email_body = (
        f"Hi {author},\n\n"
        f"I saw your recent post on {platform} regarding: \"{req_snippet[:100]}...\"\n\n"
        f"At Avexia Digital, we build custom solutions tailored for this exact need. "
        f"Our team specializes in {service}, with an emphasis on reliable architecture, fast turnaround, "
        "and direct communication throughout the development cycle.\n\n"
        "We've worked on similar projects and can share relevant portfolio examples and an estimated scope.\n\n"
        "Would you be open to a brief 10-minute discovery call this week to see if we're a good fit for your timeline?\n\n"
        "Best regards,\n"
        "Shahwaiz\n"
        "Avexia Digital"
    )

    # 2. LinkedIn / Social DM Draft
    linkedin_msg = (
        f"Hi {author}, came across your post on {platform} looking for {service}. "
        f"Our team specializes in {service} and has built similar workflows. "
        "Would love to connect and share a few case studies if you're still exploring options!"
    )

    # 3. Direct Business Inquiry / Contact Form Draft
    inquiry_msg = (
        f"Hello {author},\n\n"
        f"Regarding your project post on {platform} ({service}):\n"
        "We have reviewed your project requirements and would be delighted to provide a proposal, "
        "timeline breakdown, and budget estimate for your review.\n\n"
        "Please let us know the best email or phone number to send over our capabilities brief."
    )

    return {
        'subject': email_subject,
        'email_body': email_body,
        'linkedin_message': linkedin_msg,
        'inquiry_message': inquiry_msg,
    }


def save_as_ai_pitch(lead: MuseDiscoveredLead, subject: str, body: str) -> any:
    """If the discovered lead is linked to an existing Lead, save this outreach draft as an AIPitch."""
    if not lead.saved_lead:
        return None
    try:
        from apps.ai_engine.models import AIPitch
        pitch = AIPitch.objects.create(
            lead=lead.saved_lead,
            subject=subject,
            email_body=body,
            detected_opportunities_summary=lead.ai_summary or f"Discovered on {lead.platform} - {lead.service_category}",
            status='DRAFT',
        )
        return pitch
    except Exception:
        return None
