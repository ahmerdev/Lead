"""Database backup pages. Only a superuser may use them: a backup holds EVERY user's data, so it is never offered to normal accounts."""
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import FileResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from . import backup
from .backup import BackupError


def _back():
    return redirect(f"{reverse('accounts:settings')}?tab=backup")


def superuser_only(view):
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.is_superuser:
            raise PermissionDenied('Only a super admin can manage backups.')
        return view(request, *args, **kwargs)
    return wrapper


@superuser_only
@require_POST
def backup_create_view(request):
    try:
        info = backup.create_backup(label=request.POST.get('label', ''), include_media=request.POST.get('include_media') == '1')
        messages.success(request, f"Backup created: {info['name']} ({info['size_label']}).")
    except BackupError as exc:
        messages.error(request, str(exc))
    return _back()


@superuser_only
@require_POST
def backup_import_view(request):
    upload = request.FILES.get('backup_file')
    if not upload:
        messages.error(request, 'Choose a backup (.zip) file first.')
        return _back()
    try:
        info = backup.save_import(upload)
        messages.success(request, f"Backup imported: {info['name']}. It is in the list now. Press Restore on it when you want to use it.")
    except BackupError as exc:
        messages.error(request, str(exc))
    return _back()


@superuser_only
@require_GET
def backup_download_view(request, name):
    try:
        path = backup.path_of(name)
    except BackupError as exc:
        messages.error(request, str(exc))
        return _back()
    response = FileResponse(open(path, 'rb'), as_attachment=True, filename=path.name, content_type='application/zip')
    response['Cache-Control'] = 'no-store'
    return response


@superuser_only
@require_POST
def backup_delete_view(request, name):
    try:
        backup.delete_backup(name)
        messages.success(request, 'Backup deleted.')
    except (BackupError, OSError) as exc:
        messages.error(request, str(exc) if isinstance(exc, BackupError) else 'The backup could not be deleted.')
    return _back()


@superuser_only
@require_POST
def backup_restore_view(request, name):
    if (request.POST.get('confirm') or '').strip() != 'RESTORE':
        messages.error(request, 'Nothing was restored. Type RESTORE to confirm.')
        return _back()
    try:
        result = backup.restore_backup(name, restore_media=request.POST.get('restore_media') == '1')
        extra = f" {result['media']} uploaded files were restored too." if result['media'] else ''
        messages.success(request, f"Backup restored. A safety copy of the data you had before is saved as {result['safety']}.{extra}")
    except BackupError as exc:
        messages.error(request, str(exc))
    return _back()
