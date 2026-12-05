from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User, Workspace
from apps.accounts.services import get_user_settings
from apps.guide.views import setup_checklist


class GuideTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='g', email='g@example.com', password='x-test-pass', is_approved=True)
        self.ws = Workspace.objects.create(name='Guide WS', owner=self.user)

    def test_requires_login(self):
        r = self.client.get(reverse('guide:index'))
        self.assertEqual(r.status_code, 302)
        self.assertIn('login', r.url)

    def test_page_renders_all_sections_and_flow_chart(self):
        self.client.force_login(self.user)
        r = self.client.get(reverse('guide:index'))
        self.assertEqual(r.status_code, 200)
        for anchor in ('id="flow"', 'id="tools"', 'id="who"', 'id="replies"', 'id="kanban"', 'id="routine"', 'id="setup"', 'id="safety"', '<svg', 'Email Marketing', 'Live Chat'):
            self.assertContains(r, anchor)

    def test_checklist_reflects_settings(self):
        before = {c['label']: c['done'] for c in setup_checklist(self.user)}
        self.assertFalse(any(v for k, v in before.items() if 'SMTP' in k or 'URL' in k or 'Footer' in k))
        cfg = get_user_settings(self.user)
        cfg.smtp_host, cfg.smtp_username, cfg.smtp_password_enc = 'smtp.example.com', 'me@example.com', 'x'
        cfg.public_base_url = 'https://lead.example.com'
        cfg.email_footer = 'Avexia, 1 Road, Karachi'
        cfg.save()
        after = {c['label']: c['done'] for c in setup_checklist(self.user)}
        self.assertTrue(after['Email (SMTP) connected'])
        self.assertTrue(after['Public site URL set'])
        self.assertTrue(after['Footer with business name + address'])

    def test_sidebar_links_to_guide(self):
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse('guide:index')), reverse('guide:index'))
