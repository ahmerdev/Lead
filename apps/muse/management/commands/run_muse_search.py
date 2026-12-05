from django.core.management.base import BaseCommand, CommandError
from apps.muse.runner import run_inline
from apps.muse.models import MuseSearchRun


class Command(BaseCommand):
    help = "Execute an asynchronous or queued Muse search job by ID."

    def add_arguments(self, parser):
        parser.add_argument('--run', type=int, required=True, help="ID of MuseSearchRun to execute")

    def handle(self, *args, **options):
        run_id = options['run']
        try:
            run = MuseSearchRun.objects.get(id=run_id)
        except MuseSearchRun.DoesNotExist:
            raise CommandError(f"MuseSearchRun #{run_id} does not exist.")

        self.stdout.write(f"Executing Muse Search Run #{run_id} ({run.query.name})...")
        try:
            finished_run = run_inline(run_id)
            self.stdout.write(
                self.style.SUCCESS(
                    f"Run #{run_id} completed: {finished_run.qualified_count} qualified leads discovered."
                )
            )
        except Exception as exc:
            run.status = 'FAILED'
            run.error_message = str(exc)
            run.save(update_fields=['status', 'error_message'])
            raise CommandError(f"Run #{run_id} failed: {exc}")
