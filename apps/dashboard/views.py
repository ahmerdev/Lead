from datetime import timedelta

from django.conf import settings as django_settings
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Sum
from django.shortcuts import render
from django.utils import timezone

from apps.accounts.services import get_user_settings
from apps.ai_engine import llm
from apps.ai_engine.models import LeadInsight
from apps.automation.models import Enrollment, InboundEmail, SavedSearch, Sequence
from apps.automation.services import pending_drafts, sent_today
from apps.crm.models import CRMActivity, FollowUp
from apps.leads.models import Lead
from apps.outreach.models import LeadMessage
from apps.proposals.models import Proposal
from apps.scanner.models import WebsiteAudit
from apps.website.models import Inquiry

SECTOR_ICONS = {
    'Restaurant': 'utensils', 'Dental': 'activity', 'Fitness': 'dumbbell', 'Real Estate': 'building',
    'E-Commerce': 'shopping-bag', 'Healthcare': 'heart-pulse', 'Legal': 'scale', 'Hospitality': 'hotel',
    'Automotive': 'car', 'Home Services': 'wrench', 'Manufacturing': 'factory', 'Other': 'briefcase',
}
ACTIVITY_LOOK = {
    'EMAIL_SENT': ('Email sent', 'sky', 'mail'),
    'STATUS_CHANGE': ('Stage changed', 'amber', 'git-branch'),
    'MEETING': ('Meeting', 'emerald', 'calendar-check'),
    'CALL': ('Call', 'indigo', 'phone'),
    'NOTE': ('Note', 'slate', 'sticky-note'),
}


def change_pct(current, previous):
    """Real month-over-month change in percent, or None when there is nothing to compare with."""
    if not previous:
        return None
    return round((current - previous) * 100 / previous)


def month_start(day, months_back=0):
    year, month = day.year, day.month - months_back
    while month <= 0:
        month += 12
        year -= 1
    return day.replace(year=year, month=month, day=1)


@login_required
def index_view(request):
    owner = request.user
    now = timezone.now()
    today = timezone.localdate()
    this_month = month_start(today)
    last_month = month_start(today, 1)
    since_30 = now - timedelta(days=30)
    since_60 = now - timedelta(days=60)

    leads = Lead.objects.filter(workspace__owner=owner)
    by_status = {row['status']: row['n'] for row in leads.values('status').annotate(n=Count('id'))}
    total_leads = leads.count()
    new_this = leads.filter(created_at__date__gte=this_month).count()
    new_last = leads.filter(created_at__date__gte=last_month, created_at__date__lt=this_month).count()

    # --- Money: only from real proposals, nothing estimated ---
    proposals = Proposal.objects.filter(lead__workspace__owner=owner)
    open_props = proposals.filter(status__in=['DRAFT', 'SENT'])
    pipeline_value = open_props.aggregate(t=Sum('investment_amount'))['t'] or 0
    won_props = proposals.filter(status='ACCEPTED')
    won_revenue = won_props.aggregate(t=Sum('investment_amount'))['t'] or 0
    won_this = won_props.filter(created_at__date__gte=this_month).aggregate(t=Sum('investment_amount'))['t'] or 0
    won_last = won_props.filter(created_at__date__gte=last_month, created_at__date__lt=this_month).aggregate(t=Sum('investment_amount'))['t'] or 0
    pipe_this = proposals.filter(created_at__date__gte=this_month).aggregate(t=Sum('investment_amount'))['t'] or 0
    pipe_last = proposals.filter(created_at__date__gte=last_month, created_at__date__lt=this_month).aggregate(t=Sum('investment_amount'))['t'] or 0

    # --- Outreach numbers (last 30 days vs the 30 before) ---
    msgs = LeadMessage.objects.filter(lead__workspace__owner=owner)
    sent_30 = msgs.filter(direction='OUTBOUND', created_at__gte=since_30).count()
    sent_prev = msgs.filter(direction='OUTBOUND', created_at__gte=since_60, created_at__lt=since_30).count()
    replies_30 = msgs.filter(direction='INBOUND', created_at__gte=since_30).count()
    replies_prev = msgs.filter(direction='INBOUND', created_at__gte=since_60, created_at__lt=since_30).count()

    # --- 8 month activity chart ---
    months = [month_start(today, back) for back in range(7, -1, -1)]
    per_month = {m: {'OUTBOUND': 0, 'INBOUND': 0} for m in months}
    for msg in msgs.filter(created_at__date__gte=months[0]).values('created_at', 'direction'):
        key = timezone.localtime(msg['created_at']).date().replace(day=1)
        if key in per_month:
            per_month[key][msg['direction']] += 1
    peak = max([v['OUTBOUND'] + v['INBOUND'] for v in per_month.values()] + [1])
    chart_bars = []
    for m in months:
        sent, got = per_month[m]['OUTBOUND'], per_month[m]['INBOUND']
        chart_bars.append({
            'label': m.strftime('%b'), 'sent': sent, 'replies': got,
            'sent_px': max(round(sent * 112 / peak), 4) if sent else 0,
            'replies_px': max(round(got * 112 / peak), 4) if got else 0,
        })
    step = max(1, -(-peak // 5))  # five even grid labels, rounded up
    chart_ticks = [step * i for i in range(5, -1, -1)]

    # --- Automation ---
    ws = owner.owned_workspaces.first()
    sequences = Sequence.objects.filter(workspace__owner=owner)
    enrollments = Enrollment.objects.filter(sequence__workspace__owner=owner)
    daily_cap = getattr(django_settings, 'AUTOMATION_DAILY_SEND_LIMIT', 30)
    sent_now = sent_today(now, workspace=ws) if ws else 0
    providers = llm.available_providers(owner)
    automation = {
        'active_sequences': sequences.filter(is_active=True).count(),
        'in_progress': enrollments.filter(status='ACTIVE').count(),
        'pending_approvals': pending_drafts(ws).count() if ws else 0,
        'due_now': enrollments.filter(status='ACTIVE', next_send_at__lte=now, sequence__is_active=True).count(),
        'interested_replies': InboundEmail.objects.filter(workspace__owner=owner, classification='INTERESTED').count(),
        'sent_today': sent_now,
        'daily_searches': SavedSearch.objects.filter(workspace__owner=owner, is_active=True).count(),
        'daily_cap': daily_cap,
        'sent_pct': min(100, round(sent_now * 100 / daily_cap)) if daily_cap else 0,
    }
    researched = LeadInsight.objects.filter(lead__workspace__owner=owner, researched_at__isnull=False).count()

    # --- Sectors (replaces the old hard-coded wallet cards) ---
    sectors = []
    industry_names = dict(Lead.INDUSTRY_CHOICES)
    rows = (leads.values('industry').annotate(n=Count('id')).order_by('-n')[:3])
    for row in rows:
        group = leads.filter(industry=row['industry'])
        contacted = group.exclude(status='NEW').count()
        sectors.append({
            'name': industry_names.get(row['industry'], row['industry']),
            'icon': SECTOR_ICONS.get(row['industry'], 'briefcase'),
            'count': row['n'],
            'high': group.filter(opportunity_level='HIGH').count(),
            'contacted': contacted,
            'status': 'Active' if contacted else 'New',
        })
    sector_total = leads.values('industry').distinct().count()

    # --- Recent activity table (real CRM events) ---
    activities = []
    for act in CRMActivity.objects.filter(lead__workspace__owner=owner).select_related('lead').order_by('-created_at')[:8]:
        label, colour, icon = ACTIVITY_LOOK.get(act.activity_type, ACTIVITY_LOOK['NOTE'])
        activities.append({
            'ref': f"LD_{act.lead_id:06d}", 'lead_id': act.lead_id, 'lead': act.lead.business_name,
            'text': act.description, 'score': act.lead.opportunity_score,
            'label': label, 'colour': colour, 'icon': icon, 'when': act.created_at,
        })

    # --- Best leads to contact next (new leads with the highest opportunity score) ---
    hot_leads = [{
        'id': lead.id, 'name': lead.business_name, 'score': lead.opportunity_score, 'level': lead.opportunity_level,
        'city': lead.city, 'industry': industry_names.get(lead.industry, lead.industry), 'has_email': bool(lead.email),
    } for lead in leads.filter(status='NEW').order_by('-opportunity_score', '-created_at')[:5]]

    # --- Charts for the "Insights & trends" section (all real numbers) ---
    days30 = [today - timedelta(days=i) for i in range(29, -1, -1)]
    day_index = {d: i for i, d in enumerate(days30)}
    leads_daily, sent_daily, reply_daily = [0] * 30, [0] * 30, [0] * 30
    for created in leads.filter(created_at__date__gte=days30[0]).values_list('created_at', flat=True):
        i = day_index.get(timezone.localtime(created).date())
        if i is not None:
            leads_daily[i] += 1
    weekday_sent, weekday_reply = [0] * 7, [0] * 7
    for row in msgs.filter(created_at__date__gte=today - timedelta(days=90)).values('created_at', 'direction'):
        local = timezone.localtime(row['created_at'])
        outbound = row['direction'] == 'OUTBOUND'
        (weekday_sent if outbound else weekday_reply)[local.weekday()] += 1
        i = day_index.get(local.date())
        if i is not None:
            (sent_daily if outbound else reply_daily)[i] += 1

    stage_order = ['NEW', 'CONTACTED', 'REPLIED', 'INTERESTED', 'PROPOSAL', 'WON']
    stage_labels = ['New leads', 'Contacted', 'Replied', 'Interested', 'Proposal sent', 'Won']
    levels = {r['opportunity_level']: r['n'] for r in leads.values('opportunity_level').annotate(n=Count('id'))}
    source_names = {k: v.split(' (')[0] for k, v in Lead.SOURCE_CHOICES}
    outcome_names = dict(InboundEmail.CLASS_CHOICES)
    outcomes = {r['classification']: r['n'] for r in
                InboundEmail.objects.filter(workspace__owner=owner).values('classification').annotate(n=Count('id'))}
    seq_names = dict(Enrollment.STATUS_CHOICES)
    seq_status = {r['status']: r['n'] for r in enrollments.values('status').annotate(n=Count('id'))}
    dash_charts = {
        'daily': {
            'labels': [d.strftime('%d %b') for d in days30],
            'leads': leads_daily, 'sent': sent_daily, 'replies': reply_daily,
        },
        'funnel': [{'label': label, 'value': sum(by_status.get(s, 0) for s in stage_order[i:])}
                   for i, (s, label) in enumerate(zip(stage_order, stage_labels))],
        'levels': [{'label': 'High', 'value': levels.get('HIGH', 0)}, {'label': 'Medium', 'value': levels.get('MEDIUM', 0)},
                   {'label': 'Low', 'value': levels.get('LOW', 0)}],
        'industry': [{'label': industry_names.get(r['industry'], r['industry']), 'value': r['n']}
                     for r in leads.values('industry').annotate(n=Count('id')).order_by('-n')[:6]],
        'sources': [{'label': source_names.get(r['source'], r['source']), 'value': r['n']}
                    for r in leads.values('source').annotate(n=Count('id')).order_by('-n')[:6]],
        'outcomes': [{'key': k, 'label': outcome_names[k], 'value': outcomes.get(k, 0)} for k in
                     ('INTERESTED', 'NOT_NOW', 'NOT_INTERESTED', 'OUT_OF_OFFICE', 'UNSUBSCRIBE', 'BOUNCE', 'OTHER')],
        'sequences': [{'key': k, 'label': seq_names[k].split(' (')[0], 'value': seq_status.get(k, 0)} for k in
                      ('ACTIVE', 'PAUSED', 'REPLIED', 'COMPLETED', 'STOPPED', 'UNSUBSCRIBED', 'BOUNCED')],
        'weekday': {'labels': ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'], 'sent': weekday_sent, 'replies': weekday_reply},
    }

    user_settings = get_user_settings(owner)
    context = {
        # original context names kept
        'total_leads': total_leads,
        'high_opps': leads.filter(opportunity_level='HIGH').count(),
        'contacted_count': by_status.get('CONTACTED', 0),
        'replies_count': by_status.get('REPLIED', 0),
        'interested_count': by_status.get('INTERESTED', 0),
        'won_count': by_status.get('WON', 0),
        'pipeline': {
            'new': by_status.get('NEW', 0), 'contacted': by_status.get('CONTACTED', 0),
            'replied': by_status.get('REPLIED', 0), 'interested': by_status.get('INTERESTED', 0),
            'proposal': by_status.get('PROPOSAL', 0), 'won': by_status.get('WON', 0),
        },
        'audits_count': WebsiteAudit.objects.filter(lead__workspace__owner=owner).count(),
        'total_proposals': proposals.count(),
        'total_pipeline_val': f"{pipeline_value:,.2f}",
        'won_revenue': f"{won_revenue:,.0f}",
        'sectors': sectors,
        # real replacements for the previously fake widgets
        'open_proposals': open_props.count(),
        'pipeline_change': change_pct(pipe_this, pipe_last),
        'won_change': change_pct(won_this, won_last),
        'leads_change': change_pct(new_this, new_last),
        'new_this_month': new_this,
        'sent_30': sent_30, 'sent_change': change_pct(sent_30, sent_prev),
        'replies_30': replies_30, 'replies_change': change_pct(replies_30, replies_prev),
        'reply_rate': round(replies_30 * 100 / sent_30) if sent_30 else None,
        'chart_bars': chart_bars, 'chart_ticks': chart_ticks,
        'dash_charts': dash_charts,
        'hot_leads': hot_leads,
        'automation': automation,
        'researched_count': researched,
        'ai_provider': {'anthropic': 'Claude', 'gemini': 'Gemini'}.get(providers[0], 'Built-in rules') if providers else 'Built-in rules',
        'sector_total': sector_total,
        'activities': activities,
        'followups_due': FollowUp.objects.filter(lead__workspace__owner=owner, is_completed=False, scheduled_date__lte=today).count(),
        'mail_ready': user_settings.smtp_ready,
        'website_new_inquiries': Inquiry.objects.filter(workspace__owner=owner, status='NEW').count(),
    }
    return render(request, 'dashboard/index.html', context)
