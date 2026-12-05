from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from urllib.parse import quote

from apps.accounts.services import MailerError, base_public_url, get_user_settings
from apps.automation.models import Suppression
from apps.automation.services import suppress
from apps.leads.models import Lead
from apps.portfolio.views import _workspace

from . import services
from .forms import CampaignForm
from .models import CampaignRecipient, EmailCampaign


LAUNCH_BATCH = 25      # emails sent right away when a campaign is launched / when "Send next batch" is pressed


def _own(request, pk):
    return get_object_or_404(EmailCampaign, pk=pk, workspace__owner=request.user)


def _setup_items(request):
    """What must be in place before a campaign can send, each with a direct "fix it" link."""
    s = get_user_settings(request.user)
    settings_url = reverse('accounts:settings')
    return [
        {'ok': bool(s.smtp_ready), 'required': True, 'label': 'Email sending is connected', 'todo': 'Add your SMTP details',
         'url': settings_url + '?tab=email'},
        {'ok': bool(base_public_url(request.user)), 'required': True, 'label': 'Public site URL (used by the unsubscribe link)',
         'todo': 'Set the Public site URL', 'url': settings_url},
        {'ok': bool((s.postal_address or '').strip()), 'required': True, 'label': 'Business postal address (anti-spam laws need it)',
         'todo': 'Add your postal address', 'url': settings_url + '?tab=email'},
        {'ok': bool((s.email_footer or '').strip()), 'required': False, 'label': 'Email footer with your business name',
         'todo': 'Add a footer (optional)', 'url': settings_url + '?tab=email'},
    ]


@login_required
def campaign_list_view(request):
    ws = _workspace(request)
    rows = []
    for c in EmailCampaign.objects.filter(workspace=ws)[:100]:
        rows.append({'c': c, 's': services.stats(c)})
    s = get_user_settings(request.user)
    setup = _setup_items(request)
    return render(request, 'marketing/list.html', {
        'rows': rows, 'smtp_ready': s.smtp_ready, 'lead_emails': Lead.objects.filter(workspace=ws).exclude(email='').count(),
        'suppressed': ws.suppressions.count(), 'setup_items': setup,
        'setup_missing': [i for i in setup if i['required'] and not i['ok']]})


def _save(request, ws, campaign=None):
    form = CampaignForm(request.POST or None, instance=campaign)
    if request.method == 'POST' and form.is_valid():
        obj = form.save(commit=False)
        obj.workspace = ws
        obj.save()
        return form, obj
    return form, None


def _picker(ws, form):
    data = services.picker_data(ws)
    data['selected_countries'] = services._split(form['countries'].value() or '')
    data['selected_cities'] = services._split(form['cities'].value() or '')
    return data


@login_required
def campaign_create_view(request):
    ws = _workspace(request)
    form, obj = _save(request, ws)
    if obj:
        messages.success(request, 'Campaign saved as a draft. Check the audience, send yourself a test, then press Start.')
        return redirect('marketing:detail', pk=obj.pk)
    return render(request, 'marketing/form.html', {'form': form, 'title': 'New email campaign', 'picker': _picker(ws, form)})


@login_required
def campaign_edit_view(request, pk):
    c = _own(request, pk)
    if not c.editable:
        messages.error(request, 'A campaign that has started cannot be edited. Duplicate it to send a changed version.')
        return redirect('marketing:detail', pk=c.pk)
    form, obj = _save(request, c.workspace, c)
    if obj:
        if obj.approved_at:
            services.revoke_approval(obj)
            messages.success(request, 'Campaign updated. Because you changed it, the earlier approval was cancelled. Review and approve it again.')
        else:
            messages.success(request, 'Campaign updated.')
        return redirect('marketing:detail', pk=obj.pk)
    return render(request, 'marketing/form.html', {'form': form, 'title': 'Edit email campaign', 'campaign': c,
                                                   'picker': _picker(c.workspace, form)})


@login_required
def audience_preview_view(request):
    """JSON for the live 'X people will receive this' counter on the form."""
    ws = _workspace(request)
    g = request.GET
    try:
        min_score = max(0, min(int(g.get('min_score') or 0), 100))
    except ValueError:
        min_score = 0
    count, sample = services.audience_summary(
        ws, countries=g.get('countries', ''), cities=g.get('cities', ''), industries=g.getlist('industries'),
        statuses=g.getlist('statuses') or ['NEW', 'CONTACTED'], min_score=min_score, skip_in_sequences=g.get('skip_in_sequences') == 'on')
    return JsonResponse({'count': count, 'sample': [f'{x.business_name} <{x.email}>' for x in sample]})


@login_required
def campaign_detail_view(request, pk):
    c = _own(request, pk)
    pre_start = c.status in ('DRAFT', 'APPROVED')
    count, sample = services.audience_summary(c.workspace, **services.filters_of(c)) if pre_start else (0, [])
    recipients = Paginator(c.recipients.select_related('lead'), 25).get_page(request.GET.get('page'))
    st = services.stats(c)
    s = get_user_settings(request.user)
    site = services.site_url(c.workspace)
    share = f"{c.name}: {site}" if site else c.name
    notes = services.regional_notes(c) if c.status in ('DRAFT', 'APPROVED', 'PAUSED') else []
    setup = _setup_items(request)
    return render(request, 'marketing/detail.html', {
        'setup_items': setup, 'setup_missing': [i for i in setup if i['required'] and not i['ok']],
        'c': c, 'st': st, 'recipients': recipients, 'audience_count': count, 'audience_sample': sample,
        'smtp_ready': s.smtp_ready, 'footer_missing': not s.email_footer.strip(), 'site_url': site,
        'postal_missing': not (s.postal_address or '').strip(), 'preview': services.preview(c),
        'regional_notes': notes, 'must_ack_regions': [n for n in notes if n['needs_ack']],
        'approval_current': services.approval_is_current(c), 'approval_stale': bool(c.approved_at) and not services.approval_is_current(c),
        'social_url': f"{reverse('social:post_add')}?text={quote(share)}"})


@login_required
@require_POST
def campaign_start_view(request, pk):
    c = _own(request, pk)
    ok, msg = services.start_campaign(c)
    (messages.success if ok else messages.error)(request, msg)
    return redirect('marketing:detail', pk=c.pk)


@login_required
@require_POST
def campaign_launch_view(request, pk):
    """One click: approve this exact message + audience, start the campaign and send the first emails right away.

    The single tick box replaces the three separate confirmations. It is still the owner's explicit yes: that they may email
    these people, read the message, and (where the audience is in Europe / Canada / Australia / NZ) have the consent those rules ask for.
    """
    c = _own(request, pk)
    if c.status in ('SENDING', 'DONE'):
        messages.error(request, 'This campaign was already started.')
        return redirect('marketing:detail', pk=c.pk)
    if c.status == 'APPROVED' and not services.approval_is_current(c):
        services.revoke_approval(c)
        c.refresh_from_db()
    needs_approval = c.status == 'DRAFT' or (c.status == 'PAUSED' and not services.approval_is_current(c))
    if needs_approval:
        if request.POST.get('agree') != 'on':
            messages.error(request, 'Tick the confirmation box, then press Send.')
            return redirect('marketing:detail', pk=c.pk)
        ok, msg = services.approve_campaign(c, request.user, confirm_lawful=True, confirm_reviewed=True, confirm_regional=True)
        if not ok:
            messages.error(request, msg)
            return redirect('marketing:detail', pk=c.pk)
        c.refresh_from_db()
    if c.status == 'PAUSED':
        c.status, c.last_error = 'SENDING', ''
        c.save(update_fields=['status', 'last_error'])
        messages.success(request, 'Resumed.')
        return redirect('marketing:detail', pk=c.pk)
    ok, msg = services.start_campaign(c)
    if not ok:
        messages.error(request, msg)
        return redirect('marketing:detail', pk=c.pk)
    c.refresh_from_db()
    try:
        stats = services.send_batch(campaign=c, max_emails=LAUNCH_BATCH, ignore_window=True)
        extra = f" {stats['sent']} sent right now."
        if stats['failed'] and not stats['sent']:
            extra = ''
    except Exception:                                   # the campaign is started either way; the scheduler / auto-send continues
        extra = ''
    c.refresh_from_db()
    if c.status == 'PAUSED' and c.last_error:
        messages.error(request, f'Started, but sending paused: {c.last_error}')
    else:
        messages.success(request, msg + extra + ' The rest is sent automatically while this page is open, or by the scheduler.')
    return redirect('marketing:detail', pk=c.pk)


@login_required
@require_POST
def campaign_approve_view(request, pk):
    """The owner approves this exact message and audience. Starting is a separate, deliberate step."""
    c = _own(request, pk)
    ok, msg = services.approve_campaign(
        c, request.user, confirm_lawful=request.POST.get('confirm_lawful') == 'on',
        confirm_reviewed=request.POST.get('confirm_reviewed') == 'on', confirm_regional=request.POST.get('confirm_regional') == 'on')
    (messages.success if ok else messages.error)(request, msg)
    return redirect('marketing:detail', pk=c.pk)


@login_required
@require_POST
def campaign_unapprove_view(request, pk):
    c = _own(request, pk)
    if c.status in ('DRAFT', 'APPROVED'):
        services.revoke_approval(c)
        messages.success(request, 'Approval withdrawn. The campaign is a draft again.')
    else:
        messages.error(request, 'Pause the campaign instead. A running campaign cannot be un-approved.')
    return redirect('marketing:detail', pk=c.pk)


@login_required
@require_POST
def campaign_toggle_view(request, pk):
    c = _own(request, pk)
    if c.status == 'SENDING':
        c.status = 'PAUSED'
        messages.success(request, 'Paused. Nothing more is sent until you resume.')
    elif c.status == 'PAUSED':
        if not services.approval_is_current(c):
            messages.error(request, 'The message, audience rules or footer changed after approval. Approve it again before resuming.')
            return redirect('marketing:detail', pk=c.pk)
        c.status, c.last_error = 'SENDING', ''
        messages.success(request, 'Resumed.')
    c.save(update_fields=['status', 'last_error'])
    return redirect('marketing:detail', pk=c.pk)


@login_required
@require_POST
def campaign_batch_view(request, pk):
    c = _own(request, pk)
    if c.status != 'SENDING':
        messages.error(request, 'Start the campaign first.')
        return redirect('marketing:detail', pk=c.pk)
    try:
        n = max(1, min(50, int(request.POST.get('n') or 10)))
    except ValueError:
        n = 10
    stats = services.send_batch(campaign=c, max_emails=n, ignore_window=True)
    c.refresh_from_db()
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        st = services.stats(c)
        return JsonResponse({'status': c.status, 'error': c.last_error, 'sent_now': stats['sent'], 'failed_now': stats['failed'],
                             'skipped_now': stats['skipped'], 'pending': st['pending'], 'sent': st['sent'], 'sent_today': st['sent_today'],
                             'daily_limit': c.daily_limit, 'failed': st['failed'], 'skipped': st['skipped']})
    if c.status == 'PAUSED' and c.last_error:
        messages.error(request, f'Sending paused: {c.last_error}')
    else:
        messages.success(request, f"Sent {stats['sent']}, skipped {stats['skipped']}, failed {stats['failed']}. "
                                  'The scheduler (run_automation) sends the rest through the day within your daily limit.')
    return redirect('marketing:detail', pk=c.pk)


@login_required
@require_POST
def campaign_test_view(request, pk):
    c = _own(request, pk)
    to = (request.POST.get('to') or request.user.email).strip()
    try:
        services.send_test(c, to)
        messages.success(request, f'Test email sent to {to}. Check the inbox (and spam folder).')
    except MailerError as exc:
        messages.error(request, str(exc))
    return redirect('marketing:detail', pk=c.pk)


@login_required
@require_POST
def campaign_duplicate_view(request, pk):
    c = _own(request, pk)
    c.pk, c.status, c.started_at, c.finished_at, c.last_error, c.confirmed_lawful = None, 'DRAFT', None, None, '', False
    c.approved_at, c.approved_by, c.approval_fingerprint, c.approved_audience, c.approval_notes = None, None, '', 0, ''
    c.name = f'{c.name} (copy)'[:150]
    c.save()
    messages.success(request, 'Copied as a new draft.')
    return redirect('marketing:detail', pk=c.pk)


@login_required
@require_POST
def campaign_delete_view(request, pk):
    c = _own(request, pk)
    if c.status == 'SENDING':
        messages.error(request, 'Pause the campaign before deleting it.')
        return redirect('marketing:detail', pk=c.pk)
    c.delete()
    messages.success(request, 'Campaign deleted.')
    return redirect('marketing:list')


# ---------------------------------------------------------------------------------- public (no login)
def _recipient(token):
    try:
        return CampaignRecipient.objects.select_related('campaign__workspace__owner').get(token=token)
    except CampaignRecipient.DoesNotExist:
        raise Http404('Link not found.')


@csrf_exempt          # mail providers POST here for "one-click unsubscribe" without a CSRF token; the token is the credential
def unsubscribe_view(request, token):
    rec = _recipient(token)
    done = False
    if request.method == 'POST':
        services.unsubscribe_recipient(rec)
        done = True
    owner = rec.campaign.workspace.owner
    return render(request, 'automation/unsubscribe.html', {
        'done': done or rec.unsubscribed_at is not None, 'email': rec.email, 'agency': get_user_settings(owner).display_agency_name})


def click_view(request, token):
    """Counts the click, then sends the visitor to the agency website. The target is fixed (never taken from the URL)."""
    rec = _recipient(token)
    target = services.site_url(rec.campaign.workspace)
    if not target:
        raise Http404('Link not found.')
    services.record_click(rec)
    return HttpResponseRedirect(target)


# ---------------------------------------------------------------------------------- suppression & compliance
EMAIL_RE = r'[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}'


@login_required
def suppression_view(request):
    """The do-not-email list: unsubscribes, bounces and manual entries. Add, remove, search, export."""
    ws = _workspace(request)
    q = (request.GET.get('q') or '').strip()
    reason = request.GET.get('reason') or ''
    rows = Suppression.objects.filter(workspace=ws)
    if q:
        rows = rows.filter(email__icontains=q)
    if reason in dict(Suppression.REASON_CHOICES):
        rows = rows.filter(reason=reason)
    if request.GET.get('export') == 'csv':
        import csv
        from django.http import HttpResponse
        resp = HttpResponse(content_type='text/csv')
        resp['Content-Disposition'] = 'attachment; filename="suppression-list.csv"'
        w = csv.writer(resp)
        w.writerow(['email', 'reason', 'added'])
        for r in rows.order_by('-created_at'):
            w.writerow([r.email, r.reason, r.created_at.strftime('%Y-%m-%d')])
        return resp
    counts = {key: Suppression.objects.filter(workspace=ws, reason=key).count() for key, _ in Suppression.REASON_CHOICES}
    page = Paginator(rows.order_by('-created_at'), 50).get_page(request.GET.get('page'))
    s = get_user_settings(request.user)
    sender = s.from_email or s.smtp_username or ''
    return render(request, 'marketing/suppression.html', {
        'page': page, 'q': q, 'reason': reason, 'counts': counts, 'total': sum(counts.values()),
        'reasons': Suppression.REASON_CHOICES, 'postal_ok': bool((s.postal_address or '').strip()),
        'footer_ok': bool((s.email_footer or '').strip()), 'smtp_ready': s.smtp_ready,
        'sender': sender, 'domain': sender.split('@')[-1] if '@' in sender else '', 'site': services.site_url(ws)})


@login_required
@require_POST
def suppression_add_view(request):
    import re
    ws = _workspace(request)
    found = sorted(set(e.lower() for e in re.findall(EMAIL_RE, request.POST.get('emails') or '')))
    if not found:
        messages.error(request, 'No valid email address found. Paste one or more addresses.')
        return redirect('marketing:suppression')
    before = Suppression.objects.filter(workspace=ws).count()
    for e in found:
        suppress(ws, e, 'MANUAL')
    added = Suppression.objects.filter(workspace=ws).count() - before
    extra = f' ({len(found) - added} were already on it).' if len(found) != added else '.'
    messages.success(request, f'{added} added to the do-not-email list{extra}')
    return redirect('marketing:suppression')


@login_required
@require_POST
def suppression_remove_view(request, pk):
    """Only a MANUAL entry can be removed here. An unsubscribe or a bounce is a recipient's decision and stays."""
    ws = _workspace(request)
    row = get_object_or_404(Suppression, pk=pk, workspace=ws)
    if row.reason != 'MANUAL':
        messages.error(request, 'People who unsubscribed, and addresses that bounced, cannot be removed. Emailing them again would break anti-spam rules.')
    else:
        row.delete()
        messages.success(request, f'{row.email} removed from the list.')
    return redirect('marketing:suppression')
