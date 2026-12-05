"""The professional HTML version of outgoing emails."""
from django.test import TestCase

from apps.accounts.email_html import build_html_email, split_message
from apps.accounts.models import User
from apps.accounts.services import get_user_settings

BODY = """Hi Acme team,

I noticed your site (https://acme.com/) has no way to book online.

Regards,
Ali

You can see some of my recent live projects here:
https://example.org/portfolio/x?a=1&b=2

Ali Khan
Founder, Bytes

--
Bytes, Karachi

To stop receiving these emails: https://example.org/u/abc/"""


class HtmlEmailTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='ali', email='ali@example.com', password='x', full_name='Ali Khan', is_approved=True)
        s = get_user_settings(self.user)
        s.agency_name, s.brand_color, s.booking_link = 'Bytes Central', '#0a66c2', 'https://cal.example.com/15'
        s.email_signature = 'Ali Khan\nFounder, Bytes'
        s.save()

    def test_message_is_split_into_its_parts(self):
        paras, portfolio, sig, footer, unsub = split_message(BODY, 'Ali Khan\nFounder, Bytes')
        self.assertEqual(portfolio, 'https://example.org/portfolio/x?a=1&b=2')
        self.assertEqual(sig, ['Ali Khan', 'Founder, Bytes'])
        self.assertEqual(footer, 'Bytes, Karachi')
        self.assertEqual(unsub, 'https://example.org/u/abc/')
        self.assertEqual(paras[0], 'Hi Acme team,')

    def test_html_has_branding_buttons_and_unsubscribe(self):
        html = build_html_email(self.user, 'Quick idea', BODY)
        self.assertIn('Bytes Central', html)
        self.assertIn('Book a free 15-minute call', html)
        self.assertIn('See our recent work', html)
        self.assertIn('Unsubscribe', html)
        self.assertIn('href="https://acme.com/"', html)            # links in the text are clickable
        self.assertIn('a=1&amp;b=2', html)                        # and escaped
        self.assertIn('#0a66c2', html)

    def test_text_from_the_client_side_is_escaped(self):
        html = build_html_email(self.user, 'x', 'Hello <script>alert(1)</script> there')
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;script&gt;', html)

    def test_bad_brand_colour_falls_back(self):
        s = get_user_settings(self.user)
        s.brand_color = 'red;"><script>'
        s.save()
        html = build_html_email(self.user, 'x', 'Hi')
        self.assertNotIn('<script>', html)

    def test_sent_mail_carries_both_plain_and_html(self):
        from django.core import mail
        from django.test import override_settings
        from apps.accounts.services import send_user_email
        s = get_user_settings(self.user)
        s.smtp_host, s.smtp_username, s.smtp_password = 'smtp.example.com', 'ali@example.com', 'pw'
        s.save()
        with override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend'):
            from unittest import mock
            with mock.patch('apps.accounts.services._connection', return_value=mail.get_connection('django.core.mail.backends.locmem.EmailBackend')), \
                 mock.patch('apps.leads.email_verification.blocked_reason', return_value=''):
                send_user_email(self.user, 'client@acme.com', 'Quick idea', 'Hi there')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].body, 'Hi there')
        self.assertEqual(mail.outbox[0].alternatives[0][1], 'text/html')
        self.assertIn('Hi there', mail.outbox[0].alternatives[0][0])
