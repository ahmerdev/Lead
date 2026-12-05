from datetime import datetime, timedelta

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.shortcuts import render
from django.utils import timezone

from apps.leads.models import Lead
from apps.proposals.models import Proposal

RANGES = (('7', '7 days', 7), ('30', '30 days', 30), ('90', '90 days', 90), ('365', '12 months', 365))
SOURCE_LABELS = {
    'MANUAL': 'Manual entry', 'CSV_IMPORT': 'CSV import', 'DISCOVERY': 'Discovery engine',
    'OSM': 'OpenStreetMap', 'INBOUND': 'Website inquiry', 'GAP_FINDER': 'Gap finder', 'MAPS_AGENT': 'Auto Lead Agent',
}


def _pct(part, whole):
    return round(100 * part / whole) if whole else 0


def _timeline(leads, days):
    """Leads added per day (up to 90 days) or per month (12 months). Returns labels, values."""
    today = timezone.localdate()
    if days <= 90:
        start = today - timedelta(days=days - 1)
        rows = (leads.filter(created_at__date__gte=start).annotate(d=TruncDate('created_at'))
                .values('d').annotate(n=Count('id')))
        found = {r['d']: r['n'] for r in rows}
        dates = [start + timedelta(days=i) for i in range(days)]
        return [d.strftime('%d %b') for d in dates], [found.get(d, 0) for d in dates], start, 'day'
    # monthly buckets: the current month and the 11 before it
    months = []
    y, m = today.year, today.month
    for _ in range(12):
        months.append((y, m))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    months.reverse()
    start = today.replace(year=months[0][0], month=months[0][1], day=1)
    rows = (leads.filter(created_at__date__gte=start).annotate(mo=TruncMonth('created_at'))
            .values('mo').annotate(n=Count('id')))
    found = {(r['mo'].year, r['mo'].month): r['n'] for r in rows}
    labels = [datetime(y, m, 1).strftime('%b %y') for y, m in months]
    return labels, [found.get(k, 0) for k in months], start, 'month'


@login_required
def reports_dashboard_view(request):
    workspace_owner = request.user
    leads = Lead.objects.filter(workspace__owner=workspace_owner)

    total_leads = leads.count()
    high_opps = leads.filter(opportunity_level='HIGH').count()
    won_leads = leads.filter(status='WON').count()

    # Industry Breakdown (show the readable name, not the stored key)
    industry_names = dict(Lead.INDUSTRY_CHOICES)
    industry_data = leads.values('industry').annotate(count=Count('id')).order_by('-count')

    # Status Pipeline Funnel. Cumulative: a lead that is already WON also
    # passed through CONTACTED, REPLIED, ... so every stage shows "reached
    # this stage or further" and the funnel can only shrink.
    stage_order = ['NEW', 'CONTACTED', 'REPLIED', 'INTERESTED', 'PROPOSAL', 'WON']
    by_status = {row['status']: row['n'] for row in leads.values('status').annotate(n=Count('id'))}
    pipeline_data = {}
    for index, stage in enumerate(stage_order):
        pipeline_data[stage] = sum(by_status.get(s, 0) for s in stage_order[index:])
    lost_leads = by_status.get('LOST', 0)

    # Revenue metrics. "Pipeline" is only proposals still open.
    proposals = Proposal.objects.filter(lead__workspace__owner=workspace_owner)
    pipeline_value = (proposals.filter(status__in=['DRAFT', 'SENT'])
                      .aggregate(total=Sum('investment_amount'))['total'] or 0)
    won_value = proposals.filter(status='ACCEPTED').aggregate(total=Sum('investment_amount'))['total'] or 0

    # ---- Period selector and the timeline chart --------------------------------
    chosen = request.GET.get('range', '30')
    days = next((d for key, _, d in RANGES if key == chosen), 30)
    chosen = str(days)
    labels, values, start, bucket = _timeline(leads, days)
    added = sum(values)
    previous = leads.filter(created_at__date__gte=start - timedelta(days=days),
                            created_at__date__lt=start).count()
    change = None if not previous else round(100 * (added - previous) / previous)

    # ---- Quality of the lead list -----------------------------------------------
    stats = leads.aggregate(
        with_email=Count('id', filter=~Q(email='')),
        with_phone=Count('id', filter=~Q(phone='')),
        with_site=Count('id', filter=~Q(website='')),
        s0=Count('id', filter=Q(opportunity_score__lt=20)),
        s1=Count('id', filter=Q(opportunity_score__gte=20, opportunity_score__lt=40)),
        s2=Count('id', filter=Q(opportunity_score__gte=40, opportunity_score__lt=60)),
        s3=Count('id', filter=Q(opportunity_score__gte=60, opportunity_score__lt=80)),
        s4=Count('id', filter=Q(opportunity_score__gte=80)),
    )
    levels = {row['opportunity_level']: row['n'] for row in leads.values('opportunity_level').annotate(n=Count('id'))}
    sources = leads.values('source').annotate(n=Count('id')).order_by('-n')
    countries = leads.exclude(country='').values('country').annotate(n=Count('id')).order_by('-n')[:6]
    prop_rows = {r['status']: r for r in proposals.values('status').annotate(n=Count('id'), total=Sum('investment_amount'))}

    contacted, replied = pipeline_data['CONTACTED'], pipeline_data['REPLIED']
    accepted = prop_rows.get('ACCEPTED', {}).get('n', 0)
    declined = prop_rows.get('DECLINED', {}).get('n', 0)
    rates = {
        'contact': _pct(contacted, total_leads),
        'reply': _pct(replied, contacted),
        'win': _pct(won_leads, total_leads),
        'accept': _pct(accepted, accepted + declined),
        'email': _pct(stats['with_email'], total_leads),
        'phone': _pct(stats['with_phone'], total_leads),
        'site': _pct(stats['with_site'], total_leads),
    }

    # ---- Plain-language highlights ---------------------------------------------
    insights = []
    top_ind = industry_data.first() if total_leads else None
    if top_ind:
        insights.append({'icon': 'building-2', 'tone': 'indigo', 'title': 'Biggest industry',
                         'text': f"{industry_names.get(top_ind['industry'], top_ind['industry'])} has {top_ind['count']} leads "
                                 f"({_pct(top_ind['count'], total_leads)}% of your list)."})
    steps = [('New', 'Contacted', 'NEW', 'CONTACTED'), ('Contacted', 'Replied', 'CONTACTED', 'REPLIED'),
             ('Replied', 'Interested', 'REPLIED', 'INTERESTED'), ('Interested', 'Proposal', 'INTERESTED', 'PROPOSAL'),
             ('Proposal', 'Won', 'PROPOSAL', 'WON')]
    drops = [(a, b, 100 - _pct(pipeline_data[kb], pipeline_data[ka])) for a, b, ka, kb in steps if pipeline_data[ka]]
    if drops:
        a, b, loss = max(drops, key=lambda x: x[2])
        if loss > 0:
            insights.append({'icon': 'trending-down', 'tone': 'amber', 'title': 'Biggest drop-off',
                             'text': f'{loss}% of leads stop between {a} and {b}. This is the stage to improve first.'})
    if total_leads:
        no_email = total_leads - stats['with_email']
        if no_email:
            insights.append({'icon': 'mail-x', 'tone': 'rose', 'title': 'Cannot be emailed',
                             'text': f'{no_email} lead{"s" if no_email != 1 else ""} ({100 - rates["email"]}%) have no email address, '
                                     'so cold email cannot reach them.'})
        insights.append({'icon': 'flame', 'tone': 'emerald', 'title': 'Prime prospects',
                         'text': f'{high_opps} high-opportunity lead{"s" if high_opps != 1 else ""} '
                                 f'({_pct(high_opps, total_leads)}%). Start your outreach with these.'})

    chart_data = {
        'timeline': {'labels': labels, 'values': values, 'bucket': bucket},
        'funnel': [{'label': l, 'value': pipeline_data[k]} for k, l in (
            ('NEW', 'New leads'), ('CONTACTED', 'Contacted'), ('REPLIED', 'Replied'),
            ('INTERESTED', 'Interested'), ('PROPOSAL', 'Proposal sent'), ('WON', 'Won'))],
        'levels': [{'label': 'High', 'value': levels.get('HIGH', 0)}, {'label': 'Medium', 'value': levels.get('MEDIUM', 0)},
                   {'label': 'Low', 'value': levels.get('LOW', 0)}],
        'status': [{'label': dict(Lead.STATUS_CHOICES).get(k, k), 'key': k, 'value': by_status.get(k, 0)}
                   for k in stage_order + ['LOST']],
        'industry': [{'label': industry_names.get(r['industry'], r['industry']), 'value': r['count']}
                     for r in industry_data[:8]],
        'sources': [{'label': SOURCE_LABELS.get(r['source'], r['source']), 'value': r['n']} for r in sources],
        'countries': [{'label': r['country'], 'value': r['n']} for r in countries],
        'scores': [{'label': l, 'value': stats[k]} for l, k in
                   (('0-19', 's0'), ('20-39', 's1'), ('40-59', 's2'), ('60-79', 's3'), ('80-100', 's4'))],
        'revenue': [{'label': l, 'count': prop_rows.get(k, {}).get('n', 0),
                     'value': float(prop_rows.get(k, {}).get('total') or 0)} for k, l in
                    (('DRAFT', 'Draft'), ('SENT', 'Sent'), ('ACCEPTED', 'Accepted'), ('DECLINED', 'Declined'))],
    }

    context = {
        'total_leads': total_leads,
        'high_opps': high_opps,
        'won_leads': won_leads,
        'lost_leads': lost_leads,
        'industry_data': industry_data,
        'pipeline_data': pipeline_data,
        'pipeline_value': pipeline_value,
        'won_value': won_value,
        # new
        'ranges': [{'key': k, 'label': l, 'active': k == chosen} for k, l, _ in RANGES],
        'range_days': days,
        'added': added,
        'added_change': change,
        'added_change_abs': abs(change) if change is not None else None,
        'added_trend': 'none' if change is None else ('up' if change > 0 else 'down' if change < 0 else 'flat'),
        'rates': rates,
        'insights': insights,
        'avg_deal': (won_value / accepted) if accepted else 0,
        'open_proposals': prop_rows.get('DRAFT', {}).get('n', 0) + prop_rows.get('SENT', {}).get('n', 0),
        'chart_data': chart_data,
    }
    return render(request, 'reports/index.html', context)
