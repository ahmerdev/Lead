import csv
from io import BytesIO, StringIO
from django.http import HttpResponse
from django.utils import timezone


def export_leads_csv(queryset, filename_prefix="muse_leads") -> HttpResponse:
    """Generate a clean CSV export of discovered Muse leads."""
    output = StringIO()
    writer = csv.writer(output)

    # Header
    writer.writerow([
        'ID',
        'Author / Business Name',
        'Platform',
        'Post URL',
        'Service Category',
        'Project Requirement',
        'Buying Intent',
        'Urgency',
        'Budget Signal',
        'Lead Score',
        'Status',
        'Contact Email',
        'Contact Phone',
        'Country / Location',
        'Discovered At',
    ])

    for lead in queryset:
        writer.writerow([
            lead.id,
            lead.author_name or '',
            lead.platform,
            lead.post_url,
            lead.service_category,
            lead.requirement_text.replace('\n', ' ')[:300],
            lead.buying_intent,
            lead.urgency,
            lead.budget_signal,
            lead.lead_score,
            lead.status,
            lead.contact_email,
            lead.contact_phone,
            f"{lead.country} {lead.location}".strip(),
            lead.created_at.strftime('%Y-%m-%d %H:%M') if lead.created_at else '',
        ])

    timestamp = timezone.now().strftime('%Y%m%d_%H%M%S')
    response = HttpResponse(output.getvalue(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{filename_prefix}_{timestamp}.csv"'
    return response


def export_leads_excel(queryset, filename_prefix="muse_leads") -> HttpResponse:
    """Generate a professional styled Excel (.xlsx) export using openpyxl."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Muse AI Leads"

    # Header styling
    headers = [
        'ID',
        'Author / Business',
        'Platform',
        'Post URL',
        'Service Category',
        'Project Requirement',
        'Buying Intent',
        'Urgency',
        'Budget Signal',
        'Score',
        'Status',
        'Email',
        'Phone',
        'Location',
        'Discovered At',
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="111827", end_color="111827", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    thin_border = Border(
        left=Side(style='thin', color='E2E8F0'),
        right=Side(style='thin', color='E2E8F0'),
        top=Side(style='thin', color='E2E8F0'),
        bottom=Side(style='thin', color='E2E8F0'),
    )

    for col_num in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_num)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal='center', vertical='center')

    # Data rows
    for lead in queryset:
        ws.append([
            lead.id,
            lead.author_name or 'N/A',
            lead.platform,
            lead.post_url,
            lead.service_category,
            lead.requirement_text.replace('\n', ' ')[:300],
            lead.buying_intent,
            lead.urgency,
            lead.budget_signal or 'Unspecified',
            lead.lead_score,
            lead.status,
            lead.contact_email or 'None',
            lead.contact_phone or 'None',
            f"{lead.country} {lead.location}".strip(),
            lead.created_at.strftime('%Y-%m-%d %H:%M') if lead.created_at else '',
        ])

    # Auto-adjust column widths
    for col in ws.columns:
        max_len = max(len(str(cell.value or '')) for cell in col)
        col_letter = openpyxl.utils.get_column_letter(col[0].column)
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 50)

    output = BytesIO()
    wb.save(output)
    output.seek(0)

    timestamp = timezone.now().strftime('%Y%m%d_%H%M%S')
    response = HttpResponse(
        output.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="{filename_prefix}_{timestamp}.xlsx"'
    return response
