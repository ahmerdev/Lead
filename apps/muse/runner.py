"""Background execution runner for Muse AI Lead Finder.
Spawns detached background jobs, handles real-time logs, cancellation, and stale recovery.
Never blocks normal HTTP request loops.
"""
import logging
import os
import subprocess
import sys
from datetime import timedelta
from django.conf import settings
from django.utils import timezone

from apps.muse.models import MuseSearchQuery, MuseSearchRun
from apps.muse.services.discovery_engine import execute_search_job

log = logging.getLogger(__name__)

STALE_AFTER = timedelta(minutes=15)


def mark_stale_runs(workspace=None):
    """Mark runs that stopped updating as failed."""
    now = timezone.now()
    qs = MuseSearchRun.objects.filter(status='RUNNING', started_at__lt=now - STALE_AFTER)
    if workspace:
        qs = qs.filter(workspace=workspace)
    for run in qs:
        run.status = 'FAILED'
        run.finished_at = now
        run.error_message = run.error_message or 'The search job timed out or stopped unexpectedly.'
        run.save(update_fields=['status', 'finished_at', 'error_message'])


def spawn_search_run(query: MuseSearchQuery) -> tuple:
    """Spawns an asynchronous background worker process. Returns (run, error)."""
    mark_stale_runs(query.workspace)

    # Prevent concurrent running runs for same query
    active = query.runs.filter(status='RUNNING').first()
    if active:
        return None, 'This search query is already actively running.'

    run = MuseSearchRun.objects.create(
        query=query,
        workspace=query.workspace,
        status='RUNNING',
    )
    run.add_log(f"Queued background research job #{run.pk}")

    manage = os.path.join(str(settings.BASE_DIR), 'manage.py')
    cmd = [sys.executable, manage, 'run_muse_search', '--run', str(run.pk)]
    log_dir = os.path.join(str(settings.BASE_DIR), 'logs')

    try:
        os.makedirs(log_dir, exist_ok=True)
        log_file = open(os.path.join(log_dir, f'muse_run_{run.pk}.log'), 'ab')
        kwargs = {
            'stdout': log_file,
            'stderr': log_file,
            'stdin': subprocess.DEVNULL,
            'cwd': str(settings.BASE_DIR),
        }
        if os.name == 'nt':
            kwargs['creationflags'] = getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
        else:
            kwargs['start_new_session'] = True

        subprocess.Popen(cmd, **kwargs)
        run.add_log(f"Background worker process started (PID detached).")
    except Exception as exc:
        run.status = 'FAILED'
        run.finished_at = timezone.now()
        run.error_message = f"Failed to spawn background process: {exc}"
        run.save(update_fields=['status', 'finished_at', 'error_message'])
        return None, run.error_message

    return run, None


def stop_search_run(run_id: int) -> bool:
    """Cancels a running search job."""
    run = MuseSearchRun.objects.filter(id=run_id).first()
    if run and run.status == 'RUNNING':
        run.status = 'CANCELLED'
        run.finished_at = timezone.now()
        run.add_log("Job was manually cancelled by user.")
        run.save(update_fields=['status', 'finished_at'])
        return True
    return False


def run_inline(run_id: int) -> MuseSearchRun:
    """Synchronous execution used by CLI command and unit tests."""
    return execute_search_job(run_id)
