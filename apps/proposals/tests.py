"""The public proposal page the client sees at /p/<token>/."""
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User, Workspace
from apps.leads.models import Lead
from apps.outreach.models import LeadMessage

from .models import Proposal
from .views import _scope_lines


class PublicProposalTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='owner', email='owner@example.com', password='x-test-pass', is_approved=True)
        self.ws = Workspace.objects.create(name='Avexia', owner=self.user)
        self.lead = Lead.objects.create(workspace=self.ws, business_name='Al-Noor Dental', city='Karachi', country='Pakistan',
                                        industry='Dental', status='CONTACTED')
        self.p = Proposal.objects.create(
            lead=self.lead, client_name='Al-Noor Dental', status='SENT', investment_amount='1250.00', currency='USD',
            scope_summary='- Responsive 5-page website\n* Online booking\n1. Local SEO basics\n\n  • Contact forms')
        self.url = reverse('public_proposal', args=[self.p.access_token])

    def test_scope_lines_are_cleaned(self):
        self.assertEqual(_scope_lines(self.p.scope_summary),
                         ['Responsive 5-page website', 'Online booking', 'Local SEO basics', 'Contact forms'])
        self.assertEqual(_scope_lines(''), [])

    def test_page_renders_the_proposal_and_marks_it_viewed(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Al-Noor Dental')
        self.assertContains(r, 'USD 1,250.00')
        self.assertContains(r, 'Responsive 5-page website')
        self.assertContains(r, 'Accept proposal')
        self.assertContains(r, 'noindex')
        self.p.refresh_from_db()
        self.assertIsNotNone(self.p.viewed_by_client_at)

    def test_unknown_token_is_404(self):
        import uuid
        self.assertEqual(self.client.get(reverse('public_proposal', args=[uuid.uuid4()])).status_code, 404)

    def test_accepting_marks_won_and_logs_it(self):
        r = self.client.post(self.url, {'action': 'accept', 'client_notes': 'Start next week'})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Your acceptance has been recorded')
        self.p.refresh_from_db()
        self.lead.refresh_from_db()
        self.assertEqual((self.p.status, self.lead.status, self.p.client_feedback), ('ACCEPTED', 'WON', 'Start next week'))
        self.assertTrue(LeadMessage.objects.filter(lead=self.lead, direction='INBOUND').exists())
        again = self.client.get(self.url)
        self.assertNotContains(again, 'Accept proposal')            # no second acceptance button
        self.assertContains(again, 'This proposal is accepted')

    def test_question_is_sent_to_the_agency(self):
        r = self.client.post(self.url, {'action': 'reply', 'message': 'Can we add an Instagram feed?'})
        self.assertContains(r, 'Your message was sent')
        self.assertTrue(LeadMessage.objects.filter(lead=self.lead, body__contains='Instagram').exists())
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.status, 'INTERESTED')

    def test_cancelled_proposal_has_no_accept_button(self):
        self.p.status = 'CANCELLED'
        self.p.save()
        r = self.client.get(self.url)
        self.assertNotContains(r, 'Accept proposal')
        self.assertContains(r, 'no longer open')


class ProposalCreationTests(TestCase):
    """A proposal needs a business email, and a draft must not push the lead to "Proposal Sent"."""

    def setUp(self):
        self.user = User.objects.create_user(username='owner2', email='owner2@example.com', password='x-test-pass', is_approved=True)
        self.ws = Workspace.objects.create(name='Avexia 2', owner=self.user)
        self.lead = Lead.objects.create(workspace=self.ws, business_name='Karachi Cafe', city='Karachi', country='Pakistan',
                                        industry='Restaurant', status='CONTACTED')
        self.client.force_login(self.user)
        self.url = reverse('proposals:create', args=[self.lead.id])

    def test_draft_does_not_move_the_lead_stage(self):
        r = self.client.post(self.url, {'scope_summary': '- Website'})
        self.assertEqual(r.status_code, 302)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.status, 'CONTACTED')
        self.assertTrue(Proposal.objects.filter(lead=self.lead, status='DRAFT').exists())

    def test_missing_business_email_blocks_creation(self):
        self.user.email = ''
        self.user.save()
        r = self.client.post(self.url, {'scope_summary': '- Website'})
        self.assertRedirects(r, reverse('accounts:settings') + '?tab=agency', fetch_redirect_response=False)
        self.assertFalse(Proposal.objects.filter(lead=self.lead).exists())

    def test_whatsapp_send_is_post_only(self):
        p = Proposal.objects.create(lead=self.lead, client_name='Karachi Cafe', status='DRAFT')
        self.assertEqual(self.client.get(reverse('proposals:send_whatsapp', args=[p.id])).status_code, 405)
