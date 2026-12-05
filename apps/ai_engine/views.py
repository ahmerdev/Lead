from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.views.decorators.http import require_POST
from apps.leads.models import Lead
from .models import AIPitch
from .services import generate_ai_outreach_pitch
from .research import research_lead

@login_required
@require_POST
def generate_pitch_view(request, lead_id):
    lead = get_object_or_404(Lead, id=lead_id, workspace__owner=request.user)
    sender = request.user.full_name or request.user.username
    pitch = generate_ai_outreach_pitch(lead, sender_name=sender, user=request.user)
    from apps.crm.models import CRMActivity
    CRMActivity.objects.create(lead=lead, user=request.user, activity_type='NOTE',
                               description=f"AI outreach draft written for {lead.business_name}")

    messages.success(request, f"🚀 Personalized AI Cold Outreach pitch generated for {lead.business_name}!")
    return redirect(reverse('leads:detail', kwargs={'pk': lead.id}) + '?tab=ai')


@login_required
@require_POST
def research_lead_view(request, lead_id):
    """Read the lead's real website, find contacts, and decide which of the 7 services fits."""
    lead = get_object_or_404(Lead, id=lead_id, workspace__owner=request.user)
    insight = research_lead(lead, user=request.user)
    top = insight.top_service
    where = {'anthropic': 'Claude', 'gemini': 'Gemini', 'heuristic': 'built-in rules'}.get(insight.provider, insight.provider)
    messages.success(
        request,
        f"Research done for {lead.business_name} using {where}."
        + (f" Best fit: {top['label']}." if top else "")
    )
    return redirect('leads:detail', pk=lead.id)


@login_required
@require_POST
def approve_pitch_view(request, pitch_id):
    pitch = get_object_or_404(AIPitch, id=pitch_id, lead__workspace__owner=request.user)
    pitch.status = 'APPROVED'
    pitch.save()

    # Update lead status to CONTACTED if it was NEW
    if pitch.lead.status == 'NEW':
        pitch.lead.status = 'CONTACTED'
        pitch.lead.save(update_fields=['status'])

    messages.success(request, f"Pitch approved for {pitch.lead.business_name}!")
    return redirect(reverse('leads:detail', kwargs={'pk': pitch.lead.id}) + '?tab=ai')


@login_required
def ai_pitches_list_view(request):
    pitches = AIPitch.objects.filter(lead__workspace__owner=request.user).select_related('lead').order_by('-created_at')
    return render(request, 'outreach/pitches_list.html', {'pitches': pitches})
