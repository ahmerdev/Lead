from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User, Workspace
from apps.crm.models import CRMActivity
from apps.leads.models import Lead


def make_user(email):
    user = User.objects.create_user(username=email.split('@')[0], email=email, password='x-test-pass', is_approved=True)
    return user, Workspace.objects.create(name='WS ' + email, owner=user)


def make_lead(ws, name, status='NEW', score=50):
    return Lead.objects.create(workspace=ws, business_name=name, status=status, opportunity_score=score,
                               city='Dubai', industry='Restaurant')


class KanbanTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user('a@example.com')
        self.other, self.ows = make_user('b@example.com')
        self.client.force_login(self.user)

    def test_board_has_all_seven_stages_in_order(self):
        r = self.client.get(reverse('crm:kanban'))
        self.assertEqual([c['key'] for c in r.context['board']],
                         ['NEW', 'CONTACTED', 'REPLIED', 'INTERESTED', 'PROPOSAL', 'WON', 'LOST'])

    def test_replied_and_lost_leads_are_visible(self):
        make_lead(self.ws, 'Reply Cafe', 'REPLIED')
        make_lead(self.ws, 'Gone Cafe', 'LOST')
        r = self.client.get(reverse('crm:kanban'))
        cols = {c['key']: c for c in r.context['board']}
        self.assertEqual(cols['REPLIED']['count'], 1)
        self.assertEqual(cols['LOST']['count'], 1)
        self.assertContains(r, 'Reply Cafe')
        self.assertEqual(r.context['total'], 2)

    def test_only_own_leads_are_shown(self):
        make_lead(self.ows, 'Secret Competitor')
        self.assertNotContains(self.client.get(reverse('crm:kanban')), 'Secret Competitor')

    def test_search_filters_cards(self):
        make_lead(self.ws, 'Alpha Dental')
        make_lead(self.ws, 'Beta Gym')
        r = self.client.get(reverse('crm:kanban'), {'q': 'alpha'})
        self.assertContains(r, 'Alpha Dental')
        self.assertNotContains(r, 'Beta Gym')

    def test_cards_sorted_by_score_and_limited(self):
        from apps.crm.views import KANBAN_CARD_LIMIT
        make_lead(self.ws, 'Low', score=10)
        make_lead(self.ws, 'High', score=99)
        cards = self.client.get(reverse('crm:kanban')).context['board'][0]['cards']
        self.assertEqual([c.business_name for c in cards], ['High', 'Low'])
        for i in range(KANBAN_CARD_LIMIT + 3):
            make_lead(self.ws, f'Bulk {i}')
        col = self.client.get(reverse('crm:kanban')).context['board'][0]
        self.assertEqual(len(col['cards']), KANBAN_CARD_LIMIT)
        self.assertEqual(col['hidden'], col['count'] - KANBAN_CARD_LIMIT)

    def test_drag_drop_post_moves_lead_and_logs(self):
        lead = make_lead(self.ws, 'Drag Me')
        r = self.client.post(reverse('crm:update_stage', args=[lead.id]), {'status': 'REPLIED'},
                             HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(r.json(), {'success': True, 'lead_id': lead.id, 'status': 'REPLIED'})
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'REPLIED')
        self.assertTrue(CRMActivity.objects.filter(lead=lead, activity_type='STATUS_CHANGE').exists())

    def test_cannot_move_someone_elses_lead(self):
        lead = make_lead(self.ows, 'Not Yours')
        r = self.client.post(reverse('crm:update_stage', args=[lead.id]), {'status': 'WON'},
                             HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(r.status_code, 404)
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'NEW')

    def test_invalid_status_is_ignored(self):
        lead = make_lead(self.ws, 'Safe')
        self.client.post(reverse('crm:update_stage', args=[lead.id]), {'status': 'HACKED'},
                         HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'NEW')

    def test_board_template_posts_with_csrf(self):
        html = self.client.get(reverse('crm:kanban')).content.decode()
        self.assertIn('X-CSRFToken', html)
        self.assertIn('draggable="true"', html) if Lead.objects.filter(workspace=self.ws).exists() else None


class LeadConversationTabTests(TestCase):
    """The WhatsApp & Email tab: one greeting in the WhatsApp draft, and the conversation is shown."""

    def setUp(self):
        from apps.accounts.models import User, Workspace
        from apps.leads.models import Lead
        from apps.ai_engine.models import AIPitch
        self.user = User.objects.create_user(username='conv', email='conv@example.com', password='x-test-pass', is_approved=True)
        self.ws = Workspace.objects.create(name='Conv WS', owner=self.user)
        self.lead = Lead.objects.create(workspace=self.ws, business_name='Core Beauty', email='boss@corebeauty.com', phone='+923001234567')
        AIPitch.objects.create(lead=self.lead, subject='Quick idea for Core Beauty',
                               email_body='Hi Core Beauty team,\n\nI noticed you have no online booking.\n\nRegards,\nAli\nBytes')
        self.client.force_login(self.user)

    def test_whatsapp_draft_has_one_greeting_and_no_email_signoff(self):
        resp = self.client.get(reverse('leads:detail', args=[self.lead.pk]))
        draft = resp.context['whatsapp_draft']
        self.assertEqual(draft.lower().count('hi core beauty'), 1)
        self.assertNotIn('Regards', draft)
        self.assertIn('online booking', draft)

    def test_conversation_lists_sent_and_received_messages(self):
        from apps.outreach.models import LeadMessage
        LeadMessage.objects.create(lead=self.lead, channel='EMAIL', direction='OUTBOUND', sender='me', recipient='boss@corebeauty.com',
                                   subject='Quick idea', body='our pitch text')
        LeadMessage.objects.create(lead=self.lead, channel='EMAIL', direction='INBOUND', sender='Core Beauty', recipient='me',
                                   subject='Re: Quick idea', body='Yes please call me')
        resp = self.client.get(reverse('leads:detail', args=[self.lead.pk]))
        self.assertContains(resp, 'Conversation with Core Beauty')
        self.assertContains(resp, 'our pitch text')
        self.assertContains(resp, 'Yes please call me')
        self.assertEqual(resp.context['email_count'], 2)
        self.assertEqual(resp.context['wa_count'], 0)


class LeadDetailHeaderAndAuditTests(TestCase):
    """The lead page header (stage stepper) and the grouped website audit."""

    def setUp(self):
        from apps.accounts.models import User, Workspace
        from apps.leads.models import Lead
        self.user = User.objects.create_user(username='hdr', email='hdr@example.com', password='x-test-pass', is_approved=True)
        self.ws = Workspace.objects.create(name='Hdr WS', owner=self.user)
        self.lead = Lead.objects.create(workspace=self.ws, business_name="Orv's Collision", website='https://orvs.ca/', status='REPLIED')
        self.client.force_login(self.user)

    def _audit(self, **kw):
        from apps.scanner.models import WebsiteAudit
        base = dict(lead=self.lead, scanned_url='https://orvs.ca/', status_code=200, is_ssl=True, is_mobile_responsive=True,
                    page_status_ok=True, has_meta_description=True, has_h1=True, has_whatsapp_cta=False,
                    has_online_booking=False, has_online_ordering=False)
        base.update(kw)
        return WebsiteAudit.objects.create(**base)

    def test_stage_stepper_marks_done_current_and_todo(self):
        resp = self.client.get(reverse('leads:detail', args=[self.lead.pk]))
        states = {s['key']: s['state'] for s in resp.context['stage_steps']}
        self.assertEqual(states, {'NEW': 'done', 'CONTACTED': 'done', 'REPLIED': 'current',
                                  'INTERESTED': 'todo', 'PROPOSAL': 'todo', 'WON': 'todo'})
        self.assertContains(resp, 'name="status" value="PROPOSAL"')
        self.assertContains(resp, 'name="status" value="LOST"')

    def test_lost_lead_has_no_current_step(self):
        self.lead.status = 'LOST'
        self.lead.save()
        resp = self.client.get(reverse('leads:detail', args=[self.lead.pk]))
        self.assertNotIn('current', {s['state'] for s in resp.context['stage_steps']})

    def test_stepper_buttons_move_the_stage(self):
        self.client.post(reverse('crm:update_stage', args=[self.lead.pk]), {'status': 'PROPOSAL'})
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.status, 'PROPOSAL')

    def test_audit_is_grouped_and_scored(self):
        self._audit()
        resp = self.client.get(reverse('leads:detail', args=[self.lead.pk]))
        self.assertEqual([g['title'] for g in resp.context['audit_groups']], ['Technical', 'Search (SEO)', 'Conversion'])
        self.assertEqual((resp.context['audit_passed'], resp.context['audit_total']), (6, 10))
        self.assertEqual(resp.context['audit_pct'], 60)
        self.assertFalse(resp.context['audit_unreachable'])
        self.assertNotContains(resp, 'We could not open this website')

    def test_unreachable_site_is_never_shown_as_measured_gaps(self):
        self._audit(status_code=0, is_ssl=False, is_mobile_responsive=False, page_status_ok=False, is_simulated=True)
        resp = self.client.get(reverse('leads:detail', args=[self.lead.pk]))
        self.assertTrue(resp.context['audit_unreachable'])
        self.assertIsNone(resp.context['audit_pct'])
        self.assertContains(resp, 'We could not open this website')
        rows = {r['label']: r for g in resp.context['audit_groups'] for r in g['rows']}
        self.assertEqual(rows['SSL certificate']['state'], 'na')
        self.assertEqual(rows['Page status']['state'], 'bad')
        self.assertNotContains(resp, 'Missing SSL')

    def test_page_without_audit_offers_a_scan(self):
        resp = self.client.get(reverse('leads:detail', args=[self.lead.pk]))
        self.assertEqual(resp.context['audit_groups'], [])
        self.assertContains(resp, 'No website audit yet')
