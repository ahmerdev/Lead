from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User, Workspace
from apps.leads.models import Lead
from apps.ai_engine.models import LeadInsight


class SmokeTests(TestCase):
    """Every main page must render for a logged-in user (catches template / URL mistakes)."""

    def test_main_pages_render(self):
        user = User.objects.create_user(username='s', email='s@example.com', password='x-test-pass', is_approved=True)
        ws = Workspace.objects.create(name='W', owner=user)
        lead = Lead.objects.create(workspace=ws, business_name='Smoke Co', email='a@smoke.co', website='https://smoke.co')
        LeadInsight.objects.create(lead=lead, summary='s', fit_services=[{'key': 'SEO', 'label': 'SEO', 'reason': 'r', 'priority': 1}],
                                   pain_points=['p'], researched_at=lead.created_at, provider='heuristic')
        self.client.force_login(user)
        names = [
            ('dashboard:index', []), ('reports:index', []), ('leads:list', []), ('leads:detail', [lead.pk]),
            ('proposals:list', []), ('automation:sequences', []), ('automation:replies', []), ('automation:approvals', []),
            ('automation:searches', []), ('accounts:settings', []), ('crm:kanban', []),
        ]
        for name, args in names:
            resp = self.client.get(reverse(name, args=args))
            self.assertEqual(resp.status_code, 200, name)
