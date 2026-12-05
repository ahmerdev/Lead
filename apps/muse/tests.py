from datetime import datetime
from unittest.mock import patch, MagicMock
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User, Workspace
from apps.leads.models import Lead
from apps.muse.models import (
    MuseSearchQuery,
    MuseSearchRun,
    MuseDiscoveredLead,
    MuseIntegrationSettings,
)
from apps.muse.schemas import DiscoveredPost, QualificationSchema, ResearchInstruction
from apps.muse.qualify import qualify_lead, match_service_category
from apps.muse.connectors.base import BaseSourceConnector
from apps.muse.connectors.reddit import RedditDiscoveryConnector
from apps.muse.connectors.google import GoogleDiscoveryConnector
from apps.muse.connectors.linkedin import LinkedInDiscoveryConnector
from apps.muse.connectors.facebook import FacebookDiscoveryConnector
from apps.muse.connectors.instagram import InstagramDiscoveryConnector
from apps.muse.connectors.twitter import XDiscoveryConnector
from apps.muse.services.muse_service import MuseService, MuseNotConfiguredError
from apps.muse.services.discovery_engine import execute_search_job, sync_to_main_lead
from apps.muse.services.export_service import export_leads_csv, export_leads_excel
from apps.muse.runner import stop_search_run, mark_stale_runs, run_inline
from apps.muse.outreach import generate_outreach_templates, save_as_ai_pitch


class BaseMuseTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='musetester',
            email='musetester@example.com',
            password='TestPassword123!',
            is_approved=True,
        )
        self.workspace = Workspace.objects.create(
            name='Test Agency',
            slug='test-agency-muse',
            owner=self.user,
        )
        self.client = Client()
        self.client.login(username='musetester@example.com', password='TestPassword123!')
        session = self.client.session
        session['active_workspace_id'] = self.workspace.id
        session.save()


class TestLeadQualification(BaseMuseTestCase):
    """Tests AI Qualification, intent detection, score calculation, and schema validation."""

    def test_high_intent_post_qualifies_with_budget(self):
        post = DiscoveredPost(
            platform='Reddit',
            external_id='reddit:test1',
            url='https://reddit.com/r/forhire/comments/123/hiring_django_dev',
            author_name='client_acme',
            requirement_text='[Hiring] We urgently need a Python Django developer to build a custom ERP and CRM system for our warehouse. Budget is $3,500.',
            raw_budget='$3,500',
            service_hint='ERP',
        )
        qual = qualify_lead(post, user=self.user)

        self.assertIsInstance(qual, QualificationSchema)
        self.assertTrue(qual.is_genuine_lead)
        self.assertEqual(qual.buying_intent, 'High')
        self.assertEqual(qual.urgency, 'High')
        self.assertGreaterEqual(qual.lead_score, 70)
        self.assertEqual(qual.budget_signal, '$3,500')
        self.assertIn(qual.service_category, ['ERP', 'CRM', 'Software Development'])
        self.assertTrue(len(qual.suggested_outreach_email) > 50)
        self.assertTrue(len(qual.suggested_outreach_linkedin) > 20)

    def test_low_intent_discussion_gets_low_score(self):
        post = DiscoveredPost(
            platform='Reddit',
            external_id='reddit:test2',
            url='https://reddit.com/r/learnprogramming/comments/456/how_to_learn',
            author_name='student101',
            requirement_text='How to learn Django in 2026? Looking for free tutorial videos or advice for beginners.',
            raw_budget='',
        )
        qual = qualify_lead(post, user=self.user)

        self.assertIsInstance(qual, QualificationSchema)
        self.assertEqual(qual.buying_intent, 'Low')
        self.assertLess(qual.lead_score, 50)

    def test_budget_never_fabricated_when_missing(self):
        post = DiscoveredPost(
            platform='Google',
            external_id='google:999',
            url='https://example.com/post',
            requirement_text='Looking to hire an agency to redesign our WordPress website ASAP.',
            raw_budget='',
        )
        qual = qualify_lead(post, user=self.user)
        self.assertEqual(qual.budget_signal, '')

    def test_match_service_category_taxonomy(self):
        self.assertEqual(match_service_category('Need a Figma UI/UX prototype for mobile app'), 'UI/UX Design')
        self.assertEqual(match_service_category('Looking for someone to fix our Shopify dropshipping store'), 'Shopify')
        self.assertEqual(match_service_category('Point of sale and barcode system for retail grocery'), 'POS')
        self.assertEqual(match_service_category('Google ranking and backlinks for dental clinic'), 'SEO and Digital Marketing')


class TestDeduplicationAndSync(BaseMuseTestCase):
    """Tests lead deduplication by platform/post_id, canonical URL, and sync to main Lead table."""

    def test_sync_to_main_lead_prevents_duplicate_records(self):
        post = DiscoveredPost(
            platform='Reddit',
            external_id='reddit:post_abc123',
            url='https://reddit.com/r/forhire/comments/abc123/hiring',
            canonical_url='https://reddit.com/r/forhire/comments/abc123/hiring',
            author_name='StartupFounder',
            requirement_text='[Hiring] Need a full-stack Django developer to build our SaaS MVP.',
            raw_contact_email='founder@startup.com',
            raw_contact_phone='+1 555 123 4567',
        )

        query = MuseSearchQuery.objects.create(
            workspace=self.workspace,
            name='Test Query',
            service_categories=['Software Development'],
            platforms=['Reddit'],
        )
        run = MuseSearchRun.objects.create(query=query, workspace=self.workspace)

        lead1 = MuseDiscoveredLead.objects.create(
            run=run,
            workspace=self.workspace,
            author_name='StartupFounder',
            platform='Reddit',
            post_url=post.url,
            external_post_id=post.external_id,
            requirement_text=post.requirement_text,
            service_category='Software Development',
            lead_score=85,
            is_qualified=True,
        )

        qual = qualify_lead(post, user=self.user)
        main_lead1 = sync_to_main_lead(self.workspace, lead1, post, qual)
        self.assertIsNotNone(main_lead1)
        self.assertEqual(main_lead1.source, 'MUSE_AI')
        self.assertEqual(main_lead1.business_name, 'StartupFounder')

        # Syncing again should return existing record without creating duplicates
        main_lead2 = sync_to_main_lead(self.workspace, lead1, post, qual)
        self.assertEqual(main_lead1.id, main_lead2.id)
        self.assertEqual(Lead.objects.filter(workspace=self.workspace, source='MUSE_AI').count(), 1)


class TestSourceConnectors(BaseMuseTestCase):
    """Tests each platform connector in isolation with proper error and health reporting."""

    def test_base_connector_canonicalize_url(self):
        conn = RedditDiscoveryConnector()
        dirty = 'https://www.reddit.com/r/forhire/comments/123/?utm_source=share&utm_medium=web2x&ref=home'
        clean = conn.canonicalize_url(dirty)
        self.assertNotIn('utm_source', clean)
        self.assertNotIn('ref', clean)
        self.assertEqual(clean, 'https://www.reddit.com/r/forhire/comments/123/')

    def test_base_connector_extract_budget(self):
        conn = RedditDiscoveryConnector()
        self.assertEqual(conn.extract_budget_mention('Our budget is $2,000 for this project'), '$2,000')
        self.assertEqual(conn.extract_budget_mention('Budget: $500 - $1,000'), '$500 - $1,000')
        self.assertEqual(conn.extract_budget_mention('Looking for free help'), '')

    def test_unconfigured_connectors_report_status_gracefully(self):
        linkedin = LinkedInDiscoveryConnector()
        health = linkedin.check_health()
        self.assertEqual(health['status'], 'auth_required')
        # Search returns empty list without raising
        results = linkedin.search(ResearchInstruction(query_name='test', custom_prompt='', target_services=[], target_platforms=[]))
        self.assertEqual(results, [])

        fb = FacebookDiscoveryConnector()
        self.assertFalse(fb.check_health()['available'])
        self.assertEqual(fb.search(ResearchInstruction(query_name='test', custom_prompt='', target_services=[], target_platforms=[])), [])

        insta = InstagramDiscoveryConnector()
        self.assertFalse(insta.check_health()['available'])

        x = XDiscoveryConnector()
        self.assertFalse(x.check_health()['available'])


class TestMuseServiceIntegration(BaseMuseTestCase):
    """Tests Muse connectivity diagnostics and verified failure reporting (never fake)."""

    def test_unconfigured_muse_status_reports_truthful_blocker(self):
        svc = MuseService(self.workspace)
        status = svc.get_integration_status()

        self.assertFalse(status['is_available'])
        self.assertIn(status['status'], ['NOT_CONFIGURED', 'AUTH_FAILED', 'ERROR'])
        self.assertIsNotNone(status['blocker'])

        # Attempting execution without credentials raises MuseNotConfiguredError
        instruction = ResearchInstruction(
            query_name='Test',
            custom_prompt='',
            target_services=['Software Development'],
            target_platforms=['Reddit'],
        )
        with self.assertRaises(MuseNotConfiguredError):
            svc.execute_research_task(instruction)

    def test_settings_encrypted_api_key(self):
        setting, _ = MuseIntegrationSettings.objects.get_or_create(workspace=self.workspace)
        setting.api_key = 'sk-meta-secret-key-12345'
        setting.save()

        # Reload from DB and verify encrypted storage
        reloaded = MuseIntegrationSettings.objects.get(id=setting.id)
        self.assertNotEqual(reloaded.api_key_enc, 'sk-meta-secret-key-12345')
        self.assertEqual(reloaded.api_key, 'sk-meta-secret-key-12345')


class TestBackgroundRunnerAndEngine(BaseMuseTestCase):
    """Tests end-to-end execution of search job and background runner lifecycle."""

    @patch.object(RedditDiscoveryConnector, 'search')
    @patch.object(RedditDiscoveryConnector, 'check_health')
    def test_execute_search_job_discovers_and_saves(self, mock_health, mock_search):
        mock_health.return_value = {'status': 'healthy', 'available': True, 'message': 'OK'}
        mock_search.return_value = [
            DiscoveredPost(
                platform='Reddit',
                external_id='reddit:mock_1',
                url='https://reddit.com/r/forhire/comments/mock_1',
                author_name='DevLead_Client',
                requirement_text='[Hiring] Looking for Django + ERP software engineer to build custom inventory system. Budget $5,000.',
                published_date=timezone.now(),
                raw_budget='$5,000',
                service_hint='ERP',
            )
        ]

        query = MuseSearchQuery.objects.create(
            workspace=self.workspace,
            name='ERP Discovery',
            service_categories=['ERP'],
            platforms=['Reddit'],
            min_score=50,
        )

        run = MuseSearchRun.objects.create(query=query, workspace=self.workspace)
        finished_run = execute_search_job(run.id)

        self.assertEqual(finished_run.status, 'COMPLETED')
        self.assertEqual(finished_run.total_discovered, 1)
        self.assertEqual(finished_run.qualified_count, 1)
        self.assertEqual(finished_run.hot_leads_count, 1)

        # Check that lead was created in MuseDiscoveredLead
        disc_lead = MuseDiscoveredLead.objects.get(run=run, external_post_id='reddit:mock_1')
        self.assertEqual(disc_lead.service_category, 'ERP')
        self.assertEqual(disc_lead.budget_signal, '$5,000')
        self.assertTrue(disc_lead.is_hot)
        self.assertIsNotNone(disc_lead.saved_lead)

    def test_stop_search_run(self):
        query = MuseSearchQuery.objects.create(workspace=self.workspace, name='Running Query')
        run = MuseSearchRun.objects.create(query=query, workspace=self.workspace, status='RUNNING')

        stopped = stop_search_run(run.id)
        self.assertTrue(stopped)
        run.refresh_from_db()
        self.assertEqual(run.status, 'CANCELLED')


class TestMuseViews(BaseMuseTestCase):
    """Tests HTTP views, authentication, permissions, and exports."""

    def test_unauthenticated_user_redirected(self):
        self.client.logout()
        resp = self.client.get(reverse('muse:dashboard'))
        self.assertEqual(resp.status_code, 302)

    def test_dashboard_renders_cleanly(self):
        resp = self.client.get(reverse('muse:dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Muse AI Lead Finder')
        self.assertContains(resp, 'Platform Intelligence')

    def test_create_search_view(self):
        post_data = {
            'name': 'WordPress & Shopify Search',
            'custom_prompt': 'Find client requirements for Shopify',
            'service_categories': ['Shopify', 'WordPress'],
            'platforms': ['Reddit', 'Google'],
            'target_locations': 'Worldwide',
            'target_industries': 'Retail',
            'date_range': '30d',
            'frequency': 'MANUAL',
            'max_results': 10,
            'min_score': 60,
            'start_now': '0',
        }
        resp = self.client.post(reverse('muse:search_create'), post_data)
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(MuseSearchQuery.objects.filter(workspace=self.workspace, name='WordPress & Shopify Search').exists())

    def test_export_csv_and_excel(self):
        query = MuseSearchQuery.objects.create(workspace=self.workspace, name='Export Test')
        run = MuseSearchRun.objects.create(query=query, workspace=self.workspace)
        MuseDiscoveredLead.objects.create(
            run=run,
            workspace=self.workspace,
            author_name='ExportClient',
            platform='Reddit',
            post_url='https://reddit.com/post1',
            external_post_id='reddit:exp1',
            requirement_text='Looking for Django developer',
            service_category='Software Development',
            lead_score=90,
            is_qualified=True,
        )

        # CSV Export
        resp_csv = self.client.get(reverse('muse:export_csv'))
        self.assertEqual(resp_csv.status_code, 200)
        self.assertEqual(resp_csv['Content-Type'], 'text/csv; charset=utf-8')
        self.assertIn(b'ExportClient', resp_csv.content)

        # Excel Export
        resp_xlsx = self.client.get(reverse('muse:export_excel'))
        self.assertEqual(resp_xlsx.status_code, 200)
        self.assertEqual(resp_xlsx['Content-Type'], 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

    def test_outreach_generator_flow(self):
        query = MuseSearchQuery.objects.create(workspace=self.workspace, name='Outreach Test')
        run = MuseSearchRun.objects.create(query=query, workspace=self.workspace)
        lead = MuseDiscoveredLead.objects.create(
            run=run,
            workspace=self.workspace,
            author_name='Sarah Jenkins',
            platform='LinkedIn',
            post_url='https://linkedin.com/posts/sarah-jenkins',
            external_post_id='li:post_789',
            requirement_text='Looking for a web development agency to build a custom customer portal.',
            service_category='Website Development',
            lead_score=80,
            is_qualified=True,
        )

        resp = self.client.get(reverse('muse:lead_outreach', kwargs={'pk': lead.pk}))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Personalized Outreach Generator')
        self.assertContains(resp, 'Sarah Jenkins')

        templates = generate_outreach_templates(lead)
        self.assertIn('Sarah Jenkins', templates['email_body'])
        self.assertIn('Website Development', templates['subject'])
