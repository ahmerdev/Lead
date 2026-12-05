import json
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import JsonResponse, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.leads.views import get_user_workspace
from apps.muse.models import (
    MuseSearchQuery,
    MuseSearchRun,
    MuseDiscoveredLead,
    MuseIntegrationSettings,
)
from apps.muse.schemas import SERVICE_CATEGORIES, PLATFORM_CHOICES
from apps.muse.runner import spawn_search_run, stop_search_run, mark_stale_runs
from apps.muse.services.muse_service import MuseService
from apps.muse.services.export_service import export_leads_csv, export_leads_excel
from apps.muse.services.discovery_engine import sync_to_main_lead
from apps.muse.outreach import generate_outreach_templates, save_as_ai_pitch


@login_required
def dashboard_view(request):
    """Main Muse AI Lead Finder Dashboard and Configuration Hub."""
    workspace = get_user_workspace(request)
    mark_stale_runs(workspace)

    # Queries and runs
    queries = list(MuseSearchQuery.objects.filter(workspace=workspace).prefetch_related('runs'))
    running_query_ids = set(
        MuseSearchRun.objects.filter(workspace=workspace, status='RUNNING').values_list('query_id', flat=True)
    )
    for q in queries:
        q.is_running = q.id in running_query_ids

    recent_runs = MuseSearchRun.objects.filter(workspace=workspace).select_related('query')[:10]

    # Leads queryset with filters
    leads_qs = MuseDiscoveredLead.objects.filter(workspace=workspace)

    search_q = request.GET.get('q', '').strip()
    if search_q:
        leads_qs = leads_qs.filter(
            Q(author_name__icontains=search_q) |
            Q(requirement_text__icontains=search_q) |
            Q(service_category__icontains=search_q) |
            Q(country__icontains=search_q)
        )

    platform_filter = request.GET.get('platform', '')
    if platform_filter:
        leads_qs = leads_qs.filter(platform=platform_filter)

    category_filter = request.GET.get('category', '')
    if category_filter:
        leads_qs = leads_qs.filter(service_category=category_filter)

    status_filter = request.GET.get('status', '')
    if status_filter:
        leads_qs = leads_qs.filter(status=status_filter)

    min_score_filter = request.GET.get('min_score', '')
    if min_score_filter.isdigit():
        leads_qs = leads_qs.filter(lead_score__gte=int(min_score_filter))

    # Metrics calculation
    total_searches = MuseSearchQuery.objects.filter(workspace=workspace).count()
    active_searches = MuseSearchRun.objects.filter(workspace=workspace, status='RUNNING').count()
    total_discovered = MuseDiscoveredLead.objects.filter(workspace=workspace).count()
    qualified_leads = MuseDiscoveredLead.objects.filter(workspace=workspace, is_qualified=True).count()
    hot_leads = MuseDiscoveredLead.objects.filter(workspace=workspace, is_hot=True).count()
    rejected_leads = MuseDiscoveredLead.objects.filter(workspace=workspace, is_qualified=False).count()

    # Breakdown by platform
    platform_counts = (
        MuseDiscoveredLead.objects.filter(workspace=workspace)
        .values('platform')
        .annotate(count=Count('id'))
        .order_by('-count')
    )

    # Breakdown by service category
    category_counts = (
        MuseDiscoveredLead.objects.filter(workspace=workspace)
        .values('service_category')
        .annotate(count=Count('id'))
        .order_by('-count')
    )

    # Pagination for discovered leads
    paginator = Paginator(leads_qs, 15)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    # Integration status check
    muse_svc = MuseService(workspace)
    integration_status = muse_svc.get_integration_status()

    context = {
        'queries': queries,
        'recent_runs': recent_runs,
        'leads': page_obj,
        'total_searches': total_searches,
        'active_searches': active_searches,
        'total_discovered': total_discovered,
        'qualified_leads': qualified_leads,
        'hot_leads': hot_leads,
        'rejected_leads': rejected_leads,
        'platform_counts': platform_counts,
        'category_counts': category_counts,
        'integration_status': integration_status,
        'available_categories': SERVICE_CATEGORIES,
        'available_platforms': PLATFORM_CHOICES,
        'search_q': search_q,
        'platform_filter': platform_filter,
        'category_filter': category_filter,
        'status_filter': status_filter,
        'min_score_filter': min_score_filter,
    }
    return render(request, 'muse/dashboard.html', context)


@login_required
@require_POST
def search_create_view(request):
    """Create a new research search query and optionally trigger search immediately."""
    workspace = get_user_workspace(request)
    p = request.POST

    name = p.get('name', '').strip() or 'Custom Lead Search'
    custom_prompt = p.get('custom_prompt', '').strip()

    categories = p.getlist('service_categories')
    if not categories:
        categories = ['Software Development', 'Website Development']

    platforms = p.getlist('platforms')
    if not platforms:
        platforms = ['Reddit', 'Google']

    target_locations = p.get('target_locations', '').strip() or 'Worldwide'
    target_industries = p.get('target_industries', '').strip() or 'Any'
    date_range = p.get('date_range', '30d')
    frequency = p.get('frequency', 'MANUAL')
    max_results = max(1, min(100, int(p.get('max_results', 15) or 15)))
    min_score = max(0, min(100, int(p.get('min_score', 50) or 50)))

    query = MuseSearchQuery.objects.create(
        workspace=workspace,
        name=name,
        custom_prompt=custom_prompt,
        service_categories=categories,
        platforms=platforms,
        target_locations=target_locations,
        target_industries=target_industries,
        date_range=date_range,
        frequency=frequency,
        max_results=max_results,
        min_score=min_score,
        is_active=True,
    )

    if p.get('start_now') == '1':
        run, err = spawn_search_run(query)
        if err:
            messages.error(request, f"Search created, but could not start run: {err}")
        else:
            messages.success(request, f"Search '{query.name}' started! The background research job is running.")
            return redirect('muse:run_detail', pk=run.pk)
    else:
        messages.success(request, f"Search configuration '{query.name}' saved successfully.")

    return redirect('muse:dashboard')


@login_required
@require_POST
def query_action_view(request, pk):
    """Run, cancel, or delete a search query."""
    workspace = get_user_workspace(request)
    query = get_object_or_404(MuseSearchQuery, id=pk, workspace=workspace)
    action = request.POST.get('action')

    if action == 'run':
        run, err = spawn_search_run(query)
        if err:
            messages.error(request, err)
        else:
            messages.success(request, f"Search '{query.name}' launched in background.")
            return redirect('muse:run_detail', pk=run.pk)
    elif action == 'stop':
        active = query.runs.filter(status='RUNNING').first()
        if active:
            stop_search_run(active.id)
            messages.info(request, f"Search '{query.name}' stopped.")
        else:
            messages.info(request, "No active run was executing.")
    elif action == 'delete':
        query.delete()
        messages.success(request, f"Search configuration '{query.name}' deleted.")

    return redirect('muse:dashboard')


@login_required
def run_detail_view(request, pk):
    """Inspect progress, logs, and results of a specific search run."""
    workspace = get_user_workspace(request)
    run = get_object_or_404(MuseSearchRun.objects.select_related('query'), id=pk, workspace=workspace)
    mark_stale_runs(workspace)
    run.refresh_from_db()

    discovered_leads = run.discovered_leads.all()

    context = {
        'run': run,
        'leads': discovered_leads,
        'is_active': run.status == 'RUNNING',
    }
    return render(request, 'muse/run_detail.html', context)


@login_required
def run_status_api(request, pk):
    """API endpoint providing real-time progress, log polling, and cancellation status."""
    workspace = get_user_workspace(request)
    run = get_object_or_404(MuseSearchRun, id=pk, workspace=workspace)
    mark_stale_runs(workspace)
    run.refresh_from_db()

    return JsonResponse({
        'status': run.status,
        'total_discovered': run.total_discovered,
        'qualified_count': run.qualified_count,
        'hot_leads_count': run.hot_leads_count,
        'rejected_count': run.rejected_count,
        'duration_seconds': run.duration_seconds,
        'logs': run.logs,
        'error_message': run.error_message,
    })


@login_required
@require_POST
def lead_action_view(request, pk):
    """Manual review, stage update, or synchronization with the main Leads directory."""
    workspace = get_user_workspace(request)
    lead = get_object_or_404(MuseDiscoveredLead, id=pk, workspace=workspace)
    action = request.POST.get('action')

    if action == 'approve':
        lead.review_status = 'APPROVED'
        lead.status = 'QUALIFIED'
        lead.save(update_fields=['review_status', 'status'])

        # Sync to main Leads directory
        if not lead.saved_lead:
            from apps.muse.schemas import DiscoveredPost, QualificationSchema
            post = DiscoveredPost(
                platform=lead.platform,
                external_id=lead.external_post_id,
                url=lead.post_url,
                canonical_url=lead.canonical_url or lead.post_url,
                author_name=lead.author_name,
                requirement_text=lead.requirement_text,
                country=lead.country,
                location=lead.location,
                raw_contact_email=lead.contact_email,
                raw_contact_phone=lead.contact_phone,
                raw_budget=lead.budget_signal,
            )
            qual = QualificationSchema(
                is_genuine_lead=True,
                service_category=lead.service_category,
                project_requirement=lead.project_description or lead.requirement_text[:180],
                buying_intent=lead.buying_intent,
                urgency=lead.urgency,
                lead_score=lead.lead_score,
                qualification_explanation=lead.ai_qualification_reason,
                suggested_approach="Approved from Muse AI Lead Finder.",
                recommended_service=lead.recommended_service or lead.service_category,
                budget_signal=lead.budget_signal,
            )
            main_lead = sync_to_main_lead(workspace, lead, post, qual)
            lead.saved_lead = main_lead
            lead.save(update_fields=['saved_lead'])

        messages.success(request, f"Lead '{lead.display_name}' approved and synced to Leads directory.")

    elif action == 'reject':
        lead.review_status = 'REJECTED'
        lead.status = 'REJECTED'
        lead.save(update_fields=['review_status', 'status'])
        messages.info(request, f"Lead '{lead.display_name}' marked as Rejected.")

    elif action == 'status_change':
        new_status = request.POST.get('status')
        if new_status in dict(MuseDiscoveredLead.STATUS_CHOICES):
            lead.status = new_status
            lead.save(update_fields=['status'])
            messages.success(request, f"Status updated to {new_status}.")

    return redirect(request.META.get('HTTP_REFERER', 'muse:dashboard'))


@login_required
def outreach_modal_view(request, pk):
    """Returns outreach drafts and handles editing/saving of drafts."""
    workspace = get_user_workspace(request)
    lead = get_object_or_404(MuseDiscoveredLead, id=pk, workspace=workspace)

    if request.method == 'POST':
        subject = request.POST.get('subject', '')
        email_body = request.POST.get('email_body', '')
        linkedin_msg = request.POST.get('linkedin_message', '')

        lead.suggested_outreach = email_body
        lead.suggested_outreach_linkedin = linkedin_msg
        lead.save(update_fields=['suggested_outreach', 'suggested_outreach_linkedin'])

        # Save as AIPitch if synced
        if lead.saved_lead:
            save_as_ai_pitch(lead, subject, email_body)
            messages.success(request, "Outreach draft saved as AI Pitch in lead profile!")
        else:
            messages.success(request, "Outreach template updated.")

        return redirect(request.META.get('HTTP_REFERER', 'muse:dashboard'))

    drafts = generate_outreach_templates(lead)
    return render(request, 'muse/_outreach_modal.html', {'lead': lead, 'drafts': drafts})


@login_required
def export_csv_view(request):
    """Export filtered discovered leads to CSV."""
    workspace = get_user_workspace(request)
    leads = _get_filtered_leads(request, workspace)
    return export_leads_csv(leads)


@login_required
def export_excel_view(request):
    """Export filtered discovered leads to Excel (.xlsx)."""
    workspace = get_user_workspace(request)
    leads = _get_filtered_leads(request, workspace)
    return export_leads_excel(leads)


def _get_filtered_leads(request, workspace):
    leads = MuseDiscoveredLead.objects.filter(workspace=workspace)
    platform = request.GET.get('platform')
    if platform:
        leads = leads.filter(platform=platform)
    category = request.GET.get('category')
    if category:
        leads = leads.filter(service_category=category)
    status = request.GET.get('status')
    if status:
        leads = leads.filter(status=status)
    return leads
