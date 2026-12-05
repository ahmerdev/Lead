from django.core.management.base import BaseCommand, CommandError

from apps.accounts import backup


class Command(BaseCommand):
    help = 'Make a database backup (.zip in the backups folder). Run it from a daily schedule (cron / Task Scheduler) for automatic backups.'

    def add_arguments(self, parser):
        parser.add_argument('--media', action='store_true', help='also include the uploaded files')
        parser.add_argument('--keep', type=int, default=14, help='keep only this many automatic backups (default 14)')

    def handle(self, *args, **opts):
        try:
            info = backup.create_backup(label='scheduled', include_media=opts['media'], kind='auto')
        except backup.BackupError as exc:
            raise CommandError(str(exc))
        removed = backup.prune(opts['keep'])
        self.stdout.write(self.style.SUCCESS(f"Backup saved: {info['name']} ({info['size_label']}). Old automatic backups removed: {removed}."))
