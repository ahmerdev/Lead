"""Pydantic schemas and dataclasses for Muse AI Lead Finder.
Enforces strict schema validation on all AI analysis and extracted lead data before database storage.
"""
from datetime import datetime
from typing import List, Literal, Optional
from pydantic import BaseModel, Field, field_validator


SERVICE_CATEGORIES = [
    'Software Development',
    'ERP',
    'CRM',
    'POS',
    'HRMS',
    'Website Development',
    'WordPress',
    'Shopify',
    'Graphic Design',
    'UI/UX Design',
    'SEO and Digital Marketing',
]

PLATFORM_CHOICES = ['Google', 'LinkedIn', 'Facebook', 'Instagram', 'Reddit', 'X']

BUYING_INTENT_CHOICES = ['Low', 'Medium', 'High']
URGENCY_CHOICES = ['Low', 'Medium', 'High']


class DiscoveredPost(BaseModel):
    """Raw post or requirement discovered across supported platforms."""
    platform: str
    external_id: str
    url: str
    canonical_url: str = ''
    author_name: str = ''
    requirement_text: str
    published_date: Optional[datetime] = None
    country: str = ''
    location: str = ''
    raw_contact_email: str = ''
    raw_contact_phone: str = ''
    service_hint: str = ''
    raw_budget: str = ''  # Never invent! Only if explicitly in text


class QualificationSchema(BaseModel):
    """Structured AI qualification result validated before persisting."""
    is_genuine_lead: bool = Field(..., description="Whether this is an active client looking for services")
    service_category: str = Field(..., description="Specific matched service category")
    project_requirement: str = Field(..., description="Concise statement of what client needs")
    buying_intent: Literal['Low', 'Medium', 'High'] = Field(..., description="Level of commercial intent")
    urgency: Literal['Low', 'Medium', 'High'] = Field(..., description="Urgency of need")
    lead_score: int = Field(..., ge=0, le=100, description="Deterministic/AI score between 0 and 100")
    qualification_explanation: str = Field(..., description="Detailed rationale for this score and rating")
    suggested_approach: str = Field(..., description="Recommended consultative sales approach")
    recommended_service: str = Field(..., description="Specific service package to propose")
    budget_signal: str = Field(default='', description="Explicitly mentioned budget figures or ranges (empty if not specified)")
    suggested_outreach_email: str = Field(default='', description="Personalized consultative email draft")
    suggested_outreach_linkedin: str = Field(default='', description="Personalized concise LinkedIn/DM message draft")
    suggested_inquiry_message: str = Field(default='', description="Personalized web contact form message draft")

    @field_validator('lead_score')
    @classmethod
    def clamp_score(cls, v: int) -> int:
        return max(0, min(100, int(v)))


class ResearchInstruction(BaseModel):
    """Task specification passed to Muse AI or Search Orchestrator."""
    query_name: str
    custom_prompt: str
    target_services: List[str]
    target_platforms: List[str]
    target_locations: str = 'Worldwide'
    target_industries: str = 'Any'
    date_range: str = '30d'
    max_results: int = 15
    min_score: int = 50
