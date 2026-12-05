from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User, Workspace
from apps.leads.models import Lead
from apps.outreach.models import LeadMessage
from apps.proposals.models import Proposal


def make_user(email='owner@example.com'):
    user = User.objects.create_user(username=email.split('@')[0], email=email, password='x-test-pass', is_approved=True)
    ws = Workspace.objects.create(name='WS ' + email, owner=user)
    return user, ws


def make_proposal(lead, status='DRAFT', amount='500.00'):
    return Proposal.objects.create(lead=lead, client_name=lead.business_name, scope_summary='x',
                                   investment_amount=Decimal(amount), status=status)


class DashboardTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()
        self.client.force_login(self.user)

    def test_empty_account_shows_zeros_not_fake_data(self):
        resp = self.client.get(reverse('dashboard:index'))
        self.assertEqual(resp.status_code, 200)
        ctx = resp.context
        self.assertEqual(ctx['total_leads'], 0)
        self.assertEqual(ctx['total_pipeline_val'], '0.00')
        self.assertEqual(ctx['won_revenue'], '0')
        self.assertEqual(ctx['total_proposals'], 0)
        self.assertEqual(ctx['audits_count'], 0)
        self.assertEqual(ctx['sectors'], [])
        self.assertEqual(ctx['activities'], [])
        self.assertIsNone(ctx['reply_rate'])
        self.assertNotContains(resp, '689,372')
        self.assertNotContains(resp, 'INV_0000')

    def test_numbers_come_from_the_database(self):
        l1 = Lead.objects.create(workspace=self.ws, business_name='A', status='PROPOSAL', opportunity_level='HIGH', industry='Dental')
        l2 = Lead.objects.create(workspace=self.ws, business_name='B', status='WON', industry='Dental')
        Lead.objects.create(workspace=self.ws, business_name='C', status='NEW', industry='Restaurant')
        make_proposal(l1, 'SENT', '1200.00')
        make_proposal(l2, 'ACCEPTED', '3000.00')
        make_proposal(l1, 'CANCELLED', '9999.00')  # must not count anywhere
        LeadMessage.objects.create(lead=l1, channel='EMAIL', direction='OUTBOUND', sender='me', recipient='a', subject='s', body='b')
        LeadMessage.objects.create(lead=l1, channel='EMAIL', direction='INBOUND', sender='a', recipient='me', subject='s', body='b')
        resp = self.client.get(reverse('dashboard:index'))
        ctx = resp.context
        self.assertEqual(ctx['total_leads'], 3)
        self.assertEqual(ctx['total_pipeline_val'], '1,200.00')
        self.assertEqual(ctx['won_revenue'], '3,000')
        self.assertEqual(ctx['sent_30'], 1)
        self.assertEqual(ctx['replies_30'], 1)
        self.assertEqual(ctx['reply_rate'], 100)
        self.assertEqual(ctx['pipeline']['won'], 1)
        self.assertEqual(len(ctx['chart_bars']), 8)
        self.assertEqual(sum(b['sent'] for b in ctx['chart_bars']), 1)
        self.assertEqual(ctx['sectors'][0]['name'], 'Dental & Clinic')
        self.assertEqual(ctx['sectors'][0]['count'], 2)

    def test_other_users_data_is_not_included(self):
        other, other_ws = make_user('other@example.com')
        lead = Lead.objects.create(workspace=other_ws, business_name='Not mine', status='WON')
        make_proposal(lead, 'ACCEPTED', '777.00')
        resp = self.client.get(reverse('dashboard:index'))
        self.assertEqual(resp.context['total_leads'], 0)
        self.assertEqual(resp.context['won_revenue'], '0')
        self.assertNotContains(resp, 'Not mine')

    def test_original_widgets_are_present(self):
        resp = self.client.get(reverse('dashboard:index'))
        for text in ('Pipeline Value', 'Daily Sending Limit', 'My Automation', 'Won Revenue', 'Outreach Activity', 'Recent Activities'):
            self.assertContains(resp, text)

    def test_approvals_count_is_shown(self):
        from apps.automation import services
        lead = Lead.objects.create(workspace=self.ws, business_name='Q', email='q@q.com')
        seq = services.create_sequence(self.ws, 'S')
        services.enroll_leads(seq, [lead])
        services.process_due(now=timezone.now() + timedelta(days=1), ignore_window=True)
        resp = self.client.get(reverse('dashboard:index'))
        self.assertEqual(resp.context['automation']['pending_approvals'], 1)
        self.assertContains(resp, '1 email waiting for approval')

    def test_new_website_inquiries_are_counted(self):
        from apps.website.models import Inquiry
        Inquiry.objects.create(workspace=self.ws, name='A', email='a@a.com')
        Inquiry.objects.create(workspace=self.ws, name='B', email='b@b.com', status='CLOSED')
        other, other_ws = make_user('o9@example.com')
        Inquiry.objects.create(workspace=other_ws, name='C', email='c@c.com')
        resp = self.client.get(reverse('dashboard:index'))
        self.assertEqual(resp.context['website_new_inquiries'], 1)
        self.assertContains(resp, '1 new website inquiry')

    def test_login_required(self):
        self.client.logout()
        resp = self.client.get(reverse('dashboard:index'))
        self.assertEqual(resp.status_code, 302)


class ReportsTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()
        self.client.force_login(self.user)

    def test_funnel_is_cumulative_and_lost_is_excluded(self):
        for status in ('NEW', 'CONTACTED', 'REPLIED', 'INTERESTED', 'PROPOSAL', 'WON', 'WON', 'LOST'):
            Lead.objects.create(workspace=self.ws, business_name=status, status=status)
        resp = self.client.get(reverse('reports:index'))
        funnel = resp.context['pipeline_data']
        self.assertEqual(funnel['NEW'], 7)        # everything except LOST
        self.assertEqual(funnel['CONTACTED'], 6)
        self.assertEqual(funnel['REPLIED'], 5)
        self.assertEqual(funnel['INTERESTED'], 4)
        self.assertEqual(funnel['PROPOSAL'], 3)
        self.assertEqual(funnel['WON'], 2)
        self.assertEqual(resp.context['lost_leads'], 1)
        values = list(funnel.values())
        self.assertEqual(values, sorted(values, reverse=True))

    def test_pipeline_value_counts_only_open_proposals(self):
        lead = Lead.objects.create(workspace=self.ws, business_name='L', status='PROPOSAL')
        make_proposal(lead, 'DRAFT', '100.00')
        make_proposal(lead, 'SENT', '200.00')
        make_proposal(lead, 'ACCEPTED', '400.00')
        make_proposal(lead, 'DECLINED', '800.00')
        make_proposal(lead, 'CANCELLED', '1600.00')
        resp = self.client.get(reverse('reports:index'))
        self.assertEqual(resp.context['pipeline_value'], Decimal('300.00'))
        self.assertEqual(resp.context['won_value'], Decimal('400.00'))


class ProposalStageTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()
        self.client.force_login(self.user)
        self.lead = Lead.objects.create(workspace=self.ws, business_name='L', status='PROPOSAL')

    def test_cancelling_the_only_open_proposal_steps_lead_back(self):
        p = make_proposal(self.lead, 'SENT')
        self.client.post(reverse('proposals:cancel', args=[p.pk]), {'action': 'cancel'})
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.status, 'INTERESTED')

    def test_lead_stays_in_proposal_stage_when_another_is_open(self):
        p1 = make_proposal(self.lead, 'SENT')
        make_proposal(self.lead, 'DRAFT')
        self.client.post(reverse('proposals:cancel', args=[p1.pk]), {'action': 'cancel'})
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.status, 'PROPOSAL')

    def test_deleting_the_only_proposal_steps_lead_back(self):
        p = make_proposal(self.lead, 'DRAFT')
        self.client.post(reverse('proposals:delete', args=[p.pk]))
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.status, 'INTERESTED')

    def test_won_lead_is_never_moved_back(self):
        self.lead.status = 'WON'
        self.lead.save()
        p = make_proposal(self.lead, 'ACCEPTED')
        self.client.post(reverse('proposals:delete', args=[p.pk]))
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.status, 'WON')

    def test_reopening_as_draft_does_not_claim_the_proposal_was_sent(self):
        # A reopened proposal is a draft again. The lead only returns to "Proposal Sent" when it is really sent.
        p = make_proposal(self.lead, 'SENT')
        self.client.post(reverse('proposals:cancel', args=[p.pk]), {'action': 'cancel'})
        self.client.post(reverse('proposals:cancel', args=[p.pk]), {'action': 'reopen'})
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.status, 'INTERESTED')
