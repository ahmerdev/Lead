"""The Media Library: every image a user uploads, kept in one folder per user (MEDIA_ROOT/library/u<id>/).

There is no database table on purpose: the files are the library. That keeps it independent from database restores
and means there is no migration to run. Everything here is per user, so nobody can see or touch another user's files.
"""
import os
import re
import time
from pathlib import Path

from django.conf import settings
from django.utils.text import get_valid_filename

ALLOWED_EXT = ('png', 'jpg', 'jpeg', 'webp', 'gif', 'ico')
MAX_BYTES = 8 * 1024 * 1024            # 8 MB per image
MAX_LIST = 400

# the first bytes of every real image type we accept (the file name alone is never trusted)
_MAGIC = (
    (b'\x89PNG\r\n\x1a\n', 'png'),
    (b'\xff\xd8\xff', 'jpg'),
    (b'GIF87a', 'gif'),
    (b'GIF89a', 'gif'),
    (b'\x00\x00\x01\x00', 'ico'),
)


class LibraryError(Exception):
    """A message that is safe to show to the user."""


def sniff(head):
    """The image type of the first bytes of a file, or '' when it is not an accepted image."""
    for magic, kind in _MAGIC:
        if head.startswith(magic):
            return kind
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'webp'
    return ''


def library_dir(user, create=False):
    path = Path(settings.MEDIA_ROOT) / 'library' / f'u{user.pk}'
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def public_url(user, name):
    return f"{settings.MEDIA_URL.rstrip('/')}/library/u{user.pk}/{name}"


def _human(n):
    if n >= 1024 * 1024:
        return f'{n / 1024 / 1024:.1f} MB'
    return f'{max(1, round(n / 1024))} KB'


def _dimensions(path):
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:
        return (0, 0)


def _asset(user, path):
    stat = path.stat()
    w, h = _dimensions(path)
    return {
        'name': path.name,
        'url': public_url(user, path.name),
        'ext': path.suffix.lstrip('.').lower(),
        'size': stat.st_size,
        'size_label': _human(stat.st_size),
        'width': w, 'height': h,
        'modified': int(stat.st_mtime),
    }


def list_assets(user, query='', limit=MAX_LIST):
    folder = library_dir(user)
    if not folder.is_dir():
        return []
    query = (query or '').strip().lower()
    files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lstrip('.').lower() in ALLOWED_EXT
             and (not query or query in p.name.lower())]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return [_asset(user, p) for p in files[:limit]]


def summary(user):
    folder = library_dir(user)
    files = [p for p in folder.iterdir() if p.is_file()] if folder.is_dir() else []
    total = sum(p.stat().st_size for p in files)
    return {'count': len(files), 'bytes': total, 'size_label': _human(total) if files else '0 KB'}


def safe_path(user, name):
    """The full path of one of the user's files. Anything that is not a plain file name inside the folder is refused."""
    name = os.path.basename(str(name or '').replace('\\', '/'))
    if not name or name.startswith('.'):
        raise LibraryError('That file was not found.')
    folder = library_dir(user).resolve()
    path = (folder / name).resolve()
    if path.parent != folder or not path.is_file():
        raise LibraryError('That file was not found.')
    return path


def _unique(folder, stem, ext):
    candidate = f'{stem}.{ext}'
    n = 2
    while (folder / candidate).exists():
        candidate = f'{stem}-{n}.{ext}'
        n += 1
    return candidate


def _clean_stem(raw):
    stem = Path(get_valid_filename(raw or '')).stem
    stem = re.sub(r'[^A-Za-z0-9._-]+', '-', stem).strip('.-_')[:80]
    return stem or f'image-{int(time.time())}'


def save_upload(user, upload):
    """Store one uploaded image. Raises LibraryError with a readable reason when it is not acceptable."""
    original = os.path.basename(getattr(upload, 'name', '') or '')
    ext = Path(original).suffix.lstrip('.').lower()
    if ext not in ALLOWED_EXT:
        raise LibraryError(f'"{original}": only PNG, JPG, WEBP, GIF or ICO images can be uploaded.')
    if upload.size > MAX_BYTES:
        raise LibraryError(f'"{original}" is too large (max {MAX_BYTES // 1024 // 1024} MB).')
    head = upload.read(16)
    upload.seek(0)
    kind = sniff(head)
    if not kind:
        raise LibraryError(f'"{original}" is not a real image file.')
    if kind == 'jpg' and ext == 'jpeg':
        kind = 'jpeg'
    folder = library_dir(user, create=True)
    name = _unique(folder, _clean_stem(original), ext)
    target = folder / name
    with open(target, 'wb') as out:
        for chunk in upload.chunks():
            out.write(chunk)
    return _asset(user, target)


def delete_assets(user, names):
    removed = 0
    for name in names:
        try:
            safe_path(user, name).unlink()
            removed += 1
        except (LibraryError, OSError):
            continue
    return removed


def rename_asset(user, old, new_stem):
    path = safe_path(user, old)
    stem = _clean_stem(new_stem)
    ext = path.suffix.lstrip('.').lower()
    target = path.with_name(f'{stem}.{ext}')
    if target.name == path.name:
        return _asset(user, path)
    if target.exists():
        raise LibraryError('A file with that name already exists.')
    path.rename(target)
    return _asset(user, target)
