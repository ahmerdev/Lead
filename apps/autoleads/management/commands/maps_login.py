from django.core.management.base import BaseCommand, CommandError

from apps.autoleads.maps_scraper import ScrapeError, login_session


class Command(BaseCommand):
    help = (
        "Open the Auto Lead Agent's own browser window so you can sign in to Google once (and solve any 'are you human' check). "
        "The login is saved in the agent's browser profile and used by every later run. Close the window when you are done."
    )

    def add_arguments(self, parser):
        parser.add_argument('--url', default='https://accounts.google.com/', help='Page to open first')

    def handle(self, *args, **opts):
        self.stdout.write('Opening the agent browser... sign in to Google, then close the window.')
        try:
            login_session(opts['url'])
        except ScrapeError as exc:
            raise CommandError(str(exc))
        self.stdout.write(self.style.SUCCESS('Done. The agent will reuse this login.'))
