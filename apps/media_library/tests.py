"""The Media Library: private per user, only real images, and nothing can reach outside the library folder."""
import json
import shutil
import tempfile
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User, Workspace

PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 64
JPG = b'\xff\xd8\xff\xe0' + b'0' * 64


def make_user(name):
    user = User.objects.create_user(username=name, email=f'{name}@example.com', password='x-test-pass', is_approved=True)
    Workspace.objects.create(name=f'{name} WS', owner=user)
    return user


class LibraryBase(TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        ov = override_settings(MEDIA_ROOT=self.tmp / 'media', MEDIA_URL='/media/')
        ov.enable()
        self.addCleanup(ov.disable)
        self.user = make_user('maker')
        self.other = make_user('someone')
        self.client.force_login(self.user)

    def upload(self, name='logo.png', data=PNG, client=None):
        return (client or self.client).post(reverse('media_library:api_upload'),
                                            {'files': SimpleUploadedFile(name, data, content_type='image/png')})

    def folder(self, user=None):
        return self.tmp / 'media' / 'library' / f'u{(user or self.user).pk}'


class LibraryAccessTests(LibraryBase):
    def test_everything_needs_a_login(self):
        self.client.logout()
        for name in ('index', 'api_list'):
            self.assertEqual(self.client.get(reverse(f'media_library:{name}')).status_code, 302, name)
        for name in ('api_upload', 'api_delete', 'api_rename'):
            self.assertEqual(self.client.post(reverse(f'media_library:{name}')).status_code, 302, name)

    def test_page_renders_and_is_in_the_menu(self):
        page = self.client.get(reverse('media_library:index'))
        self.assertContains(page, 'Media Library')
        self.assertContains(page, reverse('media_library:index'))          # the sidebar link

    def test_the_picker_is_on_every_logged_in_page(self):
        page = self.client.get(reverse('leads:list'))
        self.assertContains(page, 'LRMedia')
        self.assertContains(page, reverse('media_library:api_upload'))


class LibraryUploadTests(LibraryBase):
    def test_upload_stores_and_lists_the_image(self):
        r = self.upload('My Logo.png')
        self.assertEqual(r.status_code, 200)
        asset = r.json()['assets'][0]
        self.assertEqual(asset['ext'], 'png')
        self.assertTrue((self.folder() / asset['name']).is_file())
        self.assertTrue(asset['url'].startswith(f'/media/library/u{self.user.pk}/'))
        listing = self.client.get(reverse('media_library:api_list')).json()
        self.assertEqual([a['name'] for a in listing['assets']], [asset['name']])
        self.assertEqual(listing['stats']['count'], 1)

    def test_same_name_is_never_overwritten(self):
        a = self.upload('logo.png').json()['assets'][0]['name']
        b = self.upload('logo.png').json()['assets'][0]['name']
        self.assertNotEqual(a, b)
        self.assertEqual(len(list(self.folder().iterdir())), 2)

    def test_a_text_file_renamed_to_png_is_refused(self):
        r = self.upload('fake.png', b'this is not an image at all')
        self.assertEqual(r.status_code, 400)
        self.assertIn('not a real image', ' '.join(r.json()['errors']))
        self.assertFalse(self.folder().exists() and list(self.folder().iterdir()))

    def test_other_file_types_are_refused(self):
        for name in ('run.exe', 'page.html', 'drawing.svg', 'notes.txt'):
            self.assertEqual(self.upload(name, PNG).status_code, 400, name)

    def test_too_large_is_refused(self):
        r = self.upload('big.png', PNG + b'0' * (8 * 1024 * 1024))
        self.assertEqual(r.status_code, 400)
        self.assertIn('too large', ' '.join(r.json()['errors']))

    def test_no_file_gives_a_clear_error(self):
        r = self.client.post(reverse('media_library:api_upload'), {})
        self.assertEqual(r.status_code, 400)

    def test_a_good_file_still_goes_through_when_another_is_bad(self):
        r = self.client.post(reverse('media_library:api_upload'), {'files': [
            SimpleUploadedFile('ok.jpg', JPG), SimpleUploadedFile('bad.png', b'nope')]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()['assets']), 1)
        self.assertEqual(len(r.json()['errors']), 1)

    def test_search_filters_by_name(self):
        self.upload('banner.png')
        self.upload('team.png')
        found = self.client.get(reverse('media_library:api_list'), {'q': 'team'}).json()['assets']
        self.assertEqual([a['name'] for a in found], ['team.png'])


class LibraryPrivacyTests(LibraryBase):
    def test_users_only_see_their_own_images(self):
        self.upload('mine.png')
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse('media_library:api_list')).json()['assets'], [])

    def test_a_user_cannot_delete_or_rename_someone_elses_image(self):
        name = self.upload('mine.png').json()['assets'][0]['name']
        self.client.force_login(self.other)
        r = self.client.post(reverse('media_library:api_delete'), {'names': [name]})
        self.assertEqual(r.json()['removed'], 0)
        r = self.client.post(reverse('media_library:api_rename'), {'name': name, 'new_name': 'taken'})
        self.assertEqual(r.status_code, 400)
        self.assertTrue((self.folder() / name).is_file())

    def test_names_cannot_reach_outside_the_folder(self):
        self.upload('mine.png')
        secret = self.tmp / 'media' / 'secret.txt'
        secret.write_text('keep me')
        other_file = self.folder(self.other)
        other_file.mkdir(parents=True)
        (other_file / 'theirs.png').write_bytes(PNG)
        for sneaky in ('../../secret.txt', '..\\..\\secret.txt', f'../u{self.other.pk}/theirs.png', '/etc/passwd', '.hidden'):
            self.client.post(reverse('media_library:api_delete'), {'names': [sneaky]})
            r = self.client.post(reverse('media_library:api_rename'), {'name': sneaky, 'new_name': 'x'})
            self.assertEqual(r.status_code, 400, sneaky)
        self.assertTrue(secret.is_file())
        self.assertTrue((other_file / 'theirs.png').is_file())


class LibraryManageTests(LibraryBase):
    def test_delete_many(self):
        a = self.upload('a.png').json()['assets'][0]['name']
        b = self.upload('b.png').json()['assets'][0]['name']
        r = self.client.post(reverse('media_library:api_delete'), {'names': [a, b]})
        self.assertEqual(r.json()['removed'], 2)
        self.assertEqual(r.json()['stats']['count'], 0)

    def test_rename_keeps_the_extension_and_refuses_a_taken_name(self):
        self.upload('a.png')
        self.upload('b.png')
        r = self.client.post(reverse('media_library:api_rename'), {'name': 'a.png', 'new_name': 'Brand Logo'})
        self.assertEqual(r.json()['asset']['name'], 'Brand_Logo.png')
        r = self.client.post(reverse('media_library:api_rename'), {'name': 'b.png', 'new_name': 'Brand Logo'})
        self.assertEqual(r.status_code, 400)

    def test_the_page_lists_what_was_uploaded(self):
        self.upload('banner.png')
        page = self.client.get(reverse('media_library:index'))
        self.assertContains(page, 'banner.png')
        data = json.loads(page.content.decode().split('id="ml-data" type="application/json">')[1].split('</script>')[0])
        self.assertEqual(data[0]['name'], 'banner.png')
