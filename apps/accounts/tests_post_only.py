"""Phase 1 security tests: state-changing endpoints must be POST-only and CSRF-protected."""
from django.test import TestCase, Client
from django.urls import reverse

from apps.accounts.models import User, Workspace


def make_user(email, **extra):
    user = User.objects.create_user(username=email.split('@')[0], email=email,
                                    password='x-test-pass', is_approved=True, **extra)
    Workspace.objects.create(name='WS ' + email, owner=user)
    return user


class GetIsRejectedTests(TestCase):
    """GET must return 405 and must never change anything (the 405 happens before any lookup)."""

    def setUp(self):
        self.admin = make_user('root@example.com', is_superuser=True, is_staff=True)
        self.client.force_login(self.admin)

    def _urls(self):
        return [
            reverse('logout'),
            reverse('accounts:super_admin_approve', args=[999999]),
            reverse('accounts:super_admin_reject', args=[999999]),
            reverse('accounts:super_admin_toggle_admin', args=[999999]),
            reverse('accounts:super_admin_delete', args=[999999]),
            reverse('proposals:send_email', args=[999999]),
            reverse('outreach:template_delete', args=[999999]),
            reverse('outreach:mark_sent', args=[999999, 999999]),
            reverse('ai_engine:approve_pitch', args=[999999]),
            reverse('crm:update_stage', args=[999999]),
            reverse('scanner:scan_lead', args=[999999]),
            reverse('ai_engine:generate_pitch', args=[999999]),
            reverse('proposals:send_whatsapp', args=[999999]),
            reverse('automation:auto_check_replies'),
        ]

    def test_get_returns_405(self):
        for url in self._urls():
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 405)

    def test_get_logout_keeps_session(self):
        self.client.get(reverse('logout'))
        self.assertEqual(self.client.get(reverse('accounts:super_admin')).status_code, 200)

    def test_get_does_not_modify_users(self):
        victim = make_user('victim@example.com')
        victim.is_approved = False
        victim.save(update_fields=['is_approved'])
        for name in ('super_admin_approve', 'super_admin_reject', 'super_admin_toggle_admin', 'super_admin_delete'):
            self.client.get(reverse('accounts:' + name, args=[victim.id]))
        victim.refresh_from_db()
        self.assertFalse(victim.is_approved)
        self.assertFalse(victim.is_superuser)
        self.assertTrue(User.objects.filter(pk=victim.pk).exists())


class PostWorksTests(TestCase):
    def setUp(self):
        self.admin = make_user('root@example.com', is_superuser=True, is_staff=True)
        self.client.force_login(self.admin)
        self.victim = make_user('victim@example.com')
        self.victim.is_approved = False
        self.victim.save(update_fields=['is_approved'])

    def test_approve_then_suspend(self):
        r = self.client.post(reverse('accounts:super_admin_approve', args=[self.victim.id]))
        self.assertEqual(r.status_code, 302)
        self.victim.refresh_from_db()
        self.assertTrue(self.victim.is_approved)
        self.client.post(reverse('accounts:super_admin_reject', args=[self.victim.id]))
        self.victim.refresh_from_db()
        self.assertFalse(self.victim.is_approved)

    def test_toggle_admin(self):
        self.client.post(reverse('accounts:super_admin_toggle_admin', args=[self.victim.id]))
        self.victim.refresh_from_db()
        self.assertTrue(self.victim.is_superuser)

    def test_delete_user_and_cannot_delete_self(self):
        self.client.post(reverse('accounts:super_admin_delete', args=[self.admin.id]))
        self.assertTrue(User.objects.filter(pk=self.admin.pk).exists())
        self.client.post(reverse('accounts:super_admin_delete', args=[self.victim.id]))
        self.assertFalse(User.objects.filter(pk=self.victim.pk).exists())

    def test_logout_post_ends_session(self):
        r = self.client.post(reverse('logout'))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get(reverse('accounts:super_admin')).status_code, 302)

    def test_super_admin_page_renders_post_forms_with_csrf(self):
        html = self.client.get(reverse('accounts:super_admin')).content.decode()
        self.assertIn('method="post"', html)
        self.assertIn('csrfmiddlewaretoken', html)
        self.assertNotIn('href="%s"' % reverse('accounts:super_admin_approve', args=[self.victim.id]), html)


class CsrfEnforcedTests(TestCase):
    """A POST without a CSRF token must be refused (403) and change nothing."""

    def test_missing_csrf_token_is_rejected(self):
        admin = make_user('root@example.com', is_superuser=True, is_staff=True)
        victim = make_user('victim@example.com')
        victim.is_approved = False
        victim.save(update_fields=['is_approved'])
        c = Client(enforce_csrf_checks=True)
        c.force_login(admin)
        r = c.post(reverse('accounts:super_admin_approve', args=[victim.id]))
        self.assertEqual(r.status_code, 403)
        victim.refresh_from_db()
        self.assertFalse(victim.is_approved)
        self.assertEqual(c.post(reverse('logout')).status_code, 403)
