from email.utils import parseaddr

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.accounts.services import MailerError, compose_message, get_user_settings
from apps.crm.models import CRMActivity
from apps.ai_engine.catalog import SERVICE_CHOICES
from apps.autoleads.locations import LOCATIONS
from apps.leads.models import Lead
from apps.leads.views import get_user_workspace
from apps.outreach.models import LeadMessage
from .discovery_runner import run_saved_search
from .models import Enrollment, InboundEmail, PendingEmail, SavedSearch, Sequence, SequenceStep
from .replies import check_replies
from .services import (
    approve_draft, create_sequence, enroll_leads, pending_drafts, process_due, reject_draft, send_raw_email, suppress,
)


def _seq_or_404(request, pk):
    return get_object_or_404(Sequence, pk=pk, workspace__owner=request.user)


@login_required
def sequences_view(request):
    workspace = get_user_workspace(request)
    sequences = Sequence.objects.filter(workspace=workspace).annotate(
        step_count=Count('steps', distinct=True),
        enrolled=Count('enrollments', distinct=True),
        active_count=Count('enrollments', filter=Q(enrollments__status='ACTIVE'), distinct=True),
        replied=Count('enrollments', filter=Q(enrollments__status='REPLIED'), distinct=True),
    )
    return render(request, 'automation/sequences.html', {
        'sequences': sequences,
        'service_choices': SERVICE_CHOICES,
        'email_ready': get_user_settings(request.user).smtp_ready,
        'unread_replies': InboundEmail.objects.filter(workspace=workspace).count(),
        'pending_count': pending_drafts(workspace).count(),
    })


@login_required
@require_POST
def sequence_create_view(request):
    workspace = get_user_workspace(request)
    name = request.POST.get('name', '').strip() or 'New sequence'
    service = request.POST.get('service', 'GENERAL')
    if service not in dict(SERVICE_CHOICES):
        service = 'GENERAL'
    seq = create_sequence(workspace, name, service)
    messages.success(request, f"Sequence '{seq.name}' created with 4 starter emails. Edit them, then enrol leads.")
    return redirect('automation:sequence_detail', pk=seq.pk)


@login_required
def sequence_detail_view(request, pk):
    seq = _seq_or_404(request, pk)
    workspace = seq.workspace
    enrollments = seq.enrollments.select_related('lead').order_by('-created_at')[:100]
    counts = {row['status']: row['n'] for row in seq.enrollments.values('status').annotate(n=Count('id'))}
    eligible = (Lead.objects.filter(workspace=workspace).exclude(email='')
                .exclude(enrollments__sequence=seq))
    return render(request, 'automation/sequence_detail.html', {
        'seq': seq,
        'steps': seq.steps.all(),
        'enrollments': enrollments,
        'counts': counts,
        'opted_out_count': counts.get('UNSUBSCRIBED', 0) + counts.get('BOUNCED', 0),
        'eligible_count': eligible.count(),
        'industries': Lead.INDUSTRY_CHOICES,
        'email_ready': get_user_settings(request.user).smtp_ready,
        'approval_choices': Sequence.APPROVAL_CHOICES,
        'pending_count': pending_drafts(workspace).filter(enrollment__sequence=seq).count(),
    })


@login_required
@require_POST
def sequence_settings_view(request, pk):
    seq = _seq_or_404(request, pk)
    name = request.POST.get('name', '').strip()
    if name:
        seq.name = name[:150]
    if request.POST.get('approval') in dict(Sequence.APPROVAL_CHOICES):
        seq.approval = request.POST['approval']
    try:
        seq.daily_limit = max(1, min(500, int(request.POST.get('daily_limit', seq.daily_limit))))
    except ValueError:
        pass
    seq.save()
    messages.success(request, 'Sequence settings saved.')
    return redirect('automation:sequence_detail', pk=seq.pk)


@login_required
@require_POST
def sequence_toggle_view(request, pk):
    seq = _seq_or_404(request, pk)
    seq.is_active = not seq.is_active
    seq.save(update_fields=['is_active'])
    messages.success(request, f"Sequence {'resumed' if seq.is_active else 'paused'}.")
    return redirect('automation:sequence_detail', pk=seq.pk)


@login_required
@require_POST
def step_save_view(request, pk, step_id):
    seq = _seq_or_404(request, pk)
    step = get_object_or_404(SequenceStep, pk=step_id, sequence=seq)
    step.subject = request.POST.get('subject', '').strip()[:255]
    step.body = request.POST.get('body', '').strip()
    try:
        step.delay_days = max(0, min(60, int(request.POST.get('delay_days', step.delay_days))))
    except ValueError:
        pass
    if not step.body:
        messages.error(request, 'A step needs some text.')
    else:
        step.save()
        messages.success(request, f"Step {step.order} saved.")
    return redirect('automation:sequence_detail', pk=seq.pk)


@login_required
@require_POST
def step_add_view(request, pk):
    seq = _seq_or_404(request, pk)
    last = seq.steps.order_by('-order').first()
    order = (last.order + 1) if last else 1
    SequenceStep.objects.create(
        sequence=seq, order=order, delay_days=4,
        body="Hi {{first_name}},\n\n\n\nRegards,\n{{sender_name}}",
    )
    messages.success(request, f"Step {order} added. Write your message and save it.")
    return redirect('automation:sequence_detail', pk=seq.pk)


@login_required
@require_POST
def step_delete_view(request, pk, step_id):
    seq = _seq_or_404(request, pk)
    step = get_object_or_404(SequenceStep, pk=step_id, sequence=seq)
    step.delete()
    for new_order, remaining in enumerate(seq.steps.order_by('order'), start=1):
        if remaining.order != new_order:
            remaining.order = new_order
            remaining.save(update_fields=['order'])
    messages.success(request, 'Step deleted.')
    return redirect('automation:sequence_detail', pk=seq.pk)


@login_required
@require_POST
def enroll_view(request, pk):
    seq = _seq_or_404(request, pk)
    leads = Lead.objects.filter(workspace=seq.workspace).exclude(email='').exclude(enrollments__sequence=seq)

    status = request.POST.get('status', 'NEW')
    if status:
        leads = leads.filter(status=status)
    industry = request.POST.get('industry', '')
    if industry:
        leads = leads.filter(industry=industry)
    try:
        min_score = int(request.POST.get('min_score') or 0)
    except ValueError:
        min_score = 0
    if min_score:
        leads = leads.filter(opportunity_score__gte=min_score)
    if request.POST.get('live_only'):
        leads = leads.filter(is_website_live=True)
    if request.POST.get('named_email_only'):
        leads = leads.exclude(insight__is_generic_email=True)
    if request.POST.get('service_fit_only') and seq.service != 'GENERAL':
        leads = [l for l in leads.select_related('insight')
                 if getattr(getattr(l, 'insight', None), 'fit_services', None)
                 and l.insight.fit_services[0].get('key') == seq.service]
    else:
        try:
            limit = max(1, min(200, int(request.POST.get('limit') or 25)))
        except ValueError:
            limit = 25
        leads = leads.order_by('-opportunity_score')[:limit]

    result = enroll_leads(seq, leads)
    messages.success(
        request,
        f"Enrolled {result['enrolled']} leads"
        + (f" ({result['skipped_suppressed']} skipped: unsubscribed)" if result['skipped_suppressed'] else '')
        + '. They start sending in the next automation run.')
    return redirect('automation:sequence_detail', pk=seq.pk)


@login_required
@require_POST
def enrollment_action_view(request, pk, enrollment_id):
    seq = _seq_or_404(request, pk)
    enrollment = get_object_or_404(Enrollment, pk=enrollment_id, sequence=seq)
    action = request.POST.get('action')
    if action == 'pause' and enrollment.status == 'ACTIVE':
        enrollment.status = 'PAUSED'
        enrollment.save(update_fields=['status'])
    elif action == 'resume' and enrollment.status == 'PAUSED':
        enrollment.status = 'ACTIVE'
        enrollment.failures = 0
        enrollment.next_send_at = timezone.now()
        enrollment.save(update_fields=['status', 'failures', 'next_send_at'])
    elif action == 'stop' and enrollment.status in ('ACTIVE', 'PAUSED'):
        enrollment.status = 'STOPPED'
        enrollment.next_send_at = None
        enrollment.save(update_fields=['status', 'next_send_at'])
    return redirect('automation:sequence_detail', pk=seq.pk)


@login_required
@require_POST
def send_now_view(request, pk):
    """Manual run: sends up to 5 due emails right now (the scheduled command does the rest)."""
    seq = _seq_or_404(request, pk)
    stats = process_due(workspace=seq.workspace, max_emails=5, ignore_window=True)
    if stats['blocked_users']:
        messages.error(request, 'Email is not set up or your mail provider rejected the login. Check Settings > Email.')
    elif stats['sent'] or stats['failed']:
        messages.success(request, f"Sent {stats['sent']} email(s)" + (f", {stats['failed']} failed (see enrolment errors)." if stats['failed'] else '.'))
    elif stats['drafted']:
        messages.info(request, f"{stats['drafted']} email(s) were written and are waiting for your approval.")
        return redirect('automation:approvals')
    else:
        messages.info(request, 'Nothing is due right now.')
    return redirect('automation:sequence_detail', pk=seq.pk)


@login_required
def replies_view(request):
    workspace = get_user_workspace(request)
    replies = list(InboundEmail.objects.filter(workspace=workspace).select_related('lead')[:100])
    # "Replied" = an email we sent to that lead ("Re: ...") after their reply arrived.
    sent_at = {}
    lead_ids = {r.lead_id for r in replies if r.lead_id}
    if lead_ids:
        for msg in LeadMessage.objects.filter(lead_id__in=lead_ids, channel='EMAIL', direction='OUTBOUND',
                                              subject__istartswith='re:').order_by('created_at'):
            sent_at.setdefault(msg.lead_id, []).append(msg.created_at)
    for r in replies:
        since = r.received_at or r.created_at
        r.replied_at = next((t for t in sent_at.get(r.lead_id, []) if t >= since), None)
    return render(request, 'automation/replies.html', {
        'replies': replies,
        'email_ready': get_user_settings(request.user).smtp_ready,
    })


@login_required
@require_POST
def reply_send_view(request, reply_id):
    """Send your answer to a lead's reply from your own mailbox, in the same email thread.
    The text comes from the box on the Replies page (the AI suggestion, or whatever you edited it to)."""
    reply = get_object_or_404(InboundEmail, pk=reply_id, workspace__owner=request.user)
    body = (request.POST.get('body') or '').strip()
    if reply.classification in ('UNSUBSCRIBE', 'BOUNCE'):
        messages.error(request, 'This address asked to stop (or bounced), so it cannot be emailed again.')
        return redirect('automation:replies')
    if not body:
        messages.error(request, 'Write your reply first.')
        return redirect('automation:replies')
    to_email = parseaddr(reply.from_email)[1] or (reply.lead.email.strip() if reply.lead_id else '')
    if not to_email:
        messages.error(request, 'No email address was found for this reply.')
        return redirect('automation:replies')

    subject = (reply.subject or '').strip() or 'Your reply'
    if not subject.lower().startswith('re:'):
        subject = f'Re: {subject}'
    subject = subject[:255]
    thread = reply.enrollment.thread_message_id if reply.enrollment_id else ''
    references = ' '.join(part for part in (thread, reply.message_id) if part)
    full_text = compose_message(request.user, body, '')
    try:
        send_raw_email(request.user, to_email, subject, full_text,
                       in_reply_to=reply.message_id, references=references)
    except MailerError as exc:
        messages.error(request, f'The reply was not sent: {exc}')
        return redirect('automation:replies')

    if reply.lead_id:
        LeadMessage.objects.create(
            lead=reply.lead, channel='EMAIL', direction='OUTBOUND', sender=request.user.email,
            recipient=to_email, subject=subject, body=full_text,
        )
        CRMActivity.objects.create(
            lead=reply.lead, user=request.user, activity_type='EMAIL_SENT',
            description=f'Replied to {to_email} from the Replies page',
        )
    messages.success(request, f'Reply sent to {to_email}.')
    return redirect('automation:replies')


@login_required
@require_POST
def check_replies_view(request):
    workspace = get_user_workspace(request)
    stats = check_replies(request.user, workspace=workspace)
    if stats['error']:
        messages.error(request, stats['error'])
    else:
        messages.success(request, f"Checked {stats['checked']} recent emails: {stats['new_replies']} new repl{'y' if stats['new_replies'] == 1 else 'ies'} found.")
    return redirect('automation:replies')


@login_required
@require_POST
def auto_check_replies_view(request):
    """Quiet background check (the page calls this every minute or two): new client replies arrive without pressing anything."""
    if not get_user_settings(request.user).smtp_ready:
        return JsonResponse({'configured': False, 'new_replies': 0})
    key = f'reply-check:{request.user.pk}'
    if not cache.add(key, 1, 75):                      # at most one mailbox check every 75 seconds per user
        return JsonResponse({'configured': True, 'skipped': True, 'new_replies': 0})
    stats = check_replies(request.user, workspace=get_user_workspace(request))
    if stats['error']:
        cache.set(key, 1, 900)                          # a broken mailbox is retried every 15 minutes, not every minute
    return JsonResponse({'configured': True, 'new_replies': stats['new_replies'], 'error': stats['error']})


# ---------------------------------------------------------------------------
# Approval queue
# ---------------------------------------------------------------------------
@login_required
def approvals_view(request):
    workspace = get_user_workspace(request)
    drafts = list(pending_drafts(workspace).select_related('enrollment__lead__insight')[:100])
    return render(request, 'automation/approvals.html', {
        'drafts': drafts,
        'total_pending': pending_drafts(workspace).count(),
        'email_ready': get_user_settings(request.user).smtp_ready,
    })


@login_required
@require_POST
def approval_action_view(request, draft_id):
    draft = get_object_or_404(PendingEmail, pk=draft_id, enrollment__sequence__workspace__owner=request.user)
    action = request.POST.get('action')
    if action == 'approve':
        ok = approve_draft(draft, subject=request.POST.get('subject'), body=request.POST.get('body'))
        messages.success(request, 'Approved. It goes out at the next automatic run (inside your sending hours).' if ok else 'That email was already handled.')
    elif action == 'reject':
        ok = reject_draft(draft)
        messages.info(request, 'Rejected. This lead will not be emailed by the sequence.' if ok else 'That email was already handled.')
    elif action == 'save' and draft.status == 'PENDING':
        subject, body = request.POST.get('subject', '').strip(), request.POST.get('body', '').strip()
        if subject and body:
            draft.subject, draft.body = subject[:255], body
            draft.save(update_fields=['subject', 'body'])
            messages.success(request, 'Draft saved.')
    return redirect('automation:approvals')


@login_required
@require_POST
def approve_all_view(request):
    workspace = get_user_workspace(request)
    count = sum(1 for draft in list(pending_drafts(workspace)) if approve_draft(draft))
    messages.success(request, f"Approved {count} email(s). They go out over the next automatic runs, within your daily limit.")
    return redirect('automation:approvals')


# ---------------------------------------------------------------------------
# Daily searches (auto-discovery)
# ---------------------------------------------------------------------------
@login_required
def searches_view(request):
    workspace = get_user_workspace(request)
    return render(request, 'automation/searches.html', {
        'searches': SavedSearch.objects.filter(workspace=workspace).select_related('sequence'),
        'industries': Lead.INDUSTRY_CHOICES,
        'sequences': Sequence.objects.filter(workspace=workspace),
        'location_data': LOCATIONS,
    })


@login_required
@require_POST
def search_create_view(request):
    workspace = get_user_workspace(request)
    industry = request.POST.get('industry', 'Restaurant')
    if industry not in dict(Lead.INDUSTRY_CHOICES):
        industry = 'Other'
    city = request.POST.get('city', '').strip()[:100] or 'Dubai'
    country = request.POST.get('country', '').strip()[:100] or 'United Arab Emirates'
    try:
        per_run = max(1, min(30, int(request.POST.get('per_run') or 10)))
    except ValueError:
        per_run = 10
    sequence = Sequence.objects.filter(workspace=workspace, pk=request.POST.get('sequence') or 0).first()
    SavedSearch.objects.create(
        workspace=workspace, name=request.POST.get('name', '').strip()[:150] or f"{industry} in {city}",
        industry=industry, city=city, country=country, per_run=per_run, sequence=sequence,
        auto_research=bool(request.POST.get('auto_research')),
    )
    messages.success(request, 'Daily search saved. It runs once a day with the automatic run, or press "Run now".')
    return redirect('automation:searches')


@login_required
@require_POST
def search_action_view(request, search_id):
    search = get_object_or_404(SavedSearch, pk=search_id, workspace__owner=request.user)
    action = request.POST.get('action')
    if action == 'toggle':
        search.is_active = not search.is_active
        search.save(update_fields=['is_active'])
    elif action == 'delete':
        search.delete()
        messages.info(request, 'Search deleted. Leads it already found are kept.')
    elif action == 'run':
        out = run_saved_search(search)
        if out['error']:
            messages.error(request, out['error'])
        else:
            messages.success(request, f"Found {out['found']} new lead(s), researched {out['researched']}, enrolled {out['enrolled']}.")
    return redirect('automation:searches')


# ---------------------------------------------------------------------------
# Public unsubscribe (no login). GET shows a confirm button so mail scanners do not unsubscribe people by accident;
# POST (button or the one-click List-Unsubscribe header) does it.
# ---------------------------------------------------------------------------
@csrf_exempt
def unsubscribe_view(request, token):
    enrollment = get_object_or_404(Enrollment.objects.select_related('lead', 'sequence__workspace'), unsubscribe_token=token)
    done = False
    if request.method == 'POST':
        suppress(enrollment.sequence.workspace, enrollment.lead.email, 'UNSUBSCRIBED')
        Enrollment.objects.filter(lead=enrollment.lead, status__in=('ACTIVE', 'PAUSED')).update(status='UNSUBSCRIBED', next_send_at=None)
        done = True
    owner = enrollment.sequence.workspace.owner
    return render(request, 'automation/unsubscribe.html', {
        'done': done,
        'email': enrollment.lead.email,
        'agency': get_user_settings(owner).display_agency_name,
    })
