"""Database backups: only a super admin can use them, and a restore really brings the old data back."""
import io
import shutil
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts import backup
from apps.accounts.models import User, Workspace


def make_user(name, superuser=False):
    user = User.objects.create_user(username=name, email=f'{name}@example.com', password='x-test-pass', is_approved=True)
    if superuser:
        user.is_superuser = True
        user.is_staff = True
        user.save()
    Workspace.objects.create(name=f'{name} WS', owner=user)
    return user


class BackupBase(TestCase):
    """A small real SQLite file stands in for the live database (the test database lives in memory and cannot be copied)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        ov = override_settings(BACKUP_DIR=self.tmp / 'backups', MEDIA_ROOT=self.tmp / 'media')
        ov.enable()
        self.addCleanup(ov.disable)
        self.db = self.tmp / 'live.sqlite3'
        con = sqlite3.connect(self.db)
        con.execute('create table django_migrations (id integer primary key, app text, name text)')
        con.execute('create table accounts_user (id integer primary key, name text)')
        con.execute("insert into accounts_user (name) values ('alice')")
        con.commit()
        con.close()
        for target, value in (('db_path', self.db), ):
            p = mock.patch.object(backup, target, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        for target in ('connections', 'call_command'):
            p = mock.patch.object(backup, target)
            p.start()
            self.addCleanup(p.stop)
        self.admin = make_user('boss', superuser=True)
        self.normal = make_user('worker')

    def names(self):
        con = sqlite3.connect(self.db)
        rows = [r[0] for r in con.execute('select name from accounts_user order by id')]
        con.close()
        return rows

    def add_row(self, name):
        con = sqlite3.connect(self.db)
        con.execute('insert into accounts_user (name) values (?)', (name,))
        con.commit()
        con.close()


class BackupAccessTests(BackupBase):
    def urls(self):
        return [reverse('accounts:backup_create'), reverse('accounts:backup_import'),
                reverse('accounts:backup_delete', args=['x.zip']), reverse('accounts:backup_restore', args=['x.zip'])]

    def test_logged_out_is_sent_to_login(self):
        for url in self.urls():
            self.assertEqual(self.client.post(url).status_code, 302, url)
        self.assertEqual(self.client.get(reverse('accounts:backup_download', args=['x.zip'])).status_code, 302)

    def test_normal_user_is_refused_everywhere(self):
        self.client.force_login(self.normal)
        for url in self.urls():
            self.assertEqual(self.client.post(url).status_code, 403, url)
        self.assertEqual(self.client.get(reverse('accounts:backup_download', args=['x.zip'])).status_code, 403)
        self.assertFalse(list(backup.backup_dir().glob('*.zip')))

    def test_normal_user_does_not_see_the_tab(self):
        self.client.force_login(self.normal)
        page = self.client.get(reverse('accounts:settings'), {'tab': 'backup'})
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, 'Create backup now')
        self.assertNotContains(page, 'Database Backup')

    def test_super_admin_sees_the_tab(self):
        self.client.force_login(self.admin)
        page = self.client.get(reverse('accounts:settings'), {'tab': 'backup'})
        self.assertContains(page, 'Create backup now')
        self.assertContains(page, 'No backups yet')

    def test_destructive_actions_need_post(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('accounts:backup_delete', args=['x.zip'])).status_code, 405)
        self.assertEqual(self.client.get(reverse('accounts:backup_restore', args=['x.zip'])).status_code, 405)


class BackupFlowTests(BackupBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def create(self, **extra):
        self.client.post(reverse('accounts:backup_create'), {'label': 'first', **extra})
        files = sorted(backup.backup_dir().glob('*.zip'))
        self.assertTrue(files)
        return files[-1]

    def test_create_makes_a_valid_zip(self):
        path = self.create()
        with zipfile.ZipFile(path) as z:
            self.assertIn('manifest.json', z.namelist())
            self.assertIn('database.sqlite3', z.namelist())
        item = backup.list_backups()[0]
        self.assertTrue(item['valid'])
        self.assertEqual(item['label'], 'first')

    def test_media_is_only_included_when_asked(self):
        media = Path(backup.settings.MEDIA_ROOT) / 'library' / 'u1'
        media.mkdir(parents=True)
        (media / 'logo.png').write_bytes(b'\x89PNG\r\n\x1a\n123')
        plain = self.create()
        with zipfile.ZipFile(plain) as z:
            self.assertFalse([n for n in z.namelist() if n.startswith('media/')])
        for f in backup.backup_dir().glob('*.zip'):
            f.unlink()
        full = self.create(include_media='1')
        with zipfile.ZipFile(full) as z:
            self.assertIn('media/library/u1/logo.png', z.namelist())

    def test_download_sends_the_file_as_an_attachment(self):
        path = self.create()
        r = self.client.get(reverse('accounts:backup_download', args=[path.name]))
        self.assertEqual(r.status_code, 200)
        self.assertIn('attachment', r['Content-Disposition'])
        self.assertEqual(b''.join(r.streaming_content)[:2], b'PK')

    def test_download_of_an_unknown_name_is_refused(self):
        r = self.client.get(reverse('accounts:backup_download', args=['live.sqlite3']))
        self.assertEqual(r.status_code, 302)

    def test_restore_brings_the_old_data_back_and_keeps_a_safety_copy(self):
        path = self.create()
        self.add_row('bob')
        self.assertEqual(self.names(), ['alice', 'bob'])
        self.client.post(reverse('accounts:backup_restore', args=[path.name]), {'confirm': 'RESTORE'})
        self.assertEqual(self.names(), ['alice'])
        self.assertTrue([i for i in backup.list_backups() if i['kind'] == 'pre-restore'])

    def test_restore_needs_the_confirmation_word(self):
        path = self.create()
        self.add_row('bob')
        self.client.post(reverse('accounts:backup_restore', args=[path.name]), {'confirm': 'yes'})
        self.assertEqual(self.names(), ['alice', 'bob'])

    def test_a_safety_copy_can_undo_a_restore(self):
        first = self.create()
        self.add_row('bob')
        self.client.post(reverse('accounts:backup_restore', args=[first.name]), {'confirm': 'RESTORE'})
        safety = [i for i in backup.list_backups() if i['kind'] == 'pre-restore'][0]
        self.client.post(reverse('accounts:backup_restore', args=[safety['name']]), {'confirm': 'RESTORE'})
        self.assertEqual(self.names(), ['alice', 'bob'])

    def test_delete_removes_the_file(self):
        path = self.create()
        self.client.post(reverse('accounts:backup_delete', args=[path.name]))
        self.assertFalse(path.exists())

    def test_import_adds_a_valid_backup_but_changes_no_data(self):
        path = self.create()
        data = path.read_bytes()
        self.add_row('bob')
        upload = io.BytesIO(data)
        upload.name = 'from-another-pc.zip'
        self.client.post(reverse('accounts:backup_import'), {'backup_file': upload})
        self.assertTrue([i for i in backup.list_backups() if i['kind'] == 'imported'])
        self.assertEqual(self.names(), ['alice', 'bob'])

    def test_import_refuses_files_that_are_not_backups(self):
        for name, data in (('notes.txt', b'hello'), ('fake.zip', b'not really a zip')):
            upload = io.BytesIO(data)
            upload.name = name
            self.client.post(reverse('accounts:backup_import'), {'backup_file': upload})
        bad = io.BytesIO()
        with zipfile.ZipFile(bad, 'w') as z:
            z.writestr('hello.txt', 'hi')
        bad.name = 'other.zip'
        bad.seek(0)
        self.client.post(reverse('accounts:backup_import'), {'backup_file': bad})
        self.assertFalse(list(backup.backup_dir().glob('*.zip')))

    def test_import_refuses_unsafe_paths_inside_the_zip(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('manifest.json', '{"app": "leadradar-ai"}')
            z.writestr('database.sqlite3', 'x')
            z.writestr('../evil.txt', 'x')
        buf.name = 'evil.zip'
        buf.seek(0)
        self.client.post(reverse('accounts:backup_import'), {'backup_file': buf})
        self.assertFalse(list(backup.backup_dir().glob('*.zip')))
        self.assertFalse((self.tmp / 'evil.txt').exists())

    def test_names_cannot_leave_the_backup_folder(self):
        for bad in ('../live.sqlite3', 'a/b.zip', '..\\x.zip', 'live.sqlite3', ''):
            with self.assertRaises(backup.BackupError):
                backup.path_of(bad)

    def test_old_automatic_backups_are_pruned(self):
        for stamp in ('20260101-000001', '20260101-000002', '20260101-000003'):
            with zipfile.ZipFile(backup.backup_dir() / f'leadradar-auto-{stamp}.zip', 'w') as z:
                z.writestr('manifest.json', '{"app": "leadradar-ai", "kind": "auto"}')
                z.writestr('database.sqlite3', 'x')
        self.assertEqual(backup.prune(keep=1), 2)
