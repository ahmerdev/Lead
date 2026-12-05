"""Email marketing tests. No mail is ever sent: the sender is a mock."""
from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User, Workspace
from apps.accounts.services import MailerError, get_user_settings
from apps.automation.models import Enrollment, Sequence, Suppression
from apps.leads.models import Lead
from apps.website.models import SiteSettings

from . import services
from .models import CampaignRecipient, EmailCampaign


def make_user(email='owner@example.com'):
    user = User.objects.create_user(username=email.split('@')[0], email=email, password='x-test-pass', is_approved=True)
    ws = Workspace.objects.create(name='Avexia ' + email.split('@')[0], owner=user)
    s = get_user_settings(user)
    s.smtp_host, s.smtp_username, s.smtp_password, s.public_base_url = 'smtp.x.com', 'me@x.com', 'pw', 'https://lead.example.com'
    s.email_footer = 'Avexia Digital, Karachi'
    s.postal_address = '12 Example Road, Karachi 75500, Pakistan'
    s.save()
    return user, ws


def lead(ws, name, email, country='Pakistan', city='Karachi', industry='Restaurant', status='NEW', score=50):
    return Lead.objects.create(workspace=ws, business_name=name, email=email, country=country, city=city, industry=industry,
                               status=status, opportunity_score=score)


NOON = timezone.now().replace(hour=12, minute=0)


class Base(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()
        SiteSettings.objects.create(workspace=self.ws, is_published=True)
        self.client.force_login(self.user)

    def campaign(self, **kw):
        d = dict(workspace=self.ws, name='Launch', subject='Hello {{business_name}}', body='Hi {{first_name}}, see {{website_link}}',
                 statuses='NEW,CONTACTED', confirmed_lawful=True, daily_limit=50)
        d.update(kw)
        return EmailCampaign.objects.create(**d)

    def go(self, c):
        """Approve then start, the way the owner does. Returns start_campaign's (ok, message)."""
        ok, msg = services.approve_campaign(c, self.user, confirm_lawful=True, confirm_reviewed=True, confirm_regional=True)
        assert ok, msg
        c.refresh_from_db()
        return services.start_campaign(c)


class AudienceTests(Base):
    def test_filters(self):
        lead(self.ws, 'A', 'a@a.pk')
        lead(self.ws, 'B', 'b@b.ae', country='United Arab Emirates', city='Dubai', industry='Dental')
        lead(self.ws, 'C', 'c@c.pk', score=10)
        lead(self.ws, 'D', '', )                                        # no email
        lead(self.ws, 'E', 'e@e.pk', status='REPLIED')                  # in conversation
        lead(self.ws, 'F', 'f@f.pk', status='WON')
        n = lambda **f: services.audience_summary(self.ws, **f)[0]
        self.assertEqual(n(), 3)
        self.assertEqual(n(countries='pakistan'), 2)
        self.assertEqual(n(cities='Dubai'), 1)
        self.assertEqual(n(industries=['Dental']), 1)
        self.assertEqual(n(min_score=40), 2)
        self.assertEqual(n(statuses=['REPLIED', 'WON']), 3)             # stop-stages are never allowed: falls back to defaults

    def test_dedupes_addresses_and_removes_suppressed(self):
        lead(self.ws, 'A', 'same@x.com')
        lead(self.ws, 'A2', 'SAME@x.com')
        lead(self.ws, 'B', 'gone@x.com')
        Suppression.objects.create(workspace=self.ws, email='gone@x.com')
        self.assertEqual(services.audience_summary(self.ws)[0], 1)

    def test_skips_leads_in_active_sequence_only_when_asked(self):
        a = lead(self.ws, 'A', 'a@a.pk')
        seq = Sequence.objects.create(workspace=self.ws, name='S')
        Enrollment.objects.create(sequence=seq, lead=a, status='ACTIVE')
        self.assertEqual(services.audience_summary(self.ws, skip_in_sequences=True)[0], 0)
        self.assertEqual(services.audience_summary(self.ws, skip_in_sequences=False)[0], 1)

    def test_only_my_workspace(self):
        other, other_ws = make_user('o2@example.com')
        lead(other_ws, 'Theirs', 't@t.com')
        self.assertEqual(services.audience_summary(self.ws)[0], 0)


class StartTests(Base):
    def approve(self, c, lawful=True, reviewed=True, regional=True):
        return services.approve_campaign(c, self.user, confirm_lawful=lawful, confirm_reviewed=reviewed, confirm_regional=regional)

    @override_settings(SITE_URL='')          # the .env SITE_URL is a valid fallback for the public address; this test is about having none
    def test_approval_requires_confirmation_smtp_url_postal_and_audience(self):
        lead(self.ws, 'A', 'a@a.pk')
        c = self.campaign(confirmed_lawful=False)
        ok, msg = self.approve(c, lawful=False)
        self.assertFalse(ok)
        self.assertIn('Tick the box', msg)
        self.assertFalse(self.approve(c, reviewed=False)[0])
        s = get_user_settings(self.user)
        s.public_base_url = ''
        s.save()
        self.assertIn('unsubscribe link', self.approve(c)[1])
        s.public_base_url = 'https://lead.example.com'
        s.postal_address = ''
        s.save()
        self.assertIn('postal address', self.approve(c)[1])
        s.postal_address = '1 Road'
        s.smtp_host = ''
        s.save()
        self.assertIn('Email is not set up', self.approve(c)[1])
        self.assertEqual(c.status, 'DRAFT')
        self.assertIsNone(c.approved_at)

    def test_start_freezes_audience_and_cannot_start_twice(self):
        lead(self.ws, 'A', 'a@a.pk')
        lead(self.ws, 'B', 'b@b.pk')
        c = self.campaign()
        self.assertTrue(self.go(c)[0])
        self.assertEqual(c.recipients.count(), 2)
        self.assertEqual(c.status, 'SENDING')
        lead(self.ws, 'Late', 'late@l.pk')
        self.assertFalse(services.start_campaign(c)[0])
        self.assertEqual(c.recipients.count(), 2)

    def test_no_audience_blocks_approval(self):
        c = self.campaign()
        ok, msg = self.approve(c)
        self.assertFalse(ok)
        self.assertIn('No lead matches', msg)


class SendingTests(Base):
    def setUp(self):
        super().setUp()
        for i in range(6):
            lead(self.ws, f'Biz {i}', f'b{i}@biz.pk', score=90 - i)

    def started(self, **kw):
        c = self.campaign(**kw)
        self.assertTrue(self.go(c)[0])
        return c

    def test_daily_limit_and_per_run_cap(self):
        c = self.started(daily_limit=4)
        sender = mock.Mock()
        st = services.send_batch(now=NOON, sender=sender, ignore_window=True, max_emails=3)
        self.assertEqual(st['sent'], 3)
        st = services.send_batch(now=NOON, sender=sender, ignore_window=True, max_emails=3)
        self.assertEqual(st['sent'], 1)                                  # 4 per day in total
        self.assertEqual(sender.call_count, 4)
        self.assertEqual(c.recipients.filter(status='PENDING').count(), 2)
        st = services.send_batch(now=NOON + timedelta(days=1), sender=sender, ignore_window=True)
        self.assertEqual(st['sent'], 2)
        c.refresh_from_db()
        self.assertEqual(c.status, 'DONE')

    def test_email_content_has_unsubscribe_footer_and_tracked_link(self):
        c = self.started()
        sender = mock.Mock()
        services.send_batch(now=NOON, sender=sender, ignore_window=True, max_emails=1)
        args, kwargs = sender.call_args
        user, to, subject, body = args
        rec = c.recipients.get(email=to)
        self.assertEqual(subject, f'Hello {rec.lead.business_name}')
        self.assertIn(f'https://lead.example.com/m/u/{rec.token}/', body)
        self.assertIn(f'https://lead.example.com/m/c/{rec.token}/', body)
        self.assertIn('Avexia Digital, Karachi', body)
        self.assertIn(f'<https://lead.example.com/m/u/{rec.token}/>', kwargs['headers']['List-Unsubscribe'])
        self.assertEqual(kwargs['headers']['List-Unsubscribe-Post'], 'List-Unsubscribe=One-Click')

    def test_lead_moves_to_contacted_and_activity_logged(self):
        self.started()
        services.send_batch(now=NOON, sender=mock.Mock(), ignore_window=True, max_emails=1)
        sent = CampaignRecipient.objects.get(status='SENT')
        sent.lead.refresh_from_db()
        self.assertEqual(sent.lead.status, 'CONTACTED')
        self.assertTrue(sent.lead.crm_activities.filter(activity_type='EMAIL_SENT').exists())

    def test_send_window_respected(self):
        self.started()
        sender = mock.Mock()
        night = timezone.localtime().replace(hour=3, minute=0)
        st = services.send_batch(now=night, sender=sender)
        self.assertTrue(st['outside_window'])
        sender.assert_not_called()

    def test_unsubscribed_or_replied_between_start_and_send_are_skipped(self):
        c = self.started()
        r = c.recipients.order_by('id').first()
        Suppression.objects.create(workspace=self.ws, email=r.email)
        r2 = c.recipients.order_by('id')[1]
        Lead.objects.filter(pk=r2.lead_id).update(status='REPLIED')
        sender = mock.Mock()
        st = services.send_batch(now=NOON, sender=sender, ignore_window=True, max_emails=20)
        self.assertEqual(st['skipped'], 2)
        self.assertEqual(sender.call_count, 4)
        self.assertNotIn(r.email, [c_[0][1] for c_ in sender.call_args_list])

    def test_auth_failure_pauses_campaign(self):
        c = self.started()
        sender = mock.Mock(side_effect=MailerError('Your mail provider rejected the username/password.'))
        st = services.send_batch(now=NOON, sender=sender, ignore_window=True)
        c.refresh_from_db()
        self.assertEqual(c.status, 'PAUSED')
        self.assertEqual(sender.call_count, 1)
        self.assertEqual(st['paused'], 1)
        self.assertIn('username/password', c.last_error)

    def test_refused_recipient_is_suppressed_and_others_continue(self):
        c = self.started()
        calls = {'n': 0}

        def sender(user, to, subject, body, headers=None, **kw):
            calls['n'] += 1
            if calls['n'] == 1:
                raise MailerError('The recipient address was refused by the mail server.')
        services.send_batch(now=NOON, sender=sender, ignore_window=True, max_emails=3)
        self.assertEqual(Suppression.objects.filter(reason='BOUNCED').count(), 1)
        self.assertEqual(c.recipients.filter(status='SENT').count(), 3)

    def test_five_failures_in_a_row_pause(self):
        c = self.started()
        sender = mock.Mock(side_effect=MailerError('Temporary server problem'))
        services.send_batch(now=NOON, sender=sender, ignore_window=True, max_emails=20)
        c.refresh_from_db()
        self.assertEqual(c.status, 'PAUSED')
        self.assertEqual(sender.call_count, 5)

    def test_paused_and_scheduled_campaigns_do_not_send(self):
        c = self.started()
        c.status = 'PAUSED'
        c.save()
        sender = mock.Mock()
        services.send_batch(now=NOON, sender=sender, ignore_window=True)
        sender.assert_not_called()
        later = self.started(name='Later', scheduled_at=NOON + timedelta(hours=2))      # approved together with its schedule
        services.send_batch(now=NOON, sender=sender, ignore_window=True)
        sender.assert_not_called()
        services.send_batch(now=NOON + timedelta(hours=3), sender=sender, ignore_window=True, max_emails=1)
        self.assertEqual(sender.call_count, 1)
        self.assertEqual(later.recipients.filter(status='SENT').count(), 1)

    def test_changing_the_schedule_after_approval_needs_new_approval(self):
        c = self.started()
        EmailCampaign.objects.filter(pk=c.pk).update(scheduled_at=NOON + timedelta(hours=1))
        sender = mock.Mock()
        stats = services.send_batch(now=NOON + timedelta(hours=2), sender=sender, ignore_window=True)
        sender.assert_not_called()
        self.assertEqual(stats['paused'], 1)

    def test_test_email_uses_sample_data_and_marks_subject(self):
        c = self.campaign()
        sender = mock.Mock()
        services.send_test(c, 'me@x.com', sender=sender)
        _user, to, subject, body = sender.call_args[0]
        self.assertEqual((to, subject), ('me@x.com', '[TEST] Hello Sample Business'))
        self.assertIn('Hi there', body)


class PublicLinkTests(Base):
    def setUp(self):
        super().setUp()
        self.lead = lead(self.ws, 'A', 'a@a.pk')
        self.c = self.campaign()
        self.go(self.c)
        self.rec = self.c.recipients.get()

    def test_get_does_not_unsubscribe_post_does_everything(self):
        seq = Sequence.objects.create(workspace=self.ws, name='S')
        enr = Enrollment.objects.create(sequence=seq, lead=self.lead, status='ACTIVE')
        url = reverse('mpublic:unsubscribe', args=[self.rec.token])
        self.client.logout()
        self.assertContains(self.client.get(url), 'Unsubscribe')
        self.assertFalse(Suppression.objects.exists())                         # a mail scanner opening the link must not unsubscribe
        r = self.client.post(url)                                              # also what Gmail's one-click POST does (no CSRF token)
        self.assertContains(r, 'You are unsubscribed')
        self.assertTrue(Suppression.objects.filter(email='a@a.pk').exists())
        enr.refresh_from_db()
        self.assertEqual(enr.status, 'UNSUBSCRIBED')
        self.rec.refresh_from_db()
        self.assertIsNotNone(self.rec.unsubscribed_at)

    def test_one_click_post_works_with_csrf_enforced(self):
        from django.test import Client
        c = Client(enforce_csrf_checks=True)
        self.assertEqual(c.post(reverse('mpublic:unsubscribe', args=[self.rec.token])).status_code, 200)
        self.assertTrue(Suppression.objects.exists())

    def test_unsubscribe_blocks_other_pending_emails_to_same_address(self):
        c2 = self.campaign(name='Second')
        self.go(c2)
        self.client.post(reverse('mpublic:unsubscribe', args=[self.rec.token]))
        self.assertFalse(c2.recipients.filter(status='PENDING').exists())

    def test_click_is_counted_and_redirects_to_my_site_only(self):
        url = reverse('mpublic:click', args=[self.rec.token])
        r = self.client.get(url + '?next=https://evil.example')
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r['Location'], f'https://lead.example.com/site/{self.ws.slug}/')
        self.client.get(url)
        self.rec.refresh_from_db()
        self.assertEqual(self.rec.click_count, 2)
        self.assertIsNotNone(self.rec.clicked_at)

    def test_unknown_token(self):
        import uuid
        self.assertEqual(self.client.get(reverse('mpublic:click', args=[uuid.uuid4()])).status_code, 404)
        self.assertEqual(self.client.post(reverse('mpublic:unsubscribe', args=[uuid.uuid4()])).status_code, 404)


class DashboardTests(Base):
    def test_pages_render_and_login_required(self):
        lead(self.ws, 'A', 'a@a.pk')
        c = self.campaign()
        for name, args in (('list', []), ('create', []), ('detail', [c.pk]), ('edit', [c.pk])):
            self.assertEqual(self.client.get(reverse(f'marketing:{name}', args=args)).status_code, 200, name)
        self.client.logout()
        for name, args in (('list', []), ('create', []), ('detail', [c.pk]), ('audience', [])):
            self.assertEqual(self.client.get(reverse(f'marketing:{name}', args=args)).status_code, 302, name)

    def test_create_via_form_and_audience_preview(self):
        lead(self.ws, 'A', 'a@a.pk')
        lead(self.ws, 'B', 'b@b.ae', country='United Arab Emirates')
        r = self.client.post(reverse('marketing:create'), {
            'name': 'Q4', 'subject': 'Hi {{business_name}}', 'body': 'Hello', 'countries': 'Pakistan', 'statuses': ['NEW'], 'min_score': 0,
            'daily_limit': 20, 'skip_in_sequences': 'on'})
        self.assertEqual(r.status_code, 302)
        c = EmailCampaign.objects.get()
        self.assertEqual((c.countries, c.statuses, c.daily_limit), ('Pakistan', 'NEW', 20))
        data = self.client.get(reverse('marketing:audience'), {'countries': 'Pakistan', 'statuses': ['NEW']}).json()
        self.assertEqual(data['count'], 1)

    def test_form_validation(self):
        r = self.client.post(reverse('marketing:create'), {'name': 'x', 'subject': 's', 'body': 'b', 'statuses': ['NEW'], 'min_score': 0, 'daily_limit': 9999})
        self.assertContains(r, 'between 1 and 500')

    def test_start_through_the_view_needs_approval_first(self):
        lead(self.ws, 'A', 'a@a.pk')
        c = self.campaign(confirmed_lawful=False)
        self.client.post(reverse('marketing:start', args=[c.pk]))                     # not approved: nothing happens
        c.refresh_from_db()
        self.assertEqual(c.status, 'DRAFT')
        self.client.post(reverse('marketing:approve', args=[c.pk]), {'confirm_lawful': 'on'})   # missing the other ticks
        c.refresh_from_db()
        self.assertEqual(c.status, 'DRAFT')
        self.client.post(reverse('marketing:approve', args=[c.pk]),
                         {'confirm_lawful': 'on', 'confirm_reviewed': 'on', 'confirm_regional': 'on'})
        c.refresh_from_db()
        self.assertEqual((c.status, c.approved_by_id), ('APPROVED', self.user.pk))
        self.client.post(reverse('marketing:start', args=[c.pk]))
        c.refresh_from_db()
        self.assertEqual(c.status, 'SENDING')

    def test_started_campaign_cannot_be_edited_and_running_one_cannot_be_deleted(self):
        lead(self.ws, 'A', 'a@a.pk')
        c = self.campaign()
        self.go(c)
        self.client.post(reverse('marketing:edit', args=[c.pk]), {'name': 'Hacked'})
        c.refresh_from_db()
        self.assertEqual(c.name, 'Launch')
        self.client.post(reverse('marketing:delete', args=[c.pk]))
        self.assertTrue(EmailCampaign.objects.filter(pk=c.pk).exists())

    def test_send_batch_button(self):
        for i in range(12):
            lead(self.ws, f'B{i}', f'b{i}@x.pk')
        c = self.campaign()
        self.go(c)
        with mock.patch('apps.marketing.services.send_raw_email') as send:
            self.client.post(reverse('marketing:batch', args=[c.pk]))
        self.assertEqual(c.recipients.filter(status='SENT').count(), 10)

    def test_other_users_cannot_touch_my_campaigns(self):
        c = self.campaign()
        other, _ = make_user('o3@example.com')
        self.client.force_login(other)
        for name in ('detail', 'edit'):
            self.assertEqual(self.client.get(reverse(f'marketing:{name}', args=[c.pk])).status_code, 404)
        for name in ('start', 'approve', 'unapprove', 'toggle', 'batch', 'test', 'duplicate', 'delete'):
            self.assertEqual(self.client.post(reverse(f'marketing:{name}', args=[c.pk])).status_code, 404, name)


class CampaignReplyTests(TestCase):
    """A reply to a broadcast (no sequence, unknown thread id) is still found by the sender's address."""

    def test_reply_to_a_campaign_email_reaches_the_crm(self):
        from datetime import datetime, timezone as dt_tz
        from apps.automation import replies
        from apps.automation.models import InboundEmail
        from apps.automation.tests import FakeIMAP

        user, ws = make_user('camp@example.com')
        s = get_user_settings(user)
        s.smtp_host, s.smtp_username = 'smtp.example.com', 'camp@example.com'
        s.smtp_password = 'secret'
        s.save()
        # FakeIMAP replays a reply from doc@acme.com whose In-Reply-To matches no SentEmail (as with a campaign)
        lead = Lead.objects.create(workspace=ws, business_name='Acme', email='doc@acme.com', status='CONTACTED')
        self.assertFalse(Enrollment.objects.exists())
        with mock.patch.object(replies.llm, 'available_providers', return_value=[]):
            stats = replies.check_replies(user, workspace=ws, imap_factory=FakeIMAP,
                                          now=datetime(2026, 11, 2, 12, tzinfo=dt_tz.utc))
        self.assertEqual(stats['new_replies'], 1)
        inbound = InboundEmail.objects.get()
        self.assertEqual(inbound.lead, lead)
        self.assertIsNone(inbound.enrollment)
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'INTERESTED')


class PickerTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user('picker@example.com')
        self.other, self.ows = make_user('other-picker@example.com')
        self.client.force_login(self.user)

    def test_every_country_is_offered_with_lead_counts(self):
        Lead.objects.create(workspace=self.ws, business_name='A', email='a@a.com', country='Pakistan', city='Karachi')
        Lead.objects.create(workspace=self.ws, business_name='B', email='b@b.com', country='Pakistan', city='Karachi')
        Lead.objects.create(workspace=self.ws, business_name='NoMail', email='', country='Pakistan', city='Lahore')
        Lead.objects.create(workspace=self.ws, business_name='C', email='c@c.com', country='UAE', city='Dubai')
        Lead.objects.create(workspace=self.ows, business_name='Secret', email='s@s.com', country='Pakistan', city='Quetta')
        data = services.picker_data(self.ws)
        names = {c['name']: c['leads'] for c in data['countries']}
        self.assertGreaterEqual(len(data['countries']), 190)
        self.assertEqual(names['Pakistan'], 2)          # only leads with an email, only this workspace
        self.assertEqual(names['Nigeria'], 0)
        self.assertEqual(names['UAE'], 1)               # spelling used by the user's own leads is offered too
        cities = {(c['country'], c['city']): c['leads'] for c in data['lead_cities']}
        self.assertEqual(cities[('Pakistan', 'Karachi')], 2)
        self.assertNotIn(('Pakistan', 'Quetta'), cities)
        self.assertNotIn(('Pakistan', 'Lahore'), cities)  # no email, cannot be emailed
        self.assertIn('Karachi', data['preset_cities']['Pakistan'])

    def test_form_renders_pickers_and_saves_multiple_countries_and_cities(self):
        r = self.client.get(reverse('marketing:create'))
        self.assertContains(r, 'picker-data')
        self.assertContains(r, 'chipPickers()')
        self.assertContains(r, 'name="countries"')
        r = self.client.post(reverse('marketing:create'), {
            'name': 'World', 'subject': 'Hi {{business_name}}', 'body': 'Hello {{first_name}} {{website_link}}',
            'countries': 'Pakistan, Nigeria, Kenya', 'cities': 'Karachi, Lagos, My Own Town', 'min_score': 0,
            'statuses': ['NEW'], 'daily_limit': 20, 'skip_in_sequences': 'on'})
        self.assertEqual(r.status_code, 302)
        c = EmailCampaign.objects.get(name='World')
        self.assertEqual(c.country_list, ['Pakistan', 'Nigeria', 'Kenya'])
        self.assertEqual(c.city_list, ['Karachi', 'Lagos', 'My Own Town'])
        # editing shows the saved chips again
        edit = self.client.get(reverse('marketing:edit', args=[c.pk]))
        self.assertEqual(edit.context['picker']['selected_countries'], ['Pakistan', 'Nigeria', 'Kenya'])
        self.assertEqual(edit.context['picker']['selected_cities'], ['Karachi', 'Lagos', 'My Own Town'])

    def test_audience_uses_several_countries_and_cities(self):
        for n, country, city in [('a', 'Pakistan', 'Karachi'), ('b', 'Nigeria', 'Lagos'), ('c', 'Kenya', 'Nairobi'), ('d', 'Nigeria', 'Abuja')]:
            Lead.objects.create(workspace=self.ws, business_name=n, email=f'{n}@x.com', country=country, city=city, status='NEW')
        both = services.audience_queryset(self.ws, countries='Pakistan, Nigeria', statuses=['NEW'], skip_in_sequences=False)
        self.assertEqual(sorted(both.values_list('business_name', flat=True)), ['a', 'b', 'd'])
        narrow = services.audience_queryset(self.ws, countries='Pakistan, Nigeria', cities='Lagos, nairobi', statuses=['NEW'], skip_in_sequences=False)
        self.assertEqual(sorted(narrow.values_list('business_name', flat=True)), ['b'])


class ApprovalGateTests(Base):
    """E1: no campaign sends without the owner's approval of exactly this content."""

    def setUp(self):
        super().setUp()
        for i in range(3):
            lead(self.ws, f'Biz {i}', f'b{i}@biz.pk')
        self.c = self.campaign()

    def approve(self, c=None, **kw):
        c = c or self.c
        d = dict(confirm_lawful=True, confirm_reviewed=True, confirm_regional=True)
        d.update(kw)
        return services.approve_campaign(c, self.user, **d)

    def test_cannot_start_without_approval(self):
        ok, msg = services.start_campaign(self.c)
        self.assertFalse(ok)
        self.assertIn('Approve', msg)
        self.assertEqual(self.c.recipients.count(), 0)

    def test_nothing_is_sent_for_an_unapproved_campaign_even_if_forced_to_sending(self):
        EmailCampaign.objects.filter(pk=self.c.pk).update(status='SENDING')       # e.g. someone edits the database by hand
        CampaignRecipient.objects.create(campaign=self.c, lead=Lead.objects.get(email='b0@biz.pk'), email='b0@biz.pk')
        with mock.patch('apps.marketing.services.send_raw_email') as send:
            stats = services.send_batch(now=NOON)
        self.assertEqual((send.call_count, stats['sent']), (0, 0))

    def test_approval_records_who_when_and_what(self):
        ok, _ = self.approve()
        self.assertTrue(ok)
        self.c.refresh_from_db()
        self.assertEqual((self.c.status, self.c.approved_by_id, self.c.approved_audience), ('APPROVED', self.user.pk, 3))
        self.assertEqual(len(self.c.approval_fingerprint), 64)
        self.assertIn('Approved by', self.c.approval_notes)
        self.assertEqual(self.c.recipients.count(), 0)                  # approving does not send or even freeze the audience

    def test_changing_the_message_after_approval_blocks_start(self):
        self.approve()
        self.c.refresh_from_db()
        self.c.body = 'A completely different pitch'
        self.c.save()
        ok, msg = services.start_campaign(self.c)
        self.assertFalse(ok)
        self.assertIn('changed after you approved', msg)
        self.c.refresh_from_db()
        self.assertEqual((self.c.status, self.c.approved_at), ('DRAFT', None))

    def test_changing_the_footer_or_postal_address_after_approval_blocks_start(self):
        self.approve()
        self.c.refresh_from_db()
        s = get_user_settings(self.user)
        s.postal_address = 'Somewhere else entirely'
        s.save()
        self.assertFalse(services.start_campaign(self.c)[0])

    def test_audience_growing_after_approval_needs_new_approval_but_shrinking_does_not(self):
        self.approve()
        self.c.refresh_from_db()
        lead(self.ws, 'Late', 'late@biz.pk')
        ok, msg = services.start_campaign(self.c)
        self.assertFalse(ok)
        self.assertIn('audience grew', msg)
        self.assertTrue(self.approve()[0])
        self.c.refresh_from_db()
        Suppression.objects.create(workspace=self.ws, email='b0@biz.pk')       # someone unsubscribed in the meantime
        ok, _ = services.start_campaign(self.c)
        self.assertTrue(ok)
        self.assertEqual(self.c.recipients.count(), 3)

    def test_editing_through_the_view_cancels_the_approval(self):
        self.approve()
        data = {'name': 'Launch', 'subject': 'New subject', 'body': 'Hello', 'countries': 'Pakistan', 'statuses': ['NEW'], 'min_score': 0, 'daily_limit': 50}
        self.assertEqual(self.client.post(reverse('marketing:edit', args=[self.c.pk]), data).status_code, 302)
        self.c.refresh_from_db()
        self.assertEqual((self.c.status, self.c.approved_at, self.c.subject), ('DRAFT', None, 'New subject'))

    def test_withdraw_approval(self):
        self.approve()
        self.client.post(reverse('marketing:unapprove', args=[self.c.pk]))
        self.c.refresh_from_db()
        self.assertEqual((self.c.status, self.c.approved_at), ('DRAFT', None))

    def test_running_campaign_is_paused_if_content_changed_underneath_it(self):
        self.go(self.c)
        EmailCampaign.objects.filter(pk=self.c.pk).update(subject='Tampered')
        with mock.patch('apps.marketing.services.send_raw_email') as send:
            stats = services.send_batch(now=NOON)
        self.assertEqual(send.call_count, 0)
        self.assertEqual(stats['paused'], 1)
        self.c.refresh_from_db()
        self.assertEqual(self.c.status, 'PAUSED')
        # resuming is refused until it is approved again
        self.client.post(reverse('marketing:toggle', args=[self.c.pk]))
        self.c.refresh_from_db()
        self.assertEqual(self.c.status, 'PAUSED')
        self.assertTrue(self.approve()[0])
        self.client.post(reverse('marketing:toggle', args=[self.c.pk]))
        self.c.refresh_from_db()
        self.assertEqual(self.c.status, 'SENDING')

    def test_campaigns_started_before_the_approval_step_keep_running(self):
        EmailCampaign.objects.filter(pk=self.c.pk).update(status='SENDING', approved_at=timezone.now(), approval_fingerprint='')
        CampaignRecipient.objects.create(campaign=self.c, lead=Lead.objects.get(email='b0@biz.pk'), email='b0@biz.pk')
        with mock.patch('apps.marketing.services.send_raw_email') as send:
            stats = services.send_batch(now=NOON)
        self.assertEqual(stats['sent'], 1)

    def test_duplicate_is_not_approved(self):
        self.approve()
        self.client.post(reverse('marketing:duplicate', args=[self.c.pk]))
        copy = EmailCampaign.objects.exclude(pk=self.c.pk).get()
        self.assertEqual((copy.status, copy.approved_at, copy.approval_fingerprint), ('DRAFT', None, ''))

    def test_detail_page_shows_preview_and_approval_form(self):
        r = self.client.get(reverse('marketing:detail', args=[self.c.pk]))
        self.assertContains(r, 'Approve this campaign')
        self.assertContains(r, 'Biz 0')                                  # the preview uses a real person of the audience
        self.approve()
        r = self.client.get(reverse('marketing:detail', args=[self.c.pk]))
        self.assertContains(r, 'Start sending')
        self.assertContains(r, 'Withdraw approval')


class RegionalComplianceTests(Base):
    def test_region_mapping(self):
        from . import compliance
        self.assertEqual(compliance.region_of('Germany'), 'europe')
        self.assertEqual(compliance.region_of('United Kingdom'), 'europe')
        self.assertEqual(compliance.region_of('Canada'), 'canada')
        self.assertEqual(compliance.region_of('Australia'), 'anz')
        self.assertEqual(compliance.region_of('United States'), 'usa')
        self.assertEqual(compliance.region_of('Pakistan'), 'other')
        self.assertEqual(compliance.region_of(''), 'unknown')

    def test_eu_audience_needs_a_separate_acknowledgement(self):
        lead(self.ws, 'Berlin Cafe', 'a@cafe.de', country='Germany')
        c = self.campaign()
        ok, msg = services.approve_campaign(c, self.user, confirm_lawful=True, confirm_reviewed=True, confirm_regional=False)
        self.assertFalse(ok)
        self.assertIn('Europe / UK', msg)
        self.assertTrue(services.approve_campaign(c, self.user, confirm_lawful=True, confirm_reviewed=True, confirm_regional=True)[0])
        self.assertIn('Europe / UK (1)', c.approval_notes)

    def test_us_and_other_audiences_need_no_extra_tick(self):
        lead(self.ws, 'A', 'a@a.pk')                                      # Pakistan
        lead(self.ws, 'B', 'b@b.com', country='United States')
        c = self.campaign()
        self.assertTrue(services.approve_campaign(c, self.user, confirm_lawful=True, confirm_reviewed=True, confirm_regional=False)[0])


class PostalAddressAndSuppressionTests(Base):
    def test_every_marketing_email_carries_the_postal_address_and_one_click_headers(self):
        lead(self.ws, 'A', 'a@a.pk')
        c = self.campaign()
        self.go(c)
        with mock.patch('apps.marketing.services.send_raw_email') as send:
            services.send_batch(now=NOON)
        args, kwargs = send.call_args
        self.assertIn('12 Example Road, Karachi', args[3])
        self.assertIn('/u/', args[3])
        self.assertEqual(kwargs['headers']['List-Unsubscribe-Post'], 'List-Unsubscribe=One-Click')

    def test_manual_send_to_a_suppressed_address_is_refused(self):
        from apps.accounts.services import send_user_email
        Suppression.objects.create(workspace=self.ws, email='stop@x.com', reason='UNSUBSCRIBED')
        with mock.patch('apps.accounts.services._connection') as conn:
            with self.assertRaises(MailerError) as cm:
                send_user_email(self.user, 'STOP@x.com', 'Hi', 'Body')
        self.assertIn('unsubscribed', str(cm.exception))
        conn.assert_not_called()

    def test_suppression_page_add_remove_export_and_permanence(self):
        r = self.client.post(reverse('marketing:suppression_add'), {'emails': 'one@x.com, Two@x.com\nnot an email'})
        self.assertEqual(Suppression.objects.filter(reason='MANUAL').count(), 2)
        un = Suppression.objects.create(workspace=self.ws, email='gone@x.com', reason='UNSUBSCRIBED')
        manual = Suppression.objects.get(email='one@x.com')
        self.assertContains(self.client.get(reverse('marketing:suppression')), 'one@x.com')
        self.assertEqual(self.client.get(reverse('marketing:suppression'), {'q': 'gone'}).context['page'].paginator.count, 1)
        csv = self.client.get(reverse('marketing:suppression'), {'export': 'csv'})
        self.assertIn('gone@x.com', csv.content.decode())
        self.client.post(reverse('marketing:suppression_remove', args=[un.pk]))          # an unsubscribe is permanent
        self.assertTrue(Suppression.objects.filter(pk=un.pk).exists())
        self.client.post(reverse('marketing:suppression_remove', args=[manual.pk]))      # a manual entry can be taken back
        self.assertFalse(Suppression.objects.filter(pk=manual.pk).exists())

    def test_cannot_touch_another_workspaces_suppression_list(self):
        other, other_ws = make_user('o9@example.com')
        row = Suppression.objects.create(workspace=other_ws, email='theirs@x.com', reason='MANUAL')
        self.assertEqual(self.client.post(reverse('marketing:suppression_remove', args=[row.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse('marketing:suppression')), 'theirs@x.com')

    def test_suppression_page_requires_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse('marketing:suppression')).status_code, 302)
