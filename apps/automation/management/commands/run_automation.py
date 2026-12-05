from django.core.management.base import BaseCommand

from apps.accounts.models import User
from apps.automation.discovery_runner import run_due_searches
from apps.automation.replies import check_replies
from apps.automation.services import process_due
from apps.livechat.services import notify_waiting_chats
from apps.marketing.services import send_batch as send_campaign_batch
from apps.social.services import publish_due_posts
from apps.website.services import audit_inbound_leads


class Command(BaseCommand):
    help = (
        "Run due daily lead searches, check mailboxes for replies, draft emails for approval and send approved/due emails. "
        "Schedule it every 15 minutes (cPanel Cron Jobs or Windows Task Scheduler)."
    )

    def add_arguments(self, parser):
        parser.add_argument('--send-only', action='store_true', help='Skip the reply check')
        parser.add_argument('--skip-discovery', action='store_true', help='Do not run the daily saved searches')
        parser.add_argument('--replies-only', action='store_true', help='Only check replies')
        parser.add_argument('--max', type=int, default=None, help='Maximum emails to send in this run')
        parser.add_argument('--ignore-window', action='store_true', help='Send outside the AUTOMATION_SEND_*_HOUR window')
        parser.add_argument('--pause', type=int, default=20, help='Seconds to wait between emails (default 20)')

    def handle(self, *args, **opts):
        if not opts['send_only'] and not opts['replies_only'] and not opts['skip_discovery']:
            totals = run_due_searches()
            if totals['searches']:
                self.stdout.write(
                    f"[discovery] ran {totals['searches']} search(es): {totals['found']} new leads, "
                    f"{totals['researched']} researched, {totals['enrolled']} enrolled, {totals['errors']} error(s)")
        if not opts['send_only'] and not opts['replies_only'] and not opts['skip_discovery']:
            # Auto Lead Agent: each due agent runs in its own background process, so email sending below is not delayed.
            from apps.autoleads.runner import due_agents, mark_stale_runs, spawn_run
            mark_stale_runs()
            for agent in due_agents():
                run, err = spawn_run(agent)
                if err:
                    self.stdout.write(self.style.WARNING(f'[autoleads] {agent.name}: {err}'))
                else:
                    self.stdout.write(f'[autoleads] started "{agent.name}" in the background (run {run.pk})')
        if not opts['send_only'] and not opts['replies_only']:
            audited = audit_inbound_leads()
            if audited:
                self.stdout.write(f"[website] audited {audited} website(s) sent by visitors")
        if not opts['send_only'] and not opts['replies_only']:
            posted = publish_due_posts()
            if posted['published'] or posted['failed']:
                self.stdout.write(f"[social] scheduled posts: {posted['published']} published, {posted['failed']} failed")
        if not opts['replies_only']:
            camp = send_campaign_batch(ignore_window=opts['ignore_window'], pause=opts['pause'])
            if camp['sent'] or camp['failed'] or camp['paused']:
                self.stdout.write(f"[marketing] campaign emails: sent {camp['sent']}, failed {camp['failed']}, skipped {camp['skipped']}, paused {camp['paused']}")
        if not opts['send_only'] and not opts['replies_only']:
            waiting = notify_waiting_chats()
            if waiting:
                self.stdout.write(f"[chat] emailed you about {waiting} live chat(s) waiting for an answer")
        if not opts['send_only']:
            # Replies first, so a lead who just answered is never emailed again in the same run.
            for user in User.objects.filter(owned_workspaces__sequences__isnull=False).distinct():
                stats = check_replies(user)
                if stats['error']:
                    self.stdout.write(self.style.WARNING(f"[replies] {user.email}: {stats['error']}"))
                else:
                    self.stdout.write(f"[replies] {user.email}: checked {stats['checked']}, new replies {stats['new_replies']}")
        if not opts['replies_only']:
            stats = process_due(max_emails=opts['max'], ignore_window=opts['ignore_window'], pause=opts['pause'])
            if stats['drafted']:
                self.stdout.write(f"[approval] {stats['drafted']} email(s) drafted and waiting for your approval")
            if stats['outside_window']:
                self.stdout.write('[send] outside the sending window, nothing sent (use --ignore-window to override)')
            else:
                self.stdout.write(
                    f"[send] sent {stats['sent']}, drafted for approval {stats['drafted']}, failed {stats['failed']}, "
                    f"stopped {stats['stopped']}, held by daily limit {stats['skipped_limit']}")
            for email in sorted(set(stats['blocked_users'])):
                self.stdout.write(self.style.WARNING(f"[send] {email}: email not set up or login rejected (Settings > Email)"))
