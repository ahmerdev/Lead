from django.core.management.base import BaseCommand

from apps.accounts.models import Workspace
from apps.ai_engine.research import research_lead
from apps.leads.models import Lead


class Command(BaseCommand):
    help = "AI-research leads that have not been researched yet (best opportunity score first)."

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=20)
        parser.add_argument('--workspace', type=int, default=None, help='Workspace id (default: all)')
        parser.add_argument('--redo', action='store_true', help='Also re-research leads that already have insights')

    def handle(self, *args, **opts):
        leads = Lead.objects.exclude(is_website_live=False).select_related('workspace__owner')
        if opts['workspace']:
            leads = leads.filter(workspace_id=opts['workspace'])
        if not opts['redo']:
            leads = leads.filter(insight__isnull=True)
        done = 0
        for lead in leads.order_by('-opportunity_score', '-created_at')[: opts['limit']]:
            insight = research_lead(lead, user=lead.workspace.owner)
            top = insight.top_service
            self.stdout.write(f"{lead.business_name}: {insight.provider}, score {insight.ai_score}, best fit {top['label'] if top else '-'}")
            done += 1
        self.stdout.write(self.style.SUCCESS(f"Researched {done} lead(s)."))
