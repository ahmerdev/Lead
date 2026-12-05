"""AI Qualification and Extraction Engine for Muse AI Lead Finder.
Performs structured analysis of raw requirement posts, determines buying intent,
urgency, fit, and assigns a transparent 0-100 score.
Every response is strictly validated against the QualificationSchema before returning.
"""
import json
import logging
import re
from typing import Optional
from apps.muse.schemas import DiscoveredPost, QualificationSchema, SERVICE_CATEGORIES

log = logging.getLogger(__name__)

SERVICE_KEYWORDS = {
    'Software Development': ['software', 'developer', 'python', 'django', 'backend', 'api', 'saas', 'fullstack', 'database', 'app development'],
    'ERP': ['erp', 'odoo', 'sap', 'enterprise resource', 'inventory management', 'inventory system', 'supply chain', 'warehouse system', 'custom erp', 'erp system'],
    'CRM': ['crm', 'customer relationship', 'sales pipeline', 'hubspot', 'salesforce', 'leads tracker'],
    'POS': ['pos', 'point of sale', 'retail billing', 'barcode system', 'cash register software'],
    'HRMS': ['hrms', 'payroll', 'human resources', 'employee attendance', 'hr system'],
    'Website Development': ['website', 'web dev', 'frontend', 'html', 'css', 'react', 'redesign site', 'landing page'],
    'WordPress': ['wordpress', 'woocommerce', 'elementor', 'wp theme', 'wp plugin', 'divi'],
    'Shopify': ['shopify', 'ecommerce', 'e-commerce', 'online store', 'dropshipping', 'shopify theme'],
    'Graphic Design': ['graphic designer', 'logo', 'branding', 'flyer', 'brochure', 'banner', 'illustration', 'photoshop', 'illustrator'],
    'UI/UX Design': ['ui/ux', 'ui designer', 'ux designer', 'figma', 'prototype', 'wireframe', 'user interface', 'user experience'],
    'SEO and Digital Marketing': ['seo', 'search engine optimization', 'google ranking', 'backlinks', 'digital marketing', 'ppc', 'meta ads'],
}

BUYING_INTENT_SIGNALS = {
    'High': [
        'hiring', 'looking for a', 'need someone to', 'paid gig', 'budget:', 'quote', 'contract', 'freelancer needed',
        'ready to start', 'urgently need', 'seeking developer', 'seeking designer', 'looking to build', 'quote me'
    ],
    'Medium': [
        'recommendation for', 'suggestions for', 'who builds', 'anyone know a', 'best agency for', 'pricing for',
        'considering building', 'exploring', 'plan to build'
    ],
    'Low': [
        'how to build', 'learning', 'tutorial', 'free', 'question about', 'feedback on'
    ]
}

URGENCY_SIGNALS = {
    'High': ['urgent', 'asap', 'immediately', 'this week', 'emergency', 'deadline', 'start today'],
    'Medium': ['soon', 'next month', 'in a few weeks', 'upcoming project', 'q1', 'q2', 'q3', 'q4'],
    'Low': ['no rush', 'eventually', 'long term', 'future', 'someday', 'concept']
}


def match_service_category(text: str, default: str = 'Software Development') -> str:
    """Matches text against Avexia Digital's service taxonomy."""
    text_lower = text.lower()
    best_cat = default
    max_matches = 0

    for cat, kws in SERVICE_KEYWORDS.items():
        matches = sum(1 for kw in kws if kw in text_lower)
        # If this category is the hint/target and has matches, give it an intentional boost
        if default and cat.lower() == default.lower() and matches > 0:
            matches += 1.5
        if matches > max_matches:
            max_matches = matches
            best_cat = cat

    return best_cat if max_matches > 0 else default


def qualify_lead(post: DiscoveredPost, user=None) -> QualificationSchema:
    """Analyze a discovered post using LLM (if configured) or transparent deterministic heuristic.
    Strictly validates output with QualificationSchema.
    """
    # 1. Attempt AI analysis via existing project LLM provider (Claude / Gemini)
    ai_result = _try_llm_qualification(post, user)
    if ai_result:
        return ai_result

    # 2. Deterministic heuristic qualification fallback (always works, 100% testable, zero hallucination)
    return _heuristic_qualification(post)


def _try_llm_qualification(post: DiscoveredPost, user) -> Optional[QualificationSchema]:
    """Uses the project's central llm.py service to get structured analysis."""
    try:
        from apps.ai_engine import llm
        if not llm.available_providers(user):
            return None

        prompt = (
            f"Analyze this client requirement from {post.platform}:\n\n"
            f"Title/Author: {post.author_name}\n"
            f"Content: {post.requirement_text}\n"
            f"Explicit Budget (if present): {post.raw_budget}\n\n"
            "Evaluate if this is an authentic prospective client looking for services.\n"
            "Return JSON matching this exact structure:\n"
            "{\n"
            '  "is_genuine_lead": true/false,\n'
            f'  "service_category": one of {json.dumps(SERVICE_CATEGORIES)},\n'
            '  "project_requirement": "concise 1-2 sentence description",\n'
            '  "buying_intent": "Low" | "Medium" | "High",\n'
            '  "urgency": "Low" | "Medium" | "High",\n'
            '  "lead_score": integer 0-100,\n'
            '  "qualification_explanation": "why this lead received this score",\n'
            '  "suggested_approach": "strategic consultative advice",\n'
            '  "recommended_service": "service offering to pitch",\n'
            '  "budget_signal": "state only if mentioned in content, else empty string",\n'
            '  "suggested_outreach_email": "consultative email draft",\n'
            '  "suggested_outreach_linkedin": "concise message for DM",\n'
            '  "suggested_inquiry_message": "professional brief reply"\n'
            "}"
        )

        data, provider = llm.generate_json(
            prompt=prompt,
            system="You are an expert B2B client acquisition researcher. Never fabricate budgets or contacts.",
            user=user,
            max_tokens=1200,
        )

        if data:
            # Validate through Pydantic
            schema = QualificationSchema(**data)
            return schema
    except Exception as exc:
        log.warning("LLM qualification failed or schema invalid: %s", exc)

    return None


def _heuristic_qualification(post: DiscoveredPost) -> QualificationSchema:
    """Deterministic, rule-based qualification scoring (0-100)."""
    text = post.requirement_text or ''
    text_lower = text.lower()

    # 1. Check buying intent
    high_intent = any(sig in text_lower for sig in BUYING_INTENT_SIGNALS['High'])
    med_intent = any(sig in text_lower for sig in BUYING_INTENT_SIGNALS['Medium'])
    low_intent = any(sig in text_lower for sig in BUYING_INTENT_SIGNALS['Low'])

    if high_intent:
        buying_intent = 'High'
        intent_score = 45
    elif med_intent:
        buying_intent = 'Medium'
        intent_score = 25
    elif low_intent:
        buying_intent = 'Low'
        intent_score = 10
    else:
        buying_intent = 'Medium'
        intent_score = 20

    # 2. Check urgency
    if any(sig in text_lower for sig in URGENCY_SIGNALS['High']):
        urgency = 'High'
        urgency_score = 25
    elif any(sig in text_lower for sig in URGENCY_SIGNALS['Medium']):
        urgency = 'Medium'
        urgency_score = 15
    else:
        urgency = 'Low'
        urgency_score = 10

    # 3. Match service
    service = match_service_category(text, post.service_hint or 'Software Development')
    service_score = 15  # Clear service requirement matched

    # 4. Budget presence bonus
    budget = post.raw_budget.strip()
    budget_score = 15 if budget else 0

    # Total Score calculation
    total_score = min(100, max(10, intent_score + urgency_score + service_score + budget_score))

    # Genuine check: If it has at least medium intent and length > 25 characters
    is_genuine = (buying_intent in ('High', 'Medium')) and len(text.strip()) >= 25

    # Short summary of requirement
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    first_line = lines[0] if lines else text[:120]
    project_req = first_line[:180]

    author = post.author_name or 'the client'
    suggested_email = (
        f"Hi {author},\n\n"
        f"I came across your requirement regarding {service} on {post.platform}.\n\n"
        f"At Avexia Digital, we specialize in high-performance {service}. We have delivered similar solutions "
        f"focusing on speed, clean architecture, and rapid deployment.\n\n"
        f"Would you be open to a quick 10-minute chat to discuss your scope and how we can deliver this within your timeline?\n\n"
        "Best regards,\nShahwaiz"
    )

    suggested_dm = (
        f"Hi {author}, saw your post on {post.platform} about {service}. "
        "We've built similar systems and would love to help you deliver it smoothly. Open to connecting?"
    )

    suggested_inquiry = (
        f"Hello! Regarding your {service} requirement posted on {post.platform}: "
        "Our team is ready to review your specifications and provide an estimated timeline and deliverables."
    )

    explanation = (
        f"Classified as {buying_intent} buying intent and {urgency} urgency based on direct requirement language. "
        f"Matched service '{service}' with {f'explicit budget signal {budget}' if budget else 'budget to be qualified'}. "
        f"Overall Opportunity Score: {total_score}/100."
    )

    return QualificationSchema(
        is_genuine_lead=is_genuine,
        service_category=service,
        project_requirement=project_req,
        buying_intent=buying_intent,
        urgency=urgency,
        lead_score=total_score,
        qualification_explanation=explanation,
        suggested_approach=f"Lead with consultative {service} capabilities, portfolio proof, and timeline commitment.",
        recommended_service=service,
        budget_signal=budget,
        suggested_outreach_email=suggested_email,
        suggested_outreach_linkedin=suggested_dm,
        suggested_inquiry_message=suggested_inquiry,
    )
