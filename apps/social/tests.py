"""Social & Ads tests. Meta is never contacted: requests.get/post are mocked."""
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import requests
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User, Workspace
from apps.accounts.services import get_user_settings

from . import meta, services
from .models import AdCampaign, MetaConnection, SocialPost

PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89'
       b'\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x9a\xa0\xa0\x00\x00\x00\x00IEND\xaeB`\x82')


_MEDIA = tempfile.mkdtemp(prefix='social-test-media-')
SETTINGS = '/accounts/settings/'   # Settings page; the Social Media connection lives on its ?tab=social


def tearDownModule():
    shutil.rmtree(_MEDIA, ignore_errors=True)


def resp(data, status=200):
    r = mock.Mock()
    r.status_code = status
    r.json.return_value = data
    return r


def make_user(email='owner@example.com'):
    user = User.objects.create_user(username=email.split('@')[0], email=email, password='x-test-pass', is_approved=True)
    ws = Workspace.objects.create(name='Avexia ' + email.split('@')[0], owner=user)
    return user, ws


def connect(ws, ig=True, ads=True):
    conn = MetaConnection(workspace=ws, page_id='111', ig_user_id='222' if ig else '', ad_account_id='act_333' if ads else '')
    conn.access_token = 'TOKEN-SECRET'
    conn.save()
    return conn


class MetaClientTests(TestCase):
    def test_token_is_sent_in_header_not_url(self):
        with mock.patch('apps.social.meta.requests.get', return_value=resp({'name': 'Page'})) as g:
            meta.call('GET', '111', 'TOKEN-SECRET', {'fields': 'name'})
        _, kw = g.call_args
        self.assertEqual(kw['headers']['Authorization'], 'Bearer TOKEN-SECRET')
        self.assertNotIn('TOKEN-SECRET', g.call_args[0][0])
        self.assertNotIn('access_token', kw['params'])
        self.assertTrue(kw['timeout'])

    def test_meta_error_is_translated(self):
        with mock.patch('apps.social.meta.requests.get', return_value=resp({'error': {'code': 190, 'message': 'bad'}}, 400)):
            with self.assertRaises(meta.MetaError) as ctx:
                meta.call('GET', '111', 'x')
        self.assertIn('token', str(ctx.exception))

    def test_network_failure_becomes_meta_error(self):
        with mock.patch('apps.social.meta.requests.get', side_effect=requests.ConnectionError('boom')):
            with self.assertRaises(meta.MetaError):
                meta.call('GET', '111', 'x')

    def test_no_token(self):
        with self.assertRaises(meta.MetaError):
            meta.call('GET', '111', '')


class ConnectionTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()
        self.client.force_login(self.user)

    def test_token_encrypted_and_kept_when_blank(self):
        self.client.post(SETTINGS, {'section': 'social', 'page_id': '111', 'access_token': 'TOKEN-SECRET', 'action': 'save'})
        conn = MetaConnection.objects.get(workspace=self.ws)
        self.assertNotIn('TOKEN-SECRET', conn.access_token_enc)
        self.assertEqual(conn.access_token, 'TOKEN-SECRET')
        self.client.post(SETTINGS, {'section': 'social', 'page_id': '111', 'ig_user_id': '222', 'access_token': '', 'action': 'save'})
        conn.refresh_from_db()
        self.assertEqual(conn.access_token, 'TOKEN-SECRET')
        self.assertEqual(conn.ig_user_id, '222')

    def test_token_never_rendered(self):
        connect(self.ws)
        html = self.client.get(SETTINGS + '?tab=social').content.decode()
        self.assertNotIn('TOKEN-SECRET', html)

    def test_ids_must_be_numeric_and_ad_account_normalised(self):
        r = self.client.post(SETTINGS, {'section': 'social', 'page_id': 'abc', 'action': 'save'})
        self.assertContains(r, 'numeric ID')
        self.client.post(SETTINGS, {'section': 'social', 'page_id': '1', 'ad_account_id': '999', 'access_token': 't', 'action': 'save'})
        self.assertEqual(MetaConnection.objects.get(workspace=self.ws).ad_account_id, 'act_999')

    def test_old_connection_address_redirects_to_settings(self):
        r = self.client.get(reverse('social:connection'))
        self.assertRedirects(r, SETTINGS + '?tab=social', fetch_redirect_response=False)

    def test_old_connection_address_still_accepts_posts(self):
        self.client.post(reverse('social:connection'), {'page_id': '777', 'access_token': 'tok', 'action': 'save'})
        self.assertEqual(MetaConnection.objects.get(workspace=self.ws).page_id, '777')

    def test_disconnect_removes_token_but_keeps_ids(self):
        connect(self.ws)
        self.client.post(SETTINGS, {'section': 'social', 'action': 'disconnect'})
        conn = MetaConnection.objects.get(workspace=self.ws)
        self.assertEqual(conn.access_token_enc, '')
        self.assertEqual(conn.page_id, '111')
        self.assertFalse(conn.ready_for_posts)

    def test_settings_social_tab_shows_status(self):
        connect(self.ws)
        html = self.client.get(SETTINGS + '?tab=social').content.decode()
        self.assertIn('Social Media Connections', html)
        self.assertIn('Connected', html)

    def test_test_button_reports_each_check(self):
        def fake_get(url, **kw):
            if url.endswith('/111'):
                return resp({'name': 'My Page', 'fan_count': 5})
            if url.endswith('/act_333'):
                return resp({'name': 'Acct', 'currency': 'USD', 'account_status': 1})
            return resp({'error': {'code': 190, 'message': 'x'}}, 400)
        with mock.patch('apps.social.meta.requests.get', side_effect=fake_get):
            r = self.client.post(SETTINGS, {'section': 'social', 'page_id': '111', 'ig_user_id': '222', 'ad_account_id': 'act_333',
                                                       'access_token': 'tok', 'action': 'test'})
        self.assertContains(r, 'My Page')
        self.assertContains(r, 'Problem')           # Instagram check failed
        conn = MetaConnection.objects.get(workspace=self.ws)
        self.assertFalse(conn.last_check_ok)


@override_settings(MEDIA_ROOT=_MEDIA)
class PostTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()
        self.client.force_login(self.user)

    def test_instagram_requires_image(self):
        r = self.client.post(reverse('social:post_add'), {'text': 'Hello', 'to_instagram': 'on', 'action': 'draft'})
        self.assertContains(r, 'need an image')
        self.assertEqual(SocialPost.objects.count(), 0)

    def test_hashtag_limit(self):
        text = ' '.join(f'#t{i}' for i in range(31))
        r = self.client.post(reverse('social:post_add'), {'text': text, 'to_facebook': 'on', 'action': 'draft'})
        self.assertContains(r, '30 hashtags')

    def test_must_choose_a_platform(self):
        r = self.client.post(reverse('social:post_add'), {'text': 'Hi', 'action': 'draft'})
        self.assertContains(r, 'Choose Facebook, Instagram or both')

    def test_save_draft_and_schedule(self):
        self.client.post(reverse('social:post_add'), {'text': 'Draft one', 'to_facebook': 'on', 'action': 'draft'})
        self.assertEqual(SocialPost.objects.get().status, 'DRAFT')
        when = (timezone.localtime() + timedelta(hours=2)).strftime('%Y-%m-%dT%H:%M')
        self.client.post(reverse('social:post_add'), {'text': 'Later', 'to_facebook': 'on', 'scheduled_at': when, 'action': 'schedule'})
        self.assertEqual(SocialPost.objects.get(text='Later').status, 'SCHEDULED')

    def test_schedule_requires_time_and_future(self):
        r = self.client.post(reverse('social:post_add'), {'text': 'x', 'to_facebook': 'on', 'action': 'schedule'})
        self.assertContains(r, 'Pick a date')
        past = (timezone.localtime() - timedelta(days=1)).strftime('%Y-%m-%dT%H:%M')
        r = self.client.post(reverse('social:post_add'), {'text': 'x', 'to_facebook': 'on', 'scheduled_at': past, 'action': 'schedule'})
        self.assertContains(r, 'future')

    def test_image_type_validated(self):
        bad = SimpleUploadedFile('x.gif', b'GIF89a', content_type='image/gif')
        r = self.client.post(reverse('social:post_add'), {'text': 'x', 'to_facebook': 'on', 'image': bad, 'action': 'draft'})
        self.assertContains(r, 'JPG or PNG')

    def test_publish_without_connection_fails_with_clear_message(self):
        post = SocialPost.objects.create(workspace=self.ws, text='Hi', to_facebook=True)
        self.client.post(reverse('social:post_publish', args=[post.pk]))
        post.refresh_from_db()
        self.assertEqual(post.status, 'FAILED')
        self.assertIn('Connect your Facebook Page', post.error)

    def test_publish_facebook_text_post(self):
        connect(self.ws)
        post = SocialPost.objects.create(workspace=self.ws, text='Hello world', to_facebook=True, link='https://x.pk')
        with mock.patch('apps.social.meta.requests.post', return_value=resp({'id': '111_9'})) as p:
            self.assertEqual(services.publish_post(post), 'PUBLISHED')
        post.refresh_from_db()
        self.assertEqual(post.fb_post_id, '111_9')
        self.assertTrue(p.call_args[0][0].endswith('/111/feed'))
        self.assertEqual(p.call_args[1]['data']['message'], 'Hello world')

    @override_settings(SITE_URL='https://lead.example.com')
    def test_publish_both_platforms_with_image(self):
        connect(self.ws)
        post = SocialPost.objects.create(workspace=self.ws, text='Both', to_facebook=True, to_instagram=True,
                                         image=SimpleUploadedFile('p.png', PNG, content_type='image/png'))
        calls = []

        def fake_post(url, **kw):
            calls.append((url, kw.get('data')))
            if url.endswith('/photos'):
                return resp({'post_id': '111_5'})
            if url.endswith('/222/media'):
                return resp({'id': 'C1'})
            return resp({'id': 'IG9'})
        with mock.patch('apps.social.meta.requests.post', side_effect=fake_post), \
                mock.patch('apps.social.meta.requests.get', return_value=resp({'status_code': 'FINISHED'})):
            self.assertEqual(services.publish_post(post), 'PUBLISHED')
        post.refresh_from_db()
        self.assertEqual((post.fb_post_id, post.ig_media_id), ('111_5', 'IG9'))
        photo = next(d for u, d in calls if u.endswith('/photos'))
        self.assertTrue(photo['url'].startswith('https://lead.example.com/media/social/'))

    def test_instagram_needs_public_url_not_localhost(self):
        connect(self.ws)
        post = SocialPost.objects.create(workspace=self.ws, text='Both', to_instagram=True, to_facebook=False,
                                         image=SimpleUploadedFile('p.png', PNG, content_type='image/png'))
        s = get_user_settings(self.user)
        s.public_base_url = 'http://localhost:8000'
        s.save()
        with mock.patch('apps.social.meta.requests.post') as p:
            self.assertEqual(services.publish_post(post), 'FAILED')
        p.assert_not_called()
        self.assertIn('Public site URL', post.error)

    @override_settings(SITE_URL='https://lead.example.com')
    def test_partial_when_instagram_fails(self):
        connect(self.ws)
        post = SocialPost.objects.create(workspace=self.ws, text='Both', to_facebook=True, to_instagram=True,
                                         image=SimpleUploadedFile('p.png', PNG, content_type='image/png'))

        def fake_post(url, **kw):
            if url.endswith('/photos'):
                return resp({'post_id': '111_5'})
            return resp({'error': {'code': 10, 'message': 'no permission'}}, 400)
        with mock.patch('apps.social.meta.requests.post', side_effect=fake_post):
            self.assertEqual(services.publish_post(post), 'PARTIAL')
        post.refresh_from_db()
        self.assertIn('Instagram', post.error)
        self.assertEqual(post.fb_post_id, '111_5')

    def test_published_post_cannot_be_edited_or_republished(self):
        connect(self.ws)
        post = SocialPost.objects.create(workspace=self.ws, text='Done', status='PUBLISHED')
        self.client.get(reverse('social:post_edit', args=[post.pk]))
        with mock.patch('apps.social.meta.requests.post') as p:
            self.client.post(reverse('social:post_publish', args=[post.pk]))
        p.assert_not_called()

    def test_scheduler_publishes_due_once(self):
        connect(self.ws)
        due = SocialPost.objects.create(workspace=self.ws, text='Due', to_facebook=True, status='SCHEDULED',
                                        scheduled_at=timezone.now() - timedelta(minutes=5))
        later = SocialPost.objects.create(workspace=self.ws, text='Later', to_facebook=True, status='SCHEDULED',
                                          scheduled_at=timezone.now() + timedelta(hours=1))
        with mock.patch('apps.social.meta.requests.post', return_value=resp({'id': '1_1'})) as p:
            self.assertEqual(services.publish_due_posts(), {'published': 1, 'failed': 0})
            self.assertEqual(services.publish_due_posts(), {'published': 0, 'failed': 0})
        self.assertEqual(p.call_count, 1)
        due.refresh_from_db(); later.refresh_from_db()
        self.assertEqual((due.status, later.status), ('PUBLISHED', 'SCHEDULED'))

    def test_scheduler_never_leaves_post_stuck(self):
        connect(self.ws)
        post = SocialPost.objects.create(workspace=self.ws, text='Due', to_facebook=True, status='SCHEDULED',
                                         scheduled_at=timezone.now() - timedelta(minutes=5))
        with mock.patch('apps.social.services.publish_post', side_effect=RuntimeError('boom')):
            self.assertEqual(services.publish_due_posts()['failed'], 1)
        post.refresh_from_db()
        self.assertEqual(post.status, 'FAILED')

    def test_other_users_cannot_touch_my_posts(self):
        post = SocialPost.objects.create(workspace=self.ws, text='Mine')
        other, _ = make_user('other@example.com')
        self.client.force_login(other)
        for name in ('post_edit', 'post_publish', 'post_unschedule', 'post_delete'):
            self.assertEqual(self.client.post(reverse(f'social:{name}', args=[post.pk])).status_code, 404, name)
        self.assertTrue(SocialPost.objects.filter(pk=post.pk).exists())

    def test_login_required(self):
        self.client.logout()
        for name in ('posts', 'ads', 'connection', 'post_add', 'ad_add', 'ideas'):
            r = self.client.get(reverse(f'social:{name}'))
            self.assertEqual(r.status_code, 302, name)

    def test_ideas_from_published_content(self):
        from apps.website.models import Service
        Service.objects.create(workspace=self.ws, title='Web Design', short_description='Fast sites.', is_published=True)
        data = self.client.get(reverse('social:ideas')).json()
        self.assertFalse(data['ai'])
        self.assertIn('Web Design', data['ideas'][0])

    def test_ai_ideas_fall_back_without_provider(self):
        from apps.website.models import Service
        Service.objects.create(workspace=self.ws, title='SEO', short_description='Rank higher.', is_published=True)
        with mock.patch('apps.ai_engine.llm.available_providers', return_value=[]):
            ideas, used = services.ai_ideas(self.user, self.ws, '', 2)
        self.assertFalse(used)
        self.assertTrue(ideas)

    def test_ai_ideas_used_when_available(self):
        with mock.patch('apps.ai_engine.llm.available_providers', return_value=['anthropic']), \
                mock.patch('apps.ai_engine.llm.generate_json', return_value=({'posts': ['One', 'Two']}, 'anthropic')):
            ideas, used = services.ai_ideas(self.user, self.ws, 'topic', 2)
        self.assertEqual((ideas, used), (['One', 'Two'], True))


def ad_data(**over):
    d = {'name': 'Launch', 'objective': 'OUTCOME_TRAFFIC', 'headline': 'Get a website', 'primary_text': 'We build fast sites.',
         'link_url': 'https://lead.example.com/site/x/', 'call_to_action': 'LEARN_MORE', 'daily_budget': '5', 'countries': 'pk, ae',
         'age_min': '21', 'age_max': '55', 'gender': '0'}
    d.update(over)
    return d


@override_settings(MEDIA_ROOT=_MEDIA)
class AdTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()
        self.client.force_login(self.user)

    def make_ad(self, **kw):
        defaults = dict(workspace=self.ws, name='Ad', headline='H', primary_text='T', link_url='https://x.pk', daily_budget=Decimal('7.50'), countries='PK')
        defaults.update(kw)
        return AdCampaign.objects.create(**defaults)

    def test_form_validation(self):
        for bad, msg in (({'daily_budget': '0'}, 'at least 1'), ({'countries': 'Pakistan'}, 'two-letter'),
                         ({'age_min': '10'}, 'between 18 and 65'), ({'age_min': '60', 'age_max': '30'}, 'between 18 and 65'),
                         ({'link_url': 'ftp://x'}, 'valid')):
            r = self.client.post(reverse('social:ad_add'), ad_data(**bad))
            self.assertContains(r, msg, msg_prefix=str(bad))
        self.assertEqual(AdCampaign.objects.count(), 0)

    def test_save_draft_normalises_countries_and_sends_nothing(self):
        with mock.patch('apps.social.meta.requests.post') as p:
            self.client.post(reverse('social:ad_add'), ad_data())
        p.assert_not_called()
        ad = AdCampaign.objects.get()
        self.assertEqual((ad.status, ad.countries), ('DRAFT', 'PK, AE'))

    def test_launch_creates_everything_paused_with_budget_in_minor_units(self):
        connect(self.ws)
        ad = self.make_ad()
        seen = []

        def fake_post(url, **kw):
            seen.append((url.rsplit('/', 1)[-1], kw['data']))
            return resp({'id': f'id{len(seen)}'})
        with mock.patch('apps.social.meta.requests.post', side_effect=fake_post):
            self.assertTrue(services.launch_ad(ad))
        ad.refresh_from_db()
        self.assertEqual(ad.status, 'PAUSED')
        self.assertEqual([s[0] for s in seen], ['campaigns', 'adsets', 'adcreatives', 'ads'])
        self.assertTrue(all(d.get('status', 'PAUSED') == 'PAUSED' for _, d in seen if 'status' in d))
        self.assertEqual(seen[1][1]['daily_budget'], 750)
        self.assertEqual(ad.meta_ad_id, 'id4')

    def test_launch_resumes_after_failure_without_duplicates(self):
        connect(self.ws)
        ad = self.make_ad()
        answers = [resp({'id': 'C'}), resp({'error': {'code': 100, 'message': 'bad targeting'}}, 400)]
        with mock.patch('apps.social.meta.requests.post', side_effect=answers):
            self.assertFalse(services.launch_ad(ad))
        ad.refresh_from_db()
        self.assertEqual((ad.status, ad.meta_campaign_id, ad.meta_adset_id), ('FAILED', 'C', ''))
        urls = []

        def fake_post(url, **kw):
            urls.append(url.rsplit('/', 1)[-1])
            return resp({'id': 'X' + str(len(urls))})
        with mock.patch('apps.social.meta.requests.post', side_effect=fake_post):
            self.assertTrue(services.launch_ad(ad))
        self.assertEqual(urls, ['adsets', 'adcreatives', 'ads'])      # campaign is NOT created twice

    def test_launch_without_ad_account_is_refused(self):
        connect(self.ws, ads=False)
        ad = self.make_ad()
        with mock.patch('apps.social.meta.requests.post') as p:
            self.assertFalse(services.launch_ad(ad))
        p.assert_not_called()
        self.assertIn('Ad account', ad.error)

    def test_go_live_needs_explicit_confirmation(self):
        connect(self.ws)
        ad = self.make_ad(status='PAUSED', meta_campaign_id='C', meta_adset_id='S', meta_ad_id='A')
        with mock.patch('apps.social.meta.requests.post') as p:
            self.client.post(reverse('social:ad_activate', args=[ad.pk]))
        p.assert_not_called()
        ad.refresh_from_db()
        self.assertEqual(ad.status, 'PAUSED')
        with mock.patch('apps.social.meta.requests.post', return_value=resp({'success': True})) as p:
            self.client.post(reverse('social:ad_activate', args=[ad.pk]), {'confirm': 'yes'})
        self.assertEqual(p.call_count, 3)
        ad.refresh_from_db()
        self.assertEqual(ad.status, 'ACTIVE')

    def test_cannot_go_live_before_created_on_meta(self):
        connect(self.ws)
        ad = self.make_ad()
        with mock.patch('apps.social.meta.requests.post') as p:
            self.client.post(reverse('social:ad_activate', args=[ad.pk]), {'confirm': 'yes'})
        p.assert_not_called()
        ad.refresh_from_db()
        self.assertEqual(ad.status, 'DRAFT')

    def test_pause_failure_keeps_status_active(self):
        connect(self.ws)
        ad = self.make_ad(status='ACTIVE', meta_campaign_id='C', meta_adset_id='S', meta_ad_id='A')
        with mock.patch('apps.social.meta.requests.post', side_effect=requests.ConnectionError('x')):
            self.client.post(reverse('social:ad_pause', args=[ad.pk]))
        ad.refresh_from_db()
        self.assertEqual(ad.status, 'ACTIVE')       # we never claim it is paused when Meta did not confirm
        self.assertTrue(ad.error)

    def test_running_ad_cannot_be_deleted_and_meta_ad_cannot_be_edited(self):
        ad = self.make_ad(status='ACTIVE', meta_campaign_id='C')
        self.client.post(reverse('social:ad_delete', args=[ad.pk]))
        self.assertTrue(AdCampaign.objects.filter(pk=ad.pk).exists())
        self.client.post(reverse('social:ad_edit', args=[ad.pk]), ad_data(name='Hacked'))
        ad.refresh_from_db()
        self.assertEqual(ad.name, 'Ad')

    def test_sync_results(self):
        connect(self.ws)
        ad = self.make_ad(status='ACTIVE', meta_campaign_id='C', meta_adset_id='S', meta_ad_id='A')
        with mock.patch('apps.social.meta.requests.get', return_value=resp({'data': [{'impressions': '1200', 'clicks': '34', 'spend': '4.56'}]})):
            self.assertTrue(services.sync_ad_results(ad))
        ad.refresh_from_db()
        self.assertEqual((ad.impressions, ad.clicks, ad.spend), (1200, 34, Decimal('4.56')))
        self.assertEqual(ad.ctr, Decimal('2.83') if isinstance(ad.ctr, Decimal) else 2.83)

    def test_other_users_cannot_control_my_ads(self):
        ad = self.make_ad(status='PAUSED', meta_campaign_id='C', meta_adset_id='S', meta_ad_id='A')
        other, _ = make_user('other@example.com')
        self.client.force_login(other)
        for name in ('ad_edit', 'ad_launch', 'ad_activate', 'ad_pause', 'ad_sync', 'ad_delete'):
            self.assertEqual(self.client.post(reverse(f'social:{name}', args=[ad.pk]), {'confirm': 'yes'}).status_code, 404, name)

    def test_pages_render(self):
        connect(self.ws)
        self.make_ad()
        SocialPost.objects.create(workspace=self.ws, text='Hello')
        for name in ('posts', 'ads', 'post_add', 'ad_add'):
            self.assertEqual(self.client.get(reverse(f'social:{name}')).status_code, 200, name)
        self.assertEqual(self.client.get(SETTINGS + '?tab=social').status_code, 200)
        self.assertContains(self.client.get(reverse('social:ads')), 'Create on Meta')
