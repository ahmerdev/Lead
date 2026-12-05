from pathlib import Path
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = (
        "Open a dedicated browser window for Muse AI so you can sign in once in an authorized session. "
        "The session is safely preserved in .browser_profile/muse for automated research tasks. "
        "Close the browser window when sign-in is complete."
    )

    def add_arguments(self, parser):
        parser.add_argument('--url', default='https://meta.ai', help="Starting URL to open for sign-in")

    def handle(self, *args, **options):
        url = options['url']
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise CommandError("Playwright is required. Run: pip install playwright && playwright install chromium")

        profile_dir = Path(settings.BASE_DIR) / '.browser_profile' / 'muse'
        profile_dir.mkdir(parents=True, exist_ok=True)

        self.stdout.write(f"Launching dedicated browser window for Muse at {url}...")
        self.stdout.write(self.style.WARNING("Sign in to your Muse / Meta account in the window, then simply close the browser."))

        with sync_playwright() as pw:
            context = pw.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir),
                headless=False,
                args=['--disable-blink-features=AutomationControlled', '--no-first-run', '--no-default-browser-check'],
            )
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(url)

            # Wait until user closes the browser
            while True:
                try:
                    if not context.pages:
                        break
                    context.pages[0].wait_for_timeout(1000)
                except Exception:
                    break

            try:
                context.close()
            except Exception:
                pass

        self.stdout.write(self.style.SUCCESS("Done. Your Muse session profile has been saved in .browser_profile/muse."))
