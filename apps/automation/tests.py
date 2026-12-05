from datetime import datetime, timedelta, timezone as dt_timezone
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User, Workspace
from apps.accounts.services import MailerError, get_user_settings
from apps.leads.models import Lead
from apps.outreach.models import LeadMessage

from apps.leads.discovery import DiscoveryError

from . import discovery_runner, replies, services
from .models import Enrollment, InboundEmail, PendingEmail, SavedSearch, Sequence, SentEmail, Suppression


def make_user(email='owner@example.com', smtp=True):
    user = User.objects.create_user(username=email.split('@')[0], email=email, password='x-test-pass', is_approved=True)
    ws = Workspace.objects.create(name='WS ' + email, owner=user)
    if smtp:
        s = get_user_settings(user)
        s.smtp_host, s.smtp_username = 'smtp.example.com', email
        s.smtp_password = 'secret'
        s.save()
    return user, ws


def at_hour(hour, days=0):
    """An aware datetime at the given local hour (inside / outside the send window)."""
    local = timezone.localtime(timezone.now()).replace(hour=hour, minute=0, second=0, microsecond=0)
    return local + timedelta(days=days)


@override_settings(AUTOMATION_SEND_START_HOUR=8, AUTOMATION_SEND_END_HOUR=18, AUTOMATION_ALLOW_NO_APPROVAL=True)
class SequenceEngineTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()
        self.lead = Lead.objects.create(workspace=self.ws, business_name='Acme Dental', email='doc@acme.com', website='https://acme.com')
        self.seq = services.create_sequence(self.ws, 'Web outreach', 'WEBSITE')
        self.seq.approval = 'NONE'   # these tests cover plain sending; approval has its own tests below
        self.seq.save()
        self.sent = []

    def sender(self, user, to, subject, body, headers=None, in_reply_to='', references=''):
        self.sent.append({'to': to, 'subject': subject, 'body': body, 'headers': headers or {}, 'in_reply_to': in_reply_to})
        return f'<msg{len(self.sent)}@example.com>'

    def enroll(self, now):
        return services.enroll_leads(self.seq, [self.lead], now=now)

    def test_default_sequence_has_several_steps(self):
        self.assertGreaterEqual(self.seq.steps.count(), 3)

    def test_enroll_skips_missing_email_suppressed_and_duplicates(self):
        no_email = Lead.objects.create(workspace=self.ws, business_name='No Mail')
        blocked = Lead.objects.create(workspace=self.ws, business_name='Blocked', email='stop@x.com')
        services.suppress(self.ws, 'STOP@x.com')
        now = at_hour(10)
        out = services.enroll_leads(self.seq, [self.lead, no_email, blocked], now=now)
        self.assertEqual(out, {'enrolled': 1, 'skipped_no_email': 1, 'skipped_suppressed': 1, 'skipped_existing': 0, 'skipped_invalid': 0})
        again = services.enroll_leads(self.seq, [self.lead], now=now)
        self.assertEqual(again['skipped_existing'], 1)

    def test_sends_first_step_then_schedules_next(self):
        now = at_hour(10)
        self.enroll(now)
        stats = services.process_due(now=now + timedelta(minutes=1), sender=self.sender)
        self.assertEqual(stats['sent'], 1)
        self.assertEqual(self.sent[0]['to'], 'doc@acme.com')
        self.assertEqual(self.sent[0]['in_reply_to'], '')
        enr = Enrollment.objects.get()
        self.assertEqual(enr.current_step, 2)
        self.assertEqual(enr.thread_message_id, '<msg1@example.com>')
        self.assertEqual(SentEmail.objects.filter(status='SENT').count(), 1)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.status, 'CONTACTED')

    def test_followup_is_threaded_and_not_sent_too_early(self):
        now = at_hour(10)
        self.enroll(now)
        services.process_due(now=now + timedelta(minutes=1), sender=self.sender)
        # step 2 is not due the same day
        stats = services.process_due(now=now + timedelta(hours=2), sender=self.sender)
        self.assertEqual(stats['sent'], 0)
        step2 = self.seq.steps.get(order=2)
        later = now + timedelta(days=step2.delay_days, minutes=5)
        stats = services.process_due(now=later, sender=self.sender, ignore_window=True)
        self.assertEqual(stats['sent'], 1)
        self.assertEqual(self.sent[-1]['in_reply_to'], '<msg1@example.com>')

    def test_outside_send_window_sends_nothing(self):
        now = at_hour(3)
        self.enroll(now)
        stats = services.process_due(now=now + timedelta(minutes=1), sender=self.sender)
        self.assertTrue(stats['outside_window'])
        self.assertEqual(self.sent, [])

    def test_stops_when_lead_replied(self):
        now = at_hour(10)
        self.enroll(now)
        self.lead.status = 'REPLIED'
        self.lead.save()
        stats = services.process_due(now=now + timedelta(minutes=1), sender=self.sender)
        self.assertEqual(stats['sent'], 0)
        self.assertEqual(stats['stopped'], 1)
        self.assertEqual(Enrollment.objects.get().status, 'REPLIED')

    def test_suppressed_after_enrolment_is_never_emailed(self):
        now = at_hour(10)
        self.enroll(now)
        services.suppress(self.ws, 'doc@acme.com')
        stats = services.process_due(now=now + timedelta(minutes=1), sender=self.sender)
        self.assertEqual(stats['sent'], 0)
        self.assertEqual(Enrollment.objects.get().status, 'UNSUBSCRIBED')

    def test_daily_limit_is_enforced(self):
        self.seq.daily_limit = 1
        self.seq.save()
        other = Lead.objects.create(workspace=self.ws, business_name='Other', email='o@o.com')
        now = at_hour(10)
        services.enroll_leads(self.seq, [self.lead, other], now=now)
        stats = services.process_due(now=now + timedelta(minutes=1), sender=self.sender)
        self.assertEqual(stats['sent'], 1)
        self.assertEqual(stats['skipped_limit'], 1)

    @override_settings(AUTOMATION_ALLOW_NO_APPROVAL=False)
    def test_a_legacy_no_approval_sequence_still_needs_approval_in_production(self):
        self.assertTrue(self.seq.needs_approval(1))
        now = at_hour(10)
        services.enroll_leads(self.seq, [self.lead], now=now)
        stats = services.process_due(workspace=self.ws, now=now + timedelta(minutes=1), sender=self.sender)
        self.assertEqual((stats['sent'], len(self.sent)), (0, 0))
        self.assertEqual(PendingEmail.objects.filter(status='PENDING').count(), 1)

    def test_no_smtp_blocks_user_without_sending(self):
        user2, ws2 = make_user('nosmtp@example.com', smtp=False)
        lead2 = Lead.objects.create(workspace=ws2, business_name='L2', email='l2@x.com')
        seq2 = services.create_sequence(ws2, 'S2')
        seq2.approval = 'NONE'
        seq2.save()
        now = at_hour(10)
        services.enroll_leads(seq2, [lead2], now=now)
        stats = services.process_due(workspace=ws2, now=now + timedelta(minutes=1), sender=self.sender)
        self.assertEqual(stats['sent'], 0)
        self.assertIn('nosmtp@example.com', stats['blocked_users'])

    def test_refused_recipient_is_suppressed_as_bounce(self):
        def refuse(*a, **k):
            raise MailerError('The recipient address was refused by the server.')
        now = at_hour(10)
        self.enroll(now)
        services.process_due(now=now + timedelta(minutes=1), sender=refuse)
        self.assertEqual(Enrollment.objects.get().status, 'BOUNCED')
        self.assertTrue(Suppression.objects.filter(email='doc@acme.com', reason='BOUNCED').exists())

    def test_repeated_failures_pause_the_enrolment(self):
        def fail(*a, **k):
            raise MailerError('temporary network problem')
        now = at_hour(10)
        self.enroll(now)
        enr = Enrollment.objects.get()
        for i in range(3):
            enr.refresh_from_db()
            services.process_due(now=now + timedelta(minutes=1 + i * 61), sender=fail, ignore_window=True)
        enr.refresh_from_db()
        self.assertEqual(enr.status, 'PAUSED')
        self.assertEqual(enr.failures, 3)

    def test_unsubscribe_footer_and_header_when_public_url_known(self):
        s = get_user_settings(self.user)
        s.public_base_url = 'https://lead.example.com'
        s.save()
        now = at_hour(10)
        self.enroll(now)
        services.process_due(now=now + timedelta(minutes=1), sender=self.sender)
        token = Enrollment.objects.get().unsubscribe_token
        self.assertIn(f'https://lead.example.com/u/{token}/', self.sent[0]['body'])
        self.assertIn('List-Unsubscribe', self.sent[0]['headers'])


class UnsubscribePageTests(TestCase):
    def test_confirm_then_suppress(self):
        user, ws = make_user()
        lead = Lead.objects.create(workspace=ws, business_name='Z', email='z@z.com')
        seq = services.create_sequence(ws, 'S')
        services.enroll_leads(seq, [lead])
        enr = Enrollment.objects.get()
        url = reverse('unsubscribe', kwargs={'token': enr.unsubscribe_token})
        self.assertEqual(self.client.get(url).status_code, 200)
        # GET alone must not unsubscribe (mail scanners prefetch links)
        self.assertFalse(Suppression.objects.exists())
        resp = self.client.post(url)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(Suppression.objects.filter(email='z@z.com').exists())
        enr.refresh_from_db()
        self.assertEqual(enr.status, 'UNSUBSCRIBED')


class ClassificationTests(TestCase):
    def test_heuristics(self):
        cases = {
            'Yes please send me pricing': 'INTERESTED',
            'Not interested, thanks': 'NOT_INTERESTED',
            'Please unsubscribe me': 'UNSUBSCRIBE',
            'stop': 'UNSUBSCRIBE',
            'Maybe later, check back next quarter': 'NOT_NOW',
            'I am out of office until Monday': 'OUT_OF_OFFICE',
            'Who is this?': 'OTHER',
        }
        for text, label in cases.items():
            self.assertEqual(replies.heuristic_classify(text), label, text)
        self.assertEqual(replies.heuristic_classify('whatever', is_bounce=True), 'BOUNCE')

    def test_apply_interested_moves_lead_and_stops_sequence(self):
        user, ws = make_user()
        lead = Lead.objects.create(workspace=ws, business_name='L', email='l@l.com', status='CONTACTED')
        seq = services.create_sequence(ws, 'S')
        services.enroll_leads(seq, [lead])
        enr = Enrollment.objects.get()
        inbound = InboundEmail.objects.create(workspace=ws, lead=lead, enrollment=enr, message_id='<1>', from_email='l@l.com', classification='INTERESTED')
        replies.apply_classification(inbound)
        lead.refresh_from_db(); enr.refresh_from_db()
        self.assertEqual(lead.status, 'INTERESTED')
        self.assertEqual(enr.status, 'REPLIED')
        self.assertEqual(lead.followups.count(), 1)

    def test_apply_never_drags_a_won_lead_backwards(self):
        user, ws = make_user()
        lead = Lead.objects.create(workspace=ws, business_name='L', email='l@l.com', status='WON')
        inbound = InboundEmail.objects.create(workspace=ws, lead=lead, message_id='<2>', from_email='l@l.com', classification='OTHER')
        replies.apply_classification(inbound)
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'WON')

    def test_apply_unsubscribe_suppresses_and_marks_lost(self):
        user, ws = make_user()
        lead = Lead.objects.create(workspace=ws, business_name='L', email='l@l.com', status='CONTACTED')
        inbound = InboundEmail.objects.create(workspace=ws, lead=lead, message_id='<3>', from_email='l@l.com', classification='UNSUBSCRIBE')
        replies.apply_classification(inbound)
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'LOST')
        self.assertTrue(services.is_suppressed(ws, 'l@l.com'))


class BounceKindTests(TestCase):
    def test_kind_detection(self):
        self.assertEqual(replies.bounce_kind('550 5.1.1 User unknown'), 'hard')
        self.assertEqual(replies.bounce_kind('The recipient mailbox is full, over quota'), 'soft')
        self.assertEqual(replies.bounce_kind('452 4.2.2 try again later'), 'soft')
        self.assertEqual(replies.bounce_kind('Delivery failed for an unclear reason'), 'hard')       # unclear = safe side
        self.assertEqual(replies.bounce_kind('mailbox full but also user unknown'), 'hard')         # any hard marker wins

    def _bounce(self, text, message_id):
        user, ws = getattr(self, '_ws', (None, None))
        if ws is None:
            self._ws = make_user()
            ws = self._ws[1]
            self.lead = Lead.objects.create(workspace=ws, business_name='L', email='l@l.com', status='CONTACTED')
            self.seq = services.create_sequence(ws, 'S')
            services.enroll_leads(self.seq, [self.lead])
            self.enr = Enrollment.objects.get()
        return ws, InboundEmail.objects.create(workspace=ws, lead=self.lead, enrollment=self.enr, message_id=message_id,
                                               from_email='mailer-daemon@x.com', subject='Undeliverable', body=text, classification='BOUNCE')

    def test_hard_bounce_suppresses_and_stops(self):
        ws, inbound = self._bounce('550 5.1.1 user unknown', '<h1>')
        replies.apply_classification(inbound)
        self.enr.refresh_from_db()
        self.assertEqual(self.enr.status, 'BOUNCED')
        self.assertTrue(Suppression.objects.filter(workspace=ws, email='l@l.com', reason='BOUNCED').exists())

    def test_soft_bounce_keeps_the_address_and_delays_the_next_step(self):
        ws, inbound = self._bounce('Mailbox full, try again later', '<s1>')
        before = self.enr.next_send_at
        replies.apply_classification(inbound)
        self.enr.refresh_from_db()
        self.assertEqual(self.enr.status, 'ACTIVE')
        self.assertFalse(Suppression.objects.filter(workspace=ws).exists())
        self.assertGreater(self.enr.next_send_at, before)

    def test_repeated_soft_bounces_become_permanent(self):
        for i in range(replies.MAX_SOFT_BOUNCES):
            ws, inbound = self._bounce('Mailbox full, try again later', f'<s{i}>')
            replies.apply_classification(inbound)
        self.assertTrue(Suppression.objects.filter(workspace=ws, email='l@l.com', reason='BOUNCED').exists())


RAW_REPLY = (
    b'From: Dr Acme <doc@acme.com>\r\nTo: owner@example.com\r\nSubject: Re: Quick question\r\n'
    b'Message-ID: <reply1@acme.com>\r\nIn-Reply-To: <msg1@example.com>\r\nReferences: <msg1@example.com>\r\n'
    b'Date: Mon, 02 Nov 2026 10:00:00 +0000\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n'
    b'Yes please, send me pricing.\r\n\r\nOn Sun, owner wrote:\r\n> original text that must be ignored\r\n'
)


class FakeIMAP:
    """Minimal IMAP stand-in that records which fetch commands were used."""
    fetches = []

    def __init__(self, host, port):
        FakeIMAP.fetches = []

    def login(self, user, pw): return 'OK', []
    def select(self, box, readonly=False): return 'OK', [b'1']
    def search(self, charset, *criteria): return 'OK', [b'1']

    def fetch(self, num, spec):
        FakeIMAP.fetches.append(spec)
        if 'HEADER.FIELDS' in spec:
            head = RAW_REPLY.split(b'\r\n\r\n', 1)[0] + b'\r\n\r\n'
            return 'OK', [(b'1 (BODY[HEADER.FIELDS])', head)]
        return 'OK', [(b'1 (BODY[])', RAW_REPLY)]

    def logout(self): return 'BYE', []


class CheckRepliesTests(TestCase):
    def test_detects_reply_by_thread_header_and_updates_crm(self):
        user, ws = make_user()
        lead = Lead.objects.create(workspace=ws, business_name='Acme', email='doc@acme.com', status='CONTACTED')
        seq = services.create_sequence(ws, 'S')
        services.enroll_leads(seq, [lead])
        enr = Enrollment.objects.get()
        SentEmail.objects.create(enrollment=enr, step_order=1, subject='Quick question', message_id='<msg1@example.com>')

        with mock.patch.object(replies.llm, 'available_providers', return_value=[]):
            stats = replies.check_replies(user, workspace=ws, imap_factory=FakeIMAP, now=datetime(2026, 11, 2, 12, tzinfo=dt_timezone.utc))
        self.assertEqual(stats['error'], '')
        self.assertEqual(stats['new_replies'], 1)
        inbound = InboundEmail.objects.get()
        self.assertEqual(inbound.classification, 'INTERESTED')
        self.assertNotIn('original text', inbound.body)
        lead.refresh_from_db(); enr.refresh_from_db()
        self.assertEqual(lead.status, 'INTERESTED')
        self.assertEqual(enr.status, 'REPLIED')
        # headers first, body only for a matching message, never marked as read
        self.assertTrue(all('PEEK' in spec for spec in FakeIMAP.fetches))

        # scanning again must not duplicate
        with mock.patch.object(replies.llm, 'available_providers', return_value=[]):
            again = replies.check_replies(user, workspace=ws, imap_factory=FakeIMAP)
        self.assertEqual(again['new_replies'], 0)
        self.assertEqual(InboundEmail.objects.count(), 1)

    def test_not_configured_returns_error_text(self):
        user, ws = make_user(smtp=False)
        stats = replies.check_replies(user, workspace=ws, imap_factory=FakeIMAP)
        self.assertIn('not set up', stats['error'])


class AutomationPagesTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()
        self.client.force_login(self.user)

    def test_pages_render(self):
        seq = services.create_sequence(self.ws, 'Page test', 'AI_AUTOMATION')
        for name, args in (('automation:sequences', []), ('automation:replies', [])):
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)
        resp = self.client.get(reverse('automation:sequence_detail', args=[seq.pk]))
        self.assertEqual(resp.status_code, 200)

    def test_other_users_sequence_is_not_visible(self):
        other, other_ws = make_user('other@example.com')
        seq = services.create_sequence(other_ws, 'Secret')
        resp = self.client.get(reverse('automation:sequence_detail', args=[seq.pk]))
        self.assertEqual(resp.status_code, 404)


# ---------------------------------------------------------------------------
# Approval queue
# ---------------------------------------------------------------------------
@override_settings(AUTOMATION_SEND_START_HOUR=8, AUTOMATION_SEND_END_HOUR=18)
class ApprovalQueueTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()
        self.lead = Lead.objects.create(workspace=self.ws, business_name='Acme Dental', email='doc@acme.com', website='https://acme.com')
        self.seq = services.create_sequence(self.ws, 'Web outreach', 'WEBSITE')  # default approval: FIRST
        self.sent = []
        self.now = at_hour(10)
        services.enroll_leads(self.seq, [self.lead], now=self.now)

    def sender(self, user, to, subject, body, headers=None, in_reply_to='', references=''):
        self.sent.append({'to': to, 'subject': subject, 'body': body})
        return f'<m{len(self.sent)}@example.com>'

    def run_engine(self, minutes=1, **kw):
        return services.process_due(now=self.now + timedelta(minutes=minutes), sender=self.sender, **kw)

    def test_new_sequences_default_to_first_email_approval(self):
        self.assertEqual(self.seq.approval, 'FIRST')

    def test_first_email_is_drafted_not_sent(self):
        stats = self.run_engine()
        self.assertEqual(stats['sent'], 0)
        self.assertEqual(stats['drafted'], 1)
        self.assertEqual(self.sent, [])
        draft = PendingEmail.objects.get()
        self.assertEqual(draft.status, 'PENDING')
        self.assertIn('Acme Dental', draft.subject + draft.body)
        # it is not drafted again on the next run
        self.assertEqual(self.run_engine(minutes=20)['drafted'], 0)
        self.assertEqual(PendingEmail.objects.count(), 1)

    def test_drafts_are_written_even_outside_the_send_window(self):
        late = at_hour(3)
        stats = services.process_due(now=late + timedelta(minutes=1) + timedelta(days=1), sender=self.sender)
        self.assertTrue(stats['outside_window'])
        self.assertEqual(stats['drafted'], 1)
        self.assertEqual(self.sent, [])

    def test_approve_then_next_run_sends_the_edited_text(self):
        self.run_engine()
        draft = PendingEmail.objects.get()
        self.assertTrue(services.approve_draft(draft, subject='My own subject', body='Hello, my edited text.', now=self.now))
        stats = self.run_engine(minutes=5)
        self.assertEqual(stats['sent'], 1)
        self.assertEqual(self.sent[0]['subject'], 'My own subject')
        self.assertIn('Hello, my edited text.', self.sent[0]['body'])
        draft.refresh_from_db()
        self.assertEqual(draft.status, 'SENT')
        enr = Enrollment.objects.get()
        self.assertEqual(enr.current_step, 2)

    def test_follow_ups_do_not_need_approval_in_first_mode(self):
        self.run_engine()
        services.approve_draft(PendingEmail.objects.get(), now=self.now)
        self.run_engine(minutes=5)
        step2 = self.seq.steps.get(order=2)
        stats = services.process_due(now=self.now + timedelta(days=step2.delay_days, minutes=10), sender=self.sender, ignore_window=True)
        self.assertEqual(stats['sent'], 1)
        self.assertEqual(stats['drafted'], 0)

    def test_all_mode_drafts_every_step(self):
        self.seq.approval = 'ALL'
        self.seq.save()
        self.run_engine()
        services.approve_draft(PendingEmail.objects.get(), now=self.now)
        self.run_engine(minutes=5)
        step2 = self.seq.steps.get(order=2)
        stats = services.process_due(now=self.now + timedelta(days=step2.delay_days, minutes=10), sender=self.sender, ignore_window=True)
        self.assertEqual(stats['drafted'], 1)
        self.assertEqual(len(self.sent), 1)

    def test_reject_stops_the_lead_and_sends_nothing(self):
        self.run_engine()
        services.reject_draft(PendingEmail.objects.get())
        stats = self.run_engine(minutes=30)
        self.assertEqual(stats['sent'], 0)
        self.assertEqual(Enrollment.objects.get().status, 'STOPPED')
        self.assertEqual(self.sent, [])

    def test_a_lead_who_replied_before_approval_is_never_emailed(self):
        self.run_engine()
        services.approve_draft(PendingEmail.objects.get(), now=self.now)
        self.lead.status = 'REPLIED'
        self.lead.save()
        stats = self.run_engine(minutes=5)
        self.assertEqual(stats['sent'], 0)
        self.assertEqual(self.sent, [])

    def test_a_decided_draft_cannot_be_approved_twice(self):
        self.run_engine()
        draft = PendingEmail.objects.get()
        self.assertTrue(services.approve_draft(draft, now=self.now))
        self.assertFalse(services.approve_draft(draft, now=self.now))
        self.assertFalse(services.reject_draft(draft))

    def test_approval_pages_and_isolation(self):
        self.run_engine()
        draft = PendingEmail.objects.get()
        self.client.force_login(self.user)
        page = self.client.get(reverse('automation:approvals'))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'Acme Dental')
        resp = self.client.post(reverse('automation:approval_action', args=[draft.pk]),
                                {'action': 'approve', 'subject': 'S', 'body': 'B'})
        self.assertEqual(resp.status_code, 302)
        draft.refresh_from_db()
        self.assertEqual((draft.status, draft.subject, draft.body), ('APPROVED', 'S', 'B'))
        other, _ = make_user('intruder@example.com')
        self.client.force_login(other)
        self.assertEqual(self.client.post(reverse('automation:approval_action', args=[draft.pk]), {'action': 'reject'}).status_code, 404)

    def test_approve_all(self):
        lead2 = Lead.objects.create(workspace=self.ws, business_name='Two', email='two@two.com')
        services.enroll_leads(self.seq, [lead2], now=self.now)
        self.run_engine()
        self.client.force_login(self.user)
        self.client.post(reverse('automation:approve_all'))
        self.assertEqual(PendingEmail.objects.filter(status='APPROVED').count(), 2)

    def test_sequence_settings_can_change_approval_mode(self):
        self.client.force_login(self.user)
        self.client.post(reverse('automation:sequence_settings', args=[self.seq.pk]),
                         {'name': 'Renamed', 'approval': 'ALL', 'daily_limit': '12'})
        self.seq.refresh_from_db()
        self.assertEqual((self.seq.name, self.seq.approval, self.seq.daily_limit), ('Renamed', 'ALL', 12))

    def test_sending_without_approval_can_no_longer_be_chosen(self):
        self.client.force_login(self.user)
        before = self.seq.approval
        self.client.post(reverse('automation:sequence_settings', args=[self.seq.pk]), {'name': 'X', 'approval': 'NONE', 'daily_limit': '12'})
        self.seq.refresh_from_db()
        self.assertEqual(self.seq.approval, before)
        self.assertNotIn('NONE', dict(Sequence.APPROVAL_CHOICES))


# ---------------------------------------------------------------------------
# Daily auto-discovery
# ---------------------------------------------------------------------------
class DailySearchTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()
        self.seq = services.create_sequence(self.ws, 'Dental outreach', 'ERP_POS_CRM')
        self.search = SavedSearch.objects.create(workspace=self.ws, name='Dubai dental', industry='Dental', city='Dubai',
                                                 country='United Arab Emirates', per_run=5, sequence=self.seq)
        self.researched = []

    def fake_discover(self, workspace, industry, country, city, count):
        leads = [Lead.objects.create(workspace=workspace, business_name=f'Clinic {i}', email=f'c{i}@clinic.com' if i else '',
                                     industry=industry, city=city) for i in range(3)]
        return {'created': leads, 'duplicates': 0, 'dead': 0, 'candidates': 3}

    def fake_research(self, lead, user=None):
        self.researched.append(lead.pk)

    def run_search(self, **kw):
        return discovery_runner.run_saved_search(self.search, discover=self.fake_discover, research=self.fake_research, **kw)

    def test_run_finds_researches_and_enrols_only_leads_with_email(self):
        out = self.run_search()
        self.assertEqual((out['found'], out['researched'], out['enrolled'], out['error']), (3, 3, 2, ''))
        self.search.refresh_from_db()
        self.assertEqual((self.search.last_found, self.search.total_found), (3, 3))
        self.assertIsNotNone(self.search.last_run_at)
        self.assertEqual(Enrollment.objects.count(), 2)

    def test_new_leads_still_need_approval_before_any_email(self):
        self.run_search()
        stats = services.process_due(now=timezone.now() + timedelta(days=1), ignore_window=True, sender=lambda *a, **k: 1 / 0)
        self.assertEqual(stats['sent'], 0)
        self.assertEqual(stats['drafted'], 2)

    def test_research_can_be_switched_off(self):
        self.search.auto_research = False
        self.search.save()
        out = self.run_search()
        self.assertEqual(out['researched'], 0)

    def test_discovery_errors_are_recorded_not_raised(self):
        def boom(*a, **k):
            raise DiscoveryError('No map data for that city')
        out = discovery_runner.run_saved_search(self.search, discover=boom, research=self.fake_research)
        self.assertEqual(out['found'], 0)
        self.search.refresh_from_db()
        self.assertIn('No map data', self.search.last_error)

    def test_runs_once_a_day_only(self):
        first = discovery_runner.run_due_searches(discover=self.fake_discover, research=self.fake_research)
        again = discovery_runner.run_due_searches(discover=self.fake_discover, research=self.fake_research)
        self.assertEqual((first['searches'], again['searches']), (1, 0))
        later = discovery_runner.run_due_searches(now=timezone.now() + timedelta(hours=21),
                                                  discover=self.fake_discover, research=self.fake_research)
        self.assertEqual(later['searches'], 1)

    def test_paused_search_does_not_run(self):
        self.search.is_active = False
        self.search.save()
        self.assertEqual(discovery_runner.run_due_searches(discover=self.fake_discover, research=self.fake_research)['searches'], 0)

    def test_pages_and_isolation(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('automation:searches')).status_code, 200)
        resp = self.client.post(reverse('automation:search_create'), {
            'name': 'UK shops', 'industry': 'E-Commerce', 'city': 'London', 'country': 'United Kingdom',
            'per_run': '99', 'sequence': str(self.seq.pk), 'auto_research': 'on'})
        self.assertEqual(resp.status_code, 302)
        created = SavedSearch.objects.get(name='UK shops')
        self.assertEqual((created.per_run, created.sequence_id), (30, self.seq.pk))
        other, _ = make_user('intruder@example.com')
        self.client.force_login(other)
        self.assertEqual(self.client.post(reverse('automation:search_action', args=[created.pk]), {'action': 'delete'}).status_code, 404)

    def test_command_runs(self):
        from django.core.management import call_command
        from io import StringIO
        with mock.patch.object(discovery_runner, 'discover_real_leads', self.fake_discover), \
                mock.patch.object(discovery_runner, 'research_lead', self.fake_research):
            out = StringIO()
            call_command('run_discovery', stdout=out)
        self.assertIn('1 search(es) run: 3 new leads', out.getvalue())


# ---------------------------------------------------------------------------
# Meeting booking link in suggested replies
# ---------------------------------------------------------------------------
class BookingReplyTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()
        self.lead = Lead.objects.create(workspace=self.ws, business_name='Acme', email='a@acme.com')

    @mock.patch.object(replies.llm, 'available_providers', return_value=[])
    def test_interested_reply_includes_booking_link(self, _):
        s = get_user_settings(self.user)
        s.booking_link = 'https://cal.com/mujji/intro'
        s.save()
        result = replies.classify_reply('Yes please send me pricing', user=self.user, lead=self.lead)
        self.assertEqual(result['label'], 'INTERESTED')
        self.assertIn('https://cal.com/mujji/intro', result['suggested_reply'])

    @mock.patch.object(replies.llm, 'available_providers', return_value=[])
    def test_without_a_link_it_asks_for_a_time(self, _):
        result = replies.classify_reply('Interested, tell me more', user=self.user, lead=self.lead)
        self.assertIn('What day and time', result['suggested_reply'])

    @mock.patch.object(replies.llm, 'generate_json')
    @mock.patch.object(replies.llm, 'available_providers', return_value=['anthropic'])
    def test_ai_reply_gets_the_link_appended_once(self, _, gen):
        s = get_user_settings(self.user)
        s.booking_link = 'https://cal.com/mujji/intro'
        s.save()
        gen.return_value = ({'label': 'INTERESTED', 'summary': 's', 'suggested_reply': 'Great, happy to help.'}, 'anthropic')
        reply = replies.classify_reply('sounds good', user=self.user, lead=self.lead)['suggested_reply']
        self.assertEqual(reply.count('https://cal.com/mujji/intro'), 1)

    @mock.patch.object(replies.llm, 'available_providers', return_value=[])
    def test_other_labels_get_no_booking_text(self, _):
        result = replies.classify_reply('not interested, thanks', user=self.user, lead=self.lead)
        self.assertEqual(result['suggested_reply'], '')


# ---------------------------------------------------------------------------
# Replies to emails sent from a lead's own page, and the quiet background check
# ---------------------------------------------------------------------------
def _raw(sender, subject, body, message_id):
    return (f'From: Client <{sender}>\r\nTo: owner@example.com\r\nSubject: {subject}\r\nMessage-ID: {message_id}\r\n'
            f'Date: Mon, 02 Nov 2026 10:00:00 +0000\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n{body}\r\n').encode()


def _imap_with(raw):
    class OneMessageIMAP(FakeIMAP):
        def fetch(self, num, spec):
            if 'HEADER.FIELDS' in spec:
                return 'OK', [(b'1 (BODY[HEADER.FIELDS])', raw.split(b'\r\n\r\n', 1)[0] + b'\r\n\r\n')]
            return 'OK', [(b'1 (BODY[])', raw)]
    return OneMessageIMAP


class DirectEmailReplyTests(TestCase):
    """Emails sent with the Send button on a lead's page have no thread id on record, so replies are matched on who we wrote to / the subject."""

    def _check(self, raw, user, ws):
        with mock.patch.object(replies.llm, 'available_providers', return_value=[]):
            return replies.check_replies(user, workspace=ws, imap_factory=_imap_with(raw), now=datetime(2026, 11, 2, 12, tzinfo=dt_timezone.utc))

    def test_reply_from_the_address_we_wrote_to_is_found(self):
        user, ws = make_user()
        lead = Lead.objects.create(workspace=ws, business_name='Acme', email='owner-info@acme.com', status='CONTACTED')
        LeadMessage.objects.create(lead=lead, channel='EMAIL', direction='OUTBOUND', sender='me', recipient='boss@acme.com',
                                   subject='Quick idea for Acme', body='hello')
        stats = self._check(_raw('boss@acme.com', 'Re: Quick idea for Acme', 'Yes, tell me more.', '<d1@acme.com>'), user, ws)
        self.assertEqual(stats['new_replies'], 1)
        self.assertEqual(InboundEmail.objects.get().lead, lead)
        self.assertTrue(LeadMessage.objects.filter(lead=lead, direction='INBOUND').exists())

    def test_reply_from_a_colleague_is_found_by_subject(self):
        user, ws = make_user()
        lead = Lead.objects.create(workspace=ws, business_name='Acme', email='info@acme.com', status='CONTACTED')
        LeadMessage.objects.create(lead=lead, channel='EMAIL', direction='OUTBOUND', sender='me', recipient='info@acme.com',
                                   subject='Quick idea for Acme', body='hello')
        stats = self._check(_raw('manager@gmail.com', 'RE: Re: Quick idea for Acme', 'Please call me.', '<d2@gmail.com>'), user, ws)
        self.assertEqual(stats['new_replies'], 1)
        self.assertEqual(InboundEmail.objects.get().lead, lead)

    def test_unrelated_mail_is_ignored(self):
        user, ws = make_user()
        lead = Lead.objects.create(workspace=ws, business_name='Acme', email='info@acme.com', status='CONTACTED')
        LeadMessage.objects.create(lead=lead, channel='EMAIL', direction='OUTBOUND', sender='me', recipient='info@acme.com',
                                   subject='Quick idea for Acme', body='hello')
        stats = self._check(_raw('news@shop.com', 'Weekly offers', 'Buy now', '<d3@shop.com>'), user, ws)
        self.assertEqual(stats['new_replies'], 0)

    def test_reply_from_your_own_test_address_is_found_but_a_plain_copy_is_not(self):
        user, ws = make_user()                      # mailbox is owner@example.com
        lead = Lead.objects.create(workspace=ws, business_name='Test', email='owner@example.com', status='CONTACTED')
        LeadMessage.objects.create(lead=lead, channel='EMAIL', direction='OUTBOUND', sender='me', recipient='owner@example.com',
                                   subject='Quick idea for Test', body='hello')
        copy = self._check(_raw('owner@example.com', 'Quick idea for Test', 'the pitch itself', '<c1@example.com>'), user, ws)
        self.assertEqual(copy['new_replies'], 0)
        reply = self._check(_raw('owner@example.com', 'Re: Quick idea for Test', 'Yes interested', '<c2@example.com>'), user, ws)
        self.assertEqual(reply['new_replies'], 1)


class AutoCheckRepliesTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.user, self.ws = make_user()
        self.client.force_login(self.user)
        self.url = reverse('automation:auto_check_replies')

    def test_get_is_not_allowed(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_no_mailbox_set_up(self):
        user, ws = make_user('nomail@example.com', smtp=False)
        self.client.force_login(user)
        data = self.client.post(self.url).json()
        self.assertFalse(data['configured'])

    def test_reports_new_replies_and_is_throttled(self):
        with mock.patch('apps.automation.views.check_replies', return_value={'checked': 3, 'new_replies': 2, 'error': ''}) as chk:
            first = self.client.post(self.url).json()
            second = self.client.post(self.url).json()
        self.assertEqual(first['new_replies'], 2)
        self.assertTrue(second['skipped'])
        chk.assert_called_once()

    def test_mailbox_error_is_returned_and_retried_later(self):
        with mock.patch('apps.automation.views.check_replies', return_value={'checked': 0, 'new_replies': 0, 'error': 'IMAP login failed'}) as chk:
            first = self.client.post(self.url).json()
            self.client.post(self.url)
        self.assertEqual(first['error'], 'IMAP login failed')
        chk.assert_called_once()
