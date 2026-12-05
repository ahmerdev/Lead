"""Database backups (SQLite): create, list, download, delete, import and restore.

A backup is ONE .zip file kept in <project>/backups/ (never inside MEDIA, so it can never be served as a web file):

    manifest.json     what it is, when it was made, how big
    database.sqlite3  a consistent copy of the whole database (made with SQLite's own backup API)
    media/...         optional: the uploaded images and files

Only the safe SQLite backup API touches the live database, never a plain file copy, so a backup taken while users are
working is consistent, and a restore works on Windows too (the open database file is never replaced or deleted).
"""
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.db import connections
from django.utils import timezone

MANIFEST = 'manifest.json'
DB_MEMBER = 'database.sqlite3'
MEDIA_PREFIX = 'media/'
APP_ID = 'leadradar-ai'
NAME_RX = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.zip$')
MAX_UPLOAD = 1024 * 1024 * 1024            # 1 GB for an imported backup
MAX_UNPACKED = 3 * 1024 * 1024 * 1024      # refuse zip bombs


class BackupError(Exception):
    """A message that is safe to show to the user."""


def backup_dir():
    path = Path(getattr(settings, 'BACKUP_DIR', None) or (Path(settings.BASE_DIR) / 'backups'))
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path():
    cfg = settings.DATABASES['default']
    if 'sqlite3' not in cfg['ENGINE']:
        raise BackupError('Backups here work with the SQLite database only. Use your database provider\'s own backup tools.')
    return Path(cfg['NAME'])


def human(n):
    n = float(n)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return f'{n:.0f} {unit}' if unit == 'B' else f'{n:.1f} {unit}'
        n /= 1024


def _slug(label):
    s = re.sub(r'[^A-Za-z0-9]+', '-', label or '').strip('-')[:40]
    return s


def _sqlite_copy(src_path, dst_path):
    """A consistent copy of one SQLite file into another (works while the source is in use)."""
    src = sqlite3.connect(f'file:{Path(src_path).as_posix()}?mode=ro', uri=True, timeout=30)
    try:
        dst = sqlite3.connect(str(dst_path), timeout=30)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def _media_files():
    root = Path(settings.MEDIA_ROOT)
    if not root.is_dir():
        return []
    out = []
    for p in root.rglob('*'):
        if p.is_file():
            out.append(p)
    return out


def create_backup(label='', include_media=False, kind='manual'):
    """Make a new backup file and return its details."""
    src = db_path()
    if not src.is_file():
        raise BackupError('The database file was not found.')
    stamp = timezone.localtime().strftime('%Y%m%d-%H%M%S')
    tag = _slug(label)
    prefix = {'manual': 'backup', 'auto': 'auto', 'pre-restore': 'pre-restore'}.get(kind, 'backup')
    name = f'leadradar-{prefix}-{stamp}' + (f'-{tag}' if tag else '') + '.zip'
    target = backup_dir() / name
    n = 2
    while target.exists():                                  # two backups in the same second must never overwrite each other
        target = backup_dir() / (name[:-4] + f'-{n}.zip')
        n += 1
    tmp_dir = Path(tempfile.mkdtemp(prefix='lr-bk-', dir=str(backup_dir())))
    try:
        snap = tmp_dir / DB_MEMBER
        _sqlite_copy(src, snap)
        media = _media_files() if include_media else []
        manifest = {
            'app': APP_ID, 'format': 1, 'kind': kind, 'label': label.strip()[:80],
            'created_at': datetime.now().astimezone().isoformat(timespec='seconds'),
            'database_bytes': snap.stat().st_size, 'media_files': len(media),
        }
        with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            z.writestr(MANIFEST, json.dumps(manifest, indent=2))
            z.write(snap, DB_MEMBER)
            root = Path(settings.MEDIA_ROOT)
            for p in media:
                z.write(p, MEDIA_PREFIX + p.relative_to(root).as_posix())
    except BackupError:
        target.unlink(missing_ok=True)
        raise
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise BackupError(f'The backup could not be created: {exc}')
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return describe(target)


def describe(path):
    path = Path(path)
    stat = path.stat()
    info = {'name': path.name, 'size': stat.st_size, 'size_label': human(stat.st_size),
            'created': datetime.fromtimestamp(stat.st_mtime).astimezone(), 'kind': 'manual', 'label': '', 'media_files': 0, 'valid': True}
    try:
        with zipfile.ZipFile(path) as z:
            m = json.loads(z.read(MANIFEST).decode('utf-8'))
            if m.get('app') != APP_ID or DB_MEMBER not in z.namelist():
                raise ValueError('not ours')
        info.update(kind=m.get('kind', 'manual'), label=m.get('label', ''), media_files=int(m.get('media_files') or 0))
        if m.get('created_at'):
            try:
                info['created'] = datetime.fromisoformat(m['created_at'])
            except ValueError:
                pass
    except Exception:
        info['valid'] = False
    if path.name.startswith('leadradar-pre-restore'):
        info['kind'] = 'pre-restore'
    elif path.name.startswith('leadradar-imported'):
        info['kind'] = 'imported'
    return info


def list_backups():
    folder = backup_dir()
    items = [describe(p) for p in folder.iterdir() if p.is_file() and NAME_RX.match(p.name)]
    items.sort(key=lambda i: i['created'], reverse=True)
    return items


def summary():
    items = list_backups()
    total = sum(i['size'] for i in items)
    try:
        live = db_path().stat().st_size
    except (BackupError, OSError):
        live = 0
    last = items[0]['created'] if items else None
    return {'count': len(items), 'total_label': human(total), 'live_label': human(live) if live else '', 'last': last,
            'folder': str(backup_dir())}


def path_of(name):
    """The full path of a backup by its file name. Anything but a plain backup name inside the folder is refused."""
    name = os.path.basename(str(name or ''))
    if not NAME_RX.match(name):
        raise BackupError('That backup was not found.')
    p = (backup_dir() / name).resolve()
    if p.parent != backup_dir().resolve() or not p.is_file():
        raise BackupError('That backup was not found.')
    return p


def delete_backup(name):
    path_of(name).unlink()


def _check_zip(z):
    """Validate a backup zip and return its manifest. Raises BackupError for anything wrong or unsafe."""
    names = z.namelist()
    if MANIFEST not in names or DB_MEMBER not in names:
        raise BackupError('This file is not a LeadRadar backup.')
    try:
        manifest = json.loads(z.read(MANIFEST).decode('utf-8'))
    except Exception:
        raise BackupError('This file is not a LeadRadar backup.')
    if manifest.get('app') != APP_ID:
        raise BackupError('This file is not a LeadRadar backup.')
    total = 0
    for info in z.infolist():
        n = info.filename
        if n.startswith('/') or '..' in Path(n).parts or '\\' in n or ':' in n:
            raise BackupError('This backup contains an unsafe file name, so it was refused.')
        if n not in (MANIFEST, DB_MEMBER) and not n.startswith(MEDIA_PREFIX):
            raise BackupError('This backup contains files that do not belong in it, so it was refused.')
        total += info.file_size
    if total > MAX_UNPACKED:
        raise BackupError('This backup is too large to open safely.')
    return manifest


def _check_database(path):
    """The extracted database must be a healthy SQLite file with this project's tables."""
    try:
        con = sqlite3.connect(f'file:{Path(path).as_posix()}?mode=ro', uri=True, timeout=30)
        try:
            ok = con.execute('PRAGMA integrity_check').fetchone()
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            con.close()
    except sqlite3.Error:
        raise BackupError('The database inside this backup is damaged.')
    if not ok or ok[0] != 'ok':
        raise BackupError('The database inside this backup is damaged.')
    from django.contrib.auth import get_user_model
    needed = {'django_migrations', get_user_model()._meta.db_table}
    if not needed <= tables:
        raise BackupError('This backup does not look like a LeadRadar database.')


def save_import(upload):
    """Keep an uploaded backup in the list after checking it. Nothing is restored yet."""
    if upload.size > MAX_UPLOAD:
        raise BackupError('That file is too large (max 1 GB).')
    if not str(upload.name).lower().endswith('.zip'):
        raise BackupError('Choose a LeadRadar backup (.zip) file.')
    folder = backup_dir()
    tmp = folder / f'.incoming-{os.getpid()}-{int(timezone.now().timestamp())}.tmp'
    try:
        with open(tmp, 'wb') as out:
            for chunk in upload.chunks():
                out.write(chunk)
        try:
            with zipfile.ZipFile(tmp) as z:
                _check_zip(z)
                work = Path(tempfile.mkdtemp(prefix='lr-chk-', dir=str(folder)))
                try:
                    with z.open(DB_MEMBER) as src, open(work / DB_MEMBER, 'wb') as dst:
                        shutil.copyfileobj(src, dst)
                    _check_database(work / DB_MEMBER)
                finally:
                    shutil.rmtree(work, ignore_errors=True)
        except zipfile.BadZipFile:
            raise BackupError('This file is not a valid .zip backup.')
        stamp = timezone.localtime().strftime('%Y%m%d-%H%M%S')
        stem = _slug(Path(upload.name).stem)[:40]
        final = folder / (f'leadradar-imported-{stamp}' + (f'-{stem}' if stem else '') + '.zip')
        os.replace(tmp, final)
        return describe(final)
    finally:
        tmp.unlink(missing_ok=True)


def restore_backup(name, restore_media=True):
    """Replace the live database with the one inside a backup. A safety backup of the current data is made first."""
    path = path_of(name)
    dest = db_path()
    folder = backup_dir()
    work = Path(tempfile.mkdtemp(prefix='lr-rst-', dir=str(folder)))
    try:
        try:
            z = zipfile.ZipFile(path)
        except zipfile.BadZipFile:
            raise BackupError('This backup file is damaged.')
        with z:
            manifest = _check_zip(z)
            snap = work / DB_MEMBER
            with z.open(DB_MEMBER) as src, open(snap, 'wb') as out:
                shutil.copyfileobj(src, out)
            _check_database(snap)

            safety = create_backup(label='before restore', include_media=False, kind='pre-restore')

            connections.close_all()
            src = sqlite3.connect(str(snap), timeout=30)
            try:
                dst = sqlite3.connect(str(dest), timeout=60)
                try:
                    src.backup(dst)                      # overwrites the live data page by page; the file itself is never replaced
                finally:
                    dst.close()
            finally:
                src.close()
            connections.close_all()

            restored_media = 0
            if restore_media:
                root = Path(settings.MEDIA_ROOT).resolve()
                for info in z.infolist():
                    if info.is_dir() or not info.filename.startswith(MEDIA_PREFIX):
                        continue
                    rel = info.filename[len(MEDIA_PREFIX):]
                    target = (root / rel).resolve()
                    if root not in target.parents:
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(info) as s_, open(target, 'wb') as d_:
                        shutil.copyfileobj(s_, d_)
                    restored_media += 1
        try:
            call_command('migrate', interactive=False, verbosity=0)      # brings an older backup up to the current version
        except Exception:
            pass
        return {'safety': safety['name'], 'media': restored_media, 'created_at': manifest.get('created_at', '')}
    except BackupError:
        raise
    except sqlite3.Error as exc:
        raise BackupError(f'The restore failed and was stopped: {exc}')
    finally:
        shutil.rmtree(work, ignore_errors=True)


def prune(keep):
    """Keep only the newest `keep` automatic backups."""
    autos = [i for i in list_backups() if i['name'].startswith('leadradar-auto-')]
    removed = 0
    for item in autos[max(0, int(keep)):]:
        try:
            delete_backup(item['name'])
            removed += 1
        except BackupError:
            pass
    return removed
