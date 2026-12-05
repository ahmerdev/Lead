"""Discovery Engine: Orchestrates Muse AI research and independent platform connectors,
deduplicates results against existing Leads, runs AI qualification with schema validation,
and saves genuine opportunities into both MuseDiscoveredLead and the existing Lead database.
"""
import logging
from datetime import datetime
from typing import Dict, List, Tuple
from django.utils import timezone
from django.db import transaction

from apps.accounts.models import Workspace
from apps.leads.models import Lead
from apps.muse.schemas import DiscoveredPost, ResearchInstruction
from apps.muse.models import MuseSearchQuery, MuseSearchRun, MuseDiscoveredLead
from apps.muse.connectors import get_connector
from apps.muse.services.muse_service import MuseService, MuseNotConfiguredError
from apps.muse.qualify import qualify_lead

log = logging.getLogger(__name__)


def execute_search_job(run_id: int) -> MuseSearchRun:
    """Executes a search run to completion (used by background runner or synchronously in tests)."""
    run = MuseSearchRun.objects.select_related('query', 'workspace').get(id=run_id)
    query = run.query
    workspace = run.workspace

    run.status = 'RUNNING'
    run.add_log(f"Starting research run for query '{query.name}'")
    run.add_log(f"Target Services: {', '.join(query.service_categories or [])}")
    run.add_log(f"Target Platforms: {', '.join(query.platforms or [])}")
    run.save(update_fields=['status'])

    instruction = ResearchInstruction(
        query_name=query.name,
        custom_prompt=query.custom_prompt,
        target_services=query.service_categories or ['Software Development', 'Website Development'],
        target_platforms=query.platforms or ['Reddit', 'Google'],
        target_locations=query.target_locations or 'Worldwide',
        target_industries=query.target_industries or 'Any',
        date_range=query.date_range or '30d',
        max_results=query.max_results or 15,
        min_score=query.min_score or 50,
    )

    discovered_posts: List[DiscoveredPost] = []
    platform_breakdown = {}
    category_breakdown = {}

    # 1. Investigate and attempt Muse integration
    muse_svc = MuseService(workspace)
    muse_status = muse_svc.get_integration_status()
    run.add_log(f"Muse Integration Status: {muse_status['mode']} - {muse_status['status']}")

    if muse_status['is_available']:
        try:
            run.add_log("Dispatching multi-source research instruction to Muse AI...")
            muse_posts = muse_svc.execute_research_task(instruction)
            discovered_posts.extend(muse_posts)
            run.add_log(f"Muse AI returned {len(muse_posts)} candidate results.")
        except Exception as exc:
            run.add_log(f"Muse AI research task error: {exc}")
    else:
        run.add_log(f"Notice: {muse_status['message']}")
        run.add_log("Continuing discovery using independent platform adapters.")

    # 2. Query each configured platform connector independently
    target_platforms = query.platforms or ['Reddit', 'Google']
    max_per_platform = max(2, instruction.max_results // max(1, len(target_platforms)))

    for platform in target_platforms:
        # Check if run was cancelled by user
        run.refresh_from_db()
        if run.status == 'CANCELLED':
            run.add_log("Search was stopped by user request.")
            return run

        try:
            connector = get_connector(platform)
            health = connector.check_health()
            run.add_log(f"[{platform}] Health: {health['status']} - {health['message']}")

            if health['available']:
                posts = connector.search(instruction, limit=max_per_platform)
                run.add_log(f"[{platform}] Discovered {len(posts)} potential post(s).")
                discovered_posts.extend(posts)
            else:
                run.add_log(f"[{platform}] Skipped due to unavailable credentials or connection.")
        except Exception as exc:
            run.add_log(f"[{platform}] Connector failed: {exc}")
            log.warning(f"Error in connector {platform}: {exc}")

    run.total_discovered = len(discovered_posts)
    run.save(update_fields=['total_discovered'])
    run.add_log(f"Total raw candidates discovered across all sources: {len(discovered_posts)}")

    # 3. Deduplicate, qualify, and persist leads
    qualified_count = 0
    hot_count = 0
    rejected_count = 0

    existing_external_ids = set(
        MuseDiscoveredLead.objects.filter(workspace=workspace).values_list('external_post_id', flat=True)
    )
    existing_lead_ext_ids = set(
        Lead.objects.filter(workspace=workspace).exclude(external_id='').values_list('external_id', flat=True)
    )

    for post in discovered_posts:
        # Deduplication check
        if post.external_id in existing_external_ids:
            run.add_log(f"Skipping duplicate discovered lead: {post.external_id}")
            continue

        # AI Qualification with strict schema validation
        user = getattr(workspace, 'owner', None)
        qualification = qualify_lead(post, user=user)

        is_hot = qualification.lead_score >= 70 or qualification.buying_intent == 'High'
        meets_threshold = qualification.lead_score >= query.min_score

        if meets_threshold and qualification.is_genuine_lead:
            qualified_count += 1
            if is_hot:
                hot_count += 1
            status = 'QUALIFIED'
        else:
            rejected_count += 1
            status = 'REJECTED'

        # Record platform & category breakdown
        platform_breakdown[post.platform] = platform_breakdown.get(post.platform, 0) + 1
        category_breakdown[qualification.service_category] = category_breakdown.get(qualification.service_category, 0) + 1

        # Save to MuseDiscoveredLead
        try:
            with transaction.atomic():
                discovered_lead = MuseDiscoveredLead.objects.create(
                    run=run,
                    workspace=workspace,
                    author_name=post.author_name or f"Discovered on {post.platform}",
                    platform=post.platform,
                    post_url=post.url,
                    external_post_id=post.external_id,
                    canonical_url=post.canonical_url or post.url,
                    requirement_text=post.requirement_text,
                    service_category=qualification.service_category,
                    project_description=qualification.project_requirement,
                    country=post.country or 'Worldwide',
                    location=post.location or '',
                    contact_email=post.raw_contact_email,
                    contact_phone=post.raw_contact_phone,
                    post_date=post.published_date,
                    buying_intent=qualification.buying_intent,
                    urgency=qualification.urgency,
                    budget_signal=qualification.budget_signal,
                    ai_summary=qualification.qualification_explanation,
                    ai_qualification_reason=qualification.qualification_explanation,
                    recommended_service=qualification.recommended_service,
                    suggested_outreach=qualification.suggested_outreach_email,
                    suggested_outreach_linkedin=qualification.suggested_outreach_linkedin,
                    suggested_inquiry_message=qualification.suggested_inquiry_message,
                    lead_score=qualification.lead_score,
                    is_qualified=meets_threshold and qualification.is_genuine_lead,
                    is_hot=is_hot,
                    status=status,
                    review_status='APPROVED' if (meets_threshold and qualification.is_genuine_lead) else 'PENDING',
                )

                # 4. Integrate into existing Lead Directory if qualified!
                if meets_threshold and qualification.is_genuine_lead:
                    main_lead = sync_to_main_lead(workspace, discovered_lead, post, qualification)
                    discovered_lead.saved_lead = main_lead
                    discovered_lead.save(update_fields=['saved_lead'])

                existing_external_ids.add(post.external_id)
        except Exception as exc:
            run.add_log(f"Error saving lead ({post.external_id}): {exc}")
            log.warning("Failed to save discovered lead: %s", exc)

    run.qualified_count = qualified_count
    run.hot_leads_count = hot_count
    run.rejected_count = rejected_count
    run.platform_breakdown = platform_breakdown
    run.category_breakdown = category_breakdown
    run.finished_at = timezone.now()
    run.status = 'COMPLETED'
    run.add_log(f"Run completed: {qualified_count} qualified leads ({hot_count} hot leads), {rejected_count} filtered out.")
    run.save()

    return run


def sync_to_main_lead(workspace: Workspace, discovered: MuseDiscoveredLead, post: DiscoveredPost, qual) -> Lead:
    """Save or update into the primary Lead directory without duplicate creation."""
    external_key = f"muse:{discovered.platform.lower()}:{discovered.external_post_id}"

    existing = Lead.objects.filter(workspace=workspace, external_id=external_key).first()
    if existing:
        return existing

    # Industry mapping
    industry_map = {
        'Software Development': 'Other',
        'ERP': 'Manufacturing',
        'CRM': 'E-Commerce',
        'POS': 'Restaurant',
        'HRMS': 'Other',
        'Website Development': 'Other',
        'WordPress': 'E-Commerce',
        'Shopify': 'E-Commerce',
        'Graphic Design': 'Other',
        'UI/UX Design': 'Other',
        'SEO and Digital Marketing': 'Other',
    }
    industry = industry_map.get(qual.service_category, 'Other')

    notes = (
        f"Discovered via Muse AI Lead Finder on {discovered.platform}.\n"
        f"Post URL: {discovered.post_url}\n"
        f"Requirement: {discovered.requirement_text[:300]}\n"
        f"Intent: {qual.buying_intent} | Urgency: {qual.urgency}\n"
        f"AI Qualification: {qual.qualification_explanation}\n"
    )
    if qual.budget_signal:
        notes += f"Stated Budget: {qual.budget_signal}\n"

    lead = Lead.objects.create(
        workspace=workspace,
        business_name=discovered.author_name or f"{discovered.platform} Client",
        website=discovered.post_url,
        email=discovered.contact_email or '',
        phone=discovered.contact_phone or '',
        city=discovered.location[:100] if discovered.location else '',
        country=discovered.country[:100] if discovered.country else 'Worldwide',
        industry=industry,
        opportunity_score=qual.lead_score,
        status='NEW',
        source='MUSE_AI',
        notes=notes,
        external_id=external_key,
    )

    # Log CRM note activity
    try:
        from apps.crm.models import CRMActivity
        CRMActivity.objects.create(
            lead=lead,
            activity_type='NOTE',
            description=f"Discovered via Muse AI research on {discovered.platform} with score {qual.lead_score}/100.",
        )
    except Exception:
        pass

    return lead
