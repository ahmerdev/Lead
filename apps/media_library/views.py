import json

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from . import services
from .services import LibraryError


def _json(data, status=200):
    response = JsonResponse(data, status=status)
    response['Cache-Control'] = 'no-store'
    return response


@login_required
def index_view(request):
    assets = services.list_assets(request.user)
    return render(request, 'media_library/index.html', {
        'assets': assets, 'assets_json': json.dumps(assets).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026'),
        'stats': services.summary(request.user), 'max_mb': services.MAX_BYTES // 1024 // 1024,
    })


@login_required
@require_GET
def api_list(request):
    return _json({'assets': services.list_assets(request.user, request.GET.get('q', '')), 'stats': services.summary(request.user)})


@login_required
@require_POST
def api_upload(request):
    files = request.FILES.getlist('files') or request.FILES.getlist('file')
    if not files:
        return _json({'ok': False, 'error': 'Choose at least one image.'}, 400)
    saved, errors = [], []
    for upload in files[:20]:
        try:
            saved.append(services.save_upload(request.user, upload))
        except LibraryError as exc:
            errors.append(str(exc))
    status = 200 if saved else 400
    return _json({'ok': bool(saved), 'assets': saved, 'errors': errors, 'stats': services.summary(request.user)}, status)


@login_required
@require_POST
def api_delete(request):
    names = request.POST.getlist('names')
    removed = services.delete_assets(request.user, names)
    return _json({'ok': True, 'removed': removed, 'stats': services.summary(request.user)})


@login_required
@require_POST
def api_rename(request):
    try:
        asset = services.rename_asset(request.user, request.POST.get('name', ''), request.POST.get('new_name', ''))
    except LibraryError as exc:
        return _json({'ok': False, 'error': str(exc)}, 400)
    return _json({'ok': True, 'asset': asset})
