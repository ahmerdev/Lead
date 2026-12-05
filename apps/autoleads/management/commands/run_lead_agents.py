from django.core.management.base import BaseCommand, CommandError

from apps.autoleads.maps_scraper import playwright_available
from apps.autoleads.models import LeadAgent
from apps.autoleads.runner import due_agents, mark_stale_runs, run_agent, run_agent_by_ids, spawn_run


class Command(BaseCommand):
    help = (
        "Auto Lead Agent: find proper leads on Google Maps. "
        "--agent ID runs one agent now; --due starts every agent that is due (each in its own background process); "
        "--due --inline runs them one after another in this process."
    )

    def add_arguments(self, parser):
        parser.add_argument('--agent', type=int, help='Run this agent now (blocking)')
        parser.add_argument('--run', type=int, help='Existing AgentRun id to fill in (used by the website button)')
        parser.add_argument('--due', action='store_true', help='Start every agent whose schedule is due')
        parser.add_argument('--inline', action='store_true', help='With --due: run in this process instead of starting background processes')
        parser.add_argument('--check', action='store_true', help='Only check that Playwright is installed')

    def handle(self, *args, **opts):
        if opts['check']:
            if playwright_available():
                self.stdout.write(self.style.SUCCESS('Playwright is installed. If runs fail, also run: playwright install chromium'))
            else:
                self.stdout.write(self.style.ERROR('Playwright is missing. Run: pip install playwright   then: playwright install chromium'))
            return

        mark_stale_runs()
        if opts['agent']:
            try:
                run = run_agent_by_ids(opts['agent'], opts.get('run'))
            except LeadAgent.DoesNotExist:
                raise CommandError(f"No agent with id {opts['agent']}")
            self._report(run)
            return

        if opts['due']:
            agents = due_agents()
            if not agents:
                self.stdout.write('[autoleads] no agent is due')
                return
            for agent in agents:
                if opts['inline']:
                    from apps.leads.email_verification import default_verifier
                    self._report(run_agent(agent, verifier=default_verifier))
                else:
                    run, err = spawn_run(agent)
                    if err:
                        self.stdout.write(self.style.WARNING(f'[autoleads] {agent.name}: {err}'))
                    else:
                        self.stdout.write(f'[autoleads] started "{agent.name}" in the background (run {run.pk})')
            return

        raise CommandError('Use --agent ID, --due or --check.')

    def _report(self, run):
        line = (f'[autoleads] "{run.agent.name}": scraped {run.scraped}, saved {run.saved}, duplicates {run.duplicates}, '
                f'skipped {run.skipped}, researched {run.researched}, enrolled {run.enrolled}')
        if run.error:
            self.stdout.write(self.style.WARNING(line + f' - {run.error}'))
        else:
            self.stdout.write(self.style.SUCCESS(line))
