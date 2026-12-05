from django.core.management.base import BaseCommand

from apps.automation.discovery_runner import run_due_searches


class Command(BaseCommand):
    help = "Run the saved lead searches that are due (once a day each), research the new leads and enrol them in their sequence."

    def add_arguments(self, parser):
        parser.add_argument('--workspace', type=int, default=None, help='Workspace id (default: all)')
        parser.add_argument('--force', action='store_true', help='Run every active search now, even if it ran today')

    def handle(self, *args, **opts):
        workspace = None
        if opts['workspace']:
            from apps.accounts.models import Workspace
            workspace = Workspace.objects.filter(pk=opts['workspace']).first()
        totals = run_due_searches(workspace=workspace, min_hours=0 if opts['force'] else 20)
        self.stdout.write(
            f"{totals['searches']} search(es) run: {totals['found']} new leads, {totals['researched']} researched, "
            f"{totals['enrolled']} enrolled, {totals['errors']} error(s)")
