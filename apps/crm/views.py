from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.http import JsonResponse
from django.contrib import messages
from apps.leads.models import Lead
from .models import CRMActivity, FollowUp

# (status, title, hex colour, hint) - the order is the order of the board
KANBAN_STAGES = [
    ('NEW', 'New leads', '#64748b', 'Found, not contacted yet'),
    ('CONTACTED', 'Contacted', '#3b82f6', 'First email / message went out'),
    ('REPLIED', 'Replied', '#06b6d4', 'They wrote back - read it today'),
    ('INTERESTED', 'Interested', '#f59e0b', 'Wants to know more - send a proposal'),
    ('PROPOSAL', 'Proposal', '#a855f7', 'Quote prepared or sent, waiting for a decision'),
    ('WON', 'Deals won', '#10b981', 'They are your client'),
    ('LOST', 'Lost / not now', '#f43f5e', 'Said no - keep for later'),
]
KANBAN_CARD_LIMIT = 60


@login_required
def kanban_view(request):
    leads = Lead.objects.filter(workspace__owner=request.user)
    q = (request.GET.get('q') or '').strip()
    if q:
        leads = leads.filter(business_name__icontains=q)
    board = []
    total = 0
    for key, title, colour, hint in KANBAN_STAGES:
        qs = leads.filter(status=key).order_by('-opportunity_score', '-id')
        count = qs.count()
        total += count
        board.append({
            'key': key, 'title': title, 'colour': colour, 'hint': hint,
            'count': count, 'cards': list(qs[:KANBAN_CARD_LIMIT]),
            'hidden': max(0, count - KANBAN_CARD_LIMIT),
        })
    return render(request, 'crm/kanban.html', {'board': board, 'total': total, 'q': q})


@login_required
@require_POST
def update_stage_view(request, lead_id):
    lead = get_object_or_404(Lead, id=lead_id, workspace__owner=request.user)
    new_status = request.POST.get('status')

    valid_statuses = [choice[0] for choice in Lead.STATUS_CHOICES]
    if new_status in valid_statuses:
        old_status = lead.get_status_display()
        lead.status = new_status
        lead.save(update_fields=['status'])

        # Log activity
        CRMActivity.objects.create(
            lead=lead,
            user=request.user,
            activity_type='STATUS_CHANGE',
            description=f"Moved stage from {old_status} to {lead.get_status_display()}"
        )

        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('format') == 'json':
            return JsonResponse({'success': True, 'lead_id': lead.id, 'status': new_status})

        messages.success(request, f"{lead.business_name} moved to {lead.get_status_display()}!")
    
    # Redirect back to where it came from
    referrer = request.META.get('HTTP_REFERER', '')
    if 'kanban' in referrer:
        return redirect('crm:kanban')
    return redirect('leads:detail', pk=lead.id)


@login_required
def add_note_view(request, lead_id):
    lead = get_object_or_404(Lead, id=lead_id, workspace__owner=request.user)
    if request.method == 'POST':
        note_text = request.POST.get('note', '').strip()
        if note_text:
            CRMActivity.objects.create(
                lead=lead,
                user=request.user,
                activity_type='NOTE',
                description=note_text
            )
            messages.success(request, "Note added to lead timeline.")
    return redirect('leads:detail', pk=lead.id)


@login_required
def add_followup_view(request, lead_id):
    lead = get_object_or_404(Lead, id=lead_id, workspace__owner=request.user)
    if request.method == 'POST':
        date_str = request.POST.get('scheduled_date')
        notes = request.POST.get('notes', '').strip()
        if date_str:
            FollowUp.objects.create(
                lead=lead,
                scheduled_date=date_str,
                notes=notes or "Follow-up discussion"
            )
            messages.success(request, f"Follow-up scheduled for {date_str}!")
    return redirect('leads:detail', pk=lead.id)


@login_required
def complete_followup_view(request, followup_id):
    followup = get_object_or_404(FollowUp, id=followup_id, lead__workspace__owner=request.user)
    followup.mark_as_completed()
    messages.success(request, f"Follow-up for {followup.lead.business_name} marked as complete!")
    return redirect('leads:detail', pk=followup.lead.id)
