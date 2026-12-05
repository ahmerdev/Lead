import json
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User, Workspace
from apps.crm.models import FollowUp
from apps.leads.models import Lead
from apps.website.models import SiteSettings

from . import services
from .models import ChatMessage, ChatSession


def make_user(email='owner@example.com'):
    user = User.objects.create_user(username=email.split('@')[0], email=email, password='x-test-pass', is_approved=True)
    ws = Workspace.objects.create(name='Avexia ' + email.split('@')[0], owner=user)
    return user, ws


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.user, self.ws = make_user()
        self.site = SiteSettings.objects.create(workspace=self.ws, is_published=True)
        self.slug = self.ws.slug

    def post(self, name, data, **kw):
        return self.client.post(reverse(f'chatapi:{name}', args=[self.slug]), json.dumps(data), content_type='application/json', **kw)

    def start(self, **over):
        data = {'name': 'Ali', 'email': 'ali@shop.pk', 'message': 'Do you build online stores?', 'page': '/site/x/'}
        data.update(over)
        return self.post('start', data)


class PublicChatTests(Base):
    def test_page_script_is_valid_javascript_not_html_escaped(self):
        """Regression: the slug/greeting were printed as &quot;...&quot; which broke the whole chat script."""
        import re
        html = self.client.get(reverse('site:home', args=[self.slug])).content.decode()
        m = re.search(r'var SLUG=(.*?),GREET=(.*?);', html)
        self.assertIsNotNone(m)
        self.assertNotIn('&quot;', m.group(0))
        self.assertEqual(json.loads(m.group(1)), self.slug)
        self.assertIn('Welcome', json.loads(m.group(2)))

    def test_greeting_with_quotes_and_tags_stays_safe(self):
        self.site.chat_greeting = 'Hi "friend" </script><b>x</b> & more'
        self.site.save()
        import re
        html = self.client.get(reverse('site:home', args=[self.slug])).content.decode()
        m = re.search(r'GREET=(.*?);', html)
        self.assertNotIn('</script><b>', m.group(1))
        self.assertEqual(json.loads(m.group(1)), 'Hi "friend" </script><b>x</b> & more')

    def test_start_creates_session_message_and_lead(self):
        r = self.start()
        self.assertEqual(r.status_code, 200)
        token = r.json()['token']
        s = ChatSession.objects.get(token=token)
        self.assertEqual(s.unread_owner, 1)
        self.assertEqual(s.messages.count(), 1)
        lead = Lead.objects.get(workspace=self.ws, email='ali@shop.pk')
        self.assertEqual((lead.status, lead.source), ('INTERESTED', 'INBOUND'))
        self.assertTrue(FollowUp.objects.filter(lead=lead).exists())
        self.assertEqual(s.lead_id, lead.pk)

    def test_start_without_email_makes_no_lead(self):
        self.start(email='')
        self.assertEqual(Lead.objects.count(), 0)
        self.assertEqual(ChatSession.objects.count(), 1)

    def test_email_given_later_creates_lead(self):
        token = self.start(email='').json()['token']
        self.post('send', {'token': token, 'message': 'my mail is below', 'email': 'late@x.com'})
        self.assertTrue(Lead.objects.filter(email='late@x.com').exists())

    def test_existing_lead_is_reused_not_duplicated(self):
        Lead.objects.create(workspace=self.ws, business_name='Old', email='ali@shop.pk', country='PK', industry='Other', status='CONTACTED')
        self.start()
        self.assertEqual(Lead.objects.filter(email='ali@shop.pk').count(), 1)
        self.assertEqual(Lead.objects.get(email='ali@shop.pk').status, 'REPLIED')

    def test_validation(self):
        self.assertEqual(self.start(message='   ').status_code, 400)
        self.assertEqual(self.start(email='not-an-email').status_code, 400)
        r = self.client.post(reverse('chatapi:start', args=[self.slug]), 'message=hi', content_type='application/x-www-form-urlencoded')
        self.assertEqual(r.status_code, 400)                       # must be JSON (blocks cross-site form posts)
        self.assertEqual(ChatSession.objects.count(), 0)

    def test_message_is_truncated_and_stored_as_text_not_html(self):
        token = self.start(message='<script>alert(1)</script>' + 'x' * 2000).json()['token']
        text = ChatSession.objects.get(token=token).messages.first().text
        self.assertEqual(len(text), 1000)

    def test_honeypot_creates_nothing(self):
        self.start(nickname='bot')
        self.assertEqual(ChatSession.objects.count(), 0)

    def test_rate_limit_on_new_chats(self):
        codes = [self.start().status_code for _ in range(8)]
        self.assertEqual(codes[:6], [200] * 6)
        self.assertEqual(codes[6], 429)

    def test_send_and_poll_only_return_my_session(self):
        t1 = self.start(email='a@a.com').json()['token']
        t2 = self.start(email='b@b.com', message='second visitor').json()['token']
        s1 = ChatSession.objects.get(token=t1)
        services.add_owner_message(s1, 'Yes we do!')
        poll = self.client.get(reverse('chatapi:poll', args=[self.slug]), {'token': t1, 'after': 0}).json()
        self.assertEqual([m['text'] for m in poll['messages']], ['Do you build online stores?', 'Yes we do!'])
        poll2 = self.client.get(reverse('chatapi:poll', args=[self.slug]), {'token': t2, 'after': 0}).json()
        self.assertEqual([m['who'] for m in poll2['messages']], ['visitor'])
        after = self.client.get(reverse('chatapi:poll', args=[self.slug]), {'token': t1, 'after': poll['messages'][0]['id']}).json()
        self.assertEqual(len(after['messages']), 1)

    def test_bad_token_and_other_workspace_token(self):
        other, other_ws = make_user('o2@example.com')
        SiteSettings.objects.create(workspace=other_ws, is_published=True)
        token = self.start().json()['token']
        self.assertEqual(self.client.get(reverse('chatapi:poll', args=[self.slug]), {'token': 'nope'}).status_code, 404)
        self.assertEqual(self.client.get(reverse('chatapi:poll', args=[other_ws.slug]), {'token': token}).status_code, 404)
        r = self.client.post(reverse('chatapi:send', args=[other_ws.slug]), json.dumps({'token': token, 'message': 'x'}), content_type='application/json')
        self.assertEqual(r.status_code, 404)

    def test_disabled_or_unpublished_site_has_no_chat(self):
        self.site.chat_enabled = False
        self.site.save()
        self.assertEqual(self.start().status_code, 404)
        self.site.chat_enabled, self.site.is_published = True, False
        self.site.save()
        self.assertEqual(self.start().status_code, 404)

    def test_closed_chat_reopens_on_new_visitor_message(self):
        token = self.start().json()['token']
        ChatSession.objects.filter(token=token).update(status='CLOSED')
        self.post('send', {'token': token, 'message': 'hello again'})
        self.assertEqual(ChatSession.objects.get(token=token).status, 'OPEN')

    def test_public_pages_include_the_bubble_only_when_enabled(self):
        url = reverse('site:home', args=[self.slug])
        self.assertContains(self.client.get(url), 'id="lcBtn"')
        self.site.chat_enabled = False
        self.site.save()
        self.assertNotContains(self.client.get(url), 'id="lcBtn"')


class DashboardChatTests(Base):
    def setUp(self):
        super().setUp()
        self.token = self.start().json()['token']
        self.session = ChatSession.objects.get(token=self.token)
        self.client.force_login(self.user)

    def test_inbox_renders_and_shows_unread_badge(self):
        r = self.client.get(reverse('livechat:inbox'))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['chat_unread'], 1)

    def test_sessions_api_and_reading_clears_unread(self):
        data = self.client.get(reverse('livechat:api_sessions')).json()
        self.assertEqual(data['unread'], 1)
        self.assertEqual(data['sessions'][0]['name'], 'Ali')
        self.client.get(reverse('livechat:api_messages', args=[self.session.pk]))
        self.session.refresh_from_db()
        self.assertEqual(self.session.unread_owner, 0)

    def test_owner_reply_reaches_visitor(self):
        r = self.client.post(reverse('livechat:api_reply', args=[self.session.pk]), json.dumps({'message': 'Yes! Tell me more.'}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 200)
        self.client.logout()
        poll = self.client.get(reverse('chatapi:poll', args=[self.slug]), {'token': self.token, 'after': 0}).json()
        self.assertEqual(poll['messages'][-1]['who'], 'owner')

    def test_empty_reply_rejected(self):
        r = self.client.post(reverse('livechat:api_reply', args=[self.session.pk]), json.dumps({'message': ' '}), content_type='application/json')
        self.assertEqual(r.status_code, 400)

    def test_close_and_reopen(self):
        url = reverse('livechat:api_status', args=[self.session.pk])
        self.assertEqual(self.client.post(url).json()['status'], 'CLOSED')
        self.assertEqual(self.client.post(url).json()['status'], 'OPEN')

    def test_other_owner_cannot_read_or_reply(self):
        other, _ = make_user('o3@example.com')
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse('livechat:api_messages', args=[self.session.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('livechat:api_reply', args=[self.session.pk]), json.dumps({'message': 'x'}),
                                          content_type='application/json').status_code, 404)
        self.assertEqual(self.client.get(reverse('livechat:api_sessions')).json()['sessions'], [])

    def test_delete_removes_chat_and_messages_but_keeps_the_lead(self):
        lead_id = self.session.lead_id
        r = self.client.post(reverse('livechat:api_delete', args=[self.session.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(ChatSession.objects.filter(pk=self.session.pk).exists())
        self.assertFalse(ChatMessage.objects.filter(session_id=self.session.pk).exists())
        if lead_id:
            self.assertTrue(Lead.objects.filter(pk=lead_id).exists())
        self.assertEqual(self.client.get(reverse('livechat:api_sessions')).json()['sessions'], [])

    def test_delete_needs_post_and_the_owner(self):
        url = reverse('livechat:api_delete', args=[self.session.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        other, _ = make_user('o4@example.com')
        self.client.force_login(other)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.assertTrue(ChatSession.objects.filter(pk=self.session.pk).exists())

    def test_clear_closed_only_removes_closed_chats(self):
        second = ChatSession.objects.get(token=self.start(name='Sara', email='sara@example.com', message='Hi there').json()['token'])
        self.client.post(reverse('livechat:api_status', args=[self.session.pk]))         # close the first one
        r = self.client.post(reverse('livechat:api_clear_closed'))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(ChatSession.objects.filter(pk=self.session.pk).exists())
        self.assertTrue(ChatSession.objects.filter(pk=second.pk).exists())

    def test_login_required(self):
        self.client.logout()
        for name, args in (('inbox', []), ('api_sessions', []), ('api_messages', [self.session.pk])):
            self.assertEqual(self.client.get(reverse(f'livechat:{name}', args=args)).status_code, 302, name)
        self.assertEqual(self.client.post(reverse('livechat:api_reply', args=[self.session.pk])).status_code, 302)


class NotificationTests(Base):
    def test_owner_is_emailed_once_after_a_minute(self):
        self.start()
        sender = mock.Mock()
        self.assertEqual(services.notify_waiting_chats(sender=sender), 0)                  # too fresh
        later = timezone.now() + timedelta(minutes=2)
        self.assertEqual(services.notify_waiting_chats(now=later, sender=sender), 1)
        self.assertEqual(services.notify_waiting_chats(now=later, sender=sender), 0)       # only once per waiting message
        self.assertIn('Do you build online stores?', sender.call_args[0][3])

    def test_owner_opted_out_gets_no_email(self):
        self.site.notify_owner = False
        self.site.save()
        self.start()
        sender = mock.Mock()
        services.notify_waiting_chats(now=timezone.now() + timedelta(minutes=2), sender=sender)
        sender.assert_not_called()
