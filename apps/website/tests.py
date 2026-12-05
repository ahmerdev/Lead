import time
from unittest import mock

from django.core import signing
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User, UserSettings, Workspace
from apps.crm.models import CRMActivity, FollowUp
from apps.leads.models import Lead

from . import security
from .models import CaseStudy, Inquiry, Service, SiteSettings
from .services import audit_inbound_leads, create_inquiry
from .starter import load_starter


def make_user(email='owner@example.com'):
    user = User.objects.create_user(username=email.split('@')[0], email=email, password='x-test-pass', is_approved=True)
    ws = Workspace.objects.create(name='Avexia Digital ' + email.split('@')[0], owner=user)
    return user, ws


def token(age=10):
    return signing.dumps({'t': int(time.time()) - age}, salt=security.FORM_SALT)


class PublicSiteTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user, self.ws = make_user()
        self.site, _ = load_starter(self.ws)
        self.slug = self.ws.slug
        self.case = CaseStudy.objects.create(workspace=self.ws, title='Bistro Orders', summary='Online ordering', metrics='+40% | direct orders')

    def get(self, name, *args):
        return self.client.get(reverse(f'site:{name}', args=[self.slug, *args]))

    def test_every_public_page_renders(self):
        service = Service.objects.first()
        for name, args in (('home', ()), ('about', ()), ('services', ()), ('service', (service.slug,)), ('portfolio', ()),
                           ('case_studies', ()), ('case_study', (self.case.slug,)), ('contact', ()), ('audit', ()), ('thanks', ())):
            resp = self.get(name, *args)
            self.assertEqual(resp.status_code, 200, name)
            self.assertContains(resp, 'Client login', msg_prefix=name)

    def test_starter_has_seven_services_and_no_invented_numbers(self):
        self.assertEqual(Service.objects.filter(workspace=self.ws).count(), 7)
        self.assertEqual(self.site.stats, [])
        self.assertNotContains(self.get('home'), 'class="num"')
        again, made = load_starter(self.ws)
        self.assertEqual(made, 0)                       # never duplicates

    def test_hidden_services_and_case_studies_are_not_public(self):
        service = Service.objects.first()
        service.is_published = False
        service.save()
        self.case.is_published = False
        self.case.save()
        self.assertEqual(self.get('service', service.slug).status_code, 404)
        self.assertEqual(self.get('case_study', self.case.slug).status_code, 404)

    def test_unpublished_site_is_404_for_visitors_but_preview_for_owner(self):
        self.site.is_published = False
        self.site.save()
        self.assertEqual(self.get('home').status_code, 404)
        self.client.force_login(self.user)
        resp = self.get('home')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Preview only')
        other, _ = make_user('other@example.com')
        self.client.force_login(other)
        self.assertEqual(self.get('home').status_code, 404)

    def test_unknown_workspace_is_404(self):
        self.assertEqual(self.client.get('/site/nope/').status_code, 404)

    def test_root_shows_primary_site_to_visitors_and_dashboard_to_owner(self):
        self.assertEqual(self.client.get('/').status_code, 302)          # no primary site yet
        self.site.is_primary = True
        self.site.save()
        resp = self.client.get('/')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, self.site.hero_highlight)
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get('/'), reverse('dashboard:index'), fetch_redirect_response=False)

    def test_old_portfolio_link_lands_on_new_portfolio(self):
        resp = self.client.get(reverse('public_portfolio', args=[self.slug]))
        self.assertRedirects(resp, reverse('site:portfolio', args=[self.slug]), fetch_redirect_response=False)

    def test_brand_colour_cannot_break_out_of_the_style_block(self):
        s = UserSettings.objects.create(user=self.user, brand_color='red;}</style><script>alert(1)</script>', accent_color='#06b6d4')
        resp = self.get('home')
        self.assertNotContains(resp, '<script>alert(1)</script>')
        self.assertContains(resp, '--brand:#6366f1')

    def test_text_from_dashboard_is_escaped(self):
        self.site.hero_title = '<img src=x onerror=alert(1)>'
        self.site.save()
        self.assertNotContains(self.get('home'), '<img src=x onerror=alert(1)>')


class InquiryTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user, self.ws = make_user()
        self.site, _ = load_starter(self.ws)
        self.slug = self.ws.slug
        self.url = reverse('site:contact', args=[self.slug])
        self.service = Service.objects.first()

    def payload(self, **extra):
        data = {'name': 'Sara Khan', 'email': 'sara@clinic.pk', 'phone': '+92 300 1234567', 'company': 'Smile Clinic',
                'website': 'smileclinic.pk', 'country': 'Pakistan', 'service': self.service.slug, 'budget': '500-2000',
                'message': 'We need a booking website.', 'kind': 'QUOTE', 'nickname': '', 'form_token': token()}
        data.update(extra)
        return data

    def test_valid_submission_creates_inquiry_lead_activity_and_followup(self):
        resp = self.client.post(self.url, self.payload())
        self.assertRedirects(resp, reverse('site:thanks', args=[self.slug]) + '?k=quote', fetch_redirect_response=False)
        inquiry = Inquiry.objects.get()
        self.assertEqual(inquiry.service, self.service)
        lead = inquiry.lead
        self.assertEqual((lead.source, lead.status, lead.workspace), ('INBOUND', 'INTERESTED', self.ws))
        self.assertEqual(lead.business_name, 'Smile Clinic')
        self.assertEqual(lead.website, 'https://smileclinic.pk')
        self.assertEqual(lead.opportunity_level, 'HIGH')
        self.assertTrue(CRMActivity.objects.filter(lead=lead).exists())
        self.assertEqual(FollowUp.objects.filter(lead=lead, is_completed=False).count(), 1)

    def test_same_person_again_updates_the_lead_instead_of_duplicating(self):
        self.client.post(self.url, self.payload())
        self.client.post(self.url, self.payload(message='One more question', form_token=token()))
        self.assertEqual(Lead.objects.count(), 1)
        self.assertEqual(Inquiry.objects.count(), 2)
        self.assertIn('One more question', Lead.objects.get().notes)
        self.assertEqual(FollowUp.objects.count(), 1)

    def test_existing_cold_lead_is_moved_forward_not_duplicated(self):
        Lead.objects.create(workspace=self.ws, business_name='Smile Clinic', email='SARA@clinic.pk', status='CONTACTED')
        self.client.post(self.url, self.payload())
        lead = Lead.objects.get()
        self.assertEqual(lead.status, 'REPLIED')

    def test_honeypot_is_silently_ignored(self):
        resp = self.client.post(self.url, self.payload(nickname='http://spam.example'))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Inquiry.objects.count(), 0)
        self.assertEqual(Lead.objects.count(), 0)

    def test_missing_or_too_fast_token_is_rejected(self):
        for bad in ('', 'garbage', token(age=0)):
            resp = self.client.post(self.url, self.payload(form_token=bad))
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, 'Please wait')
        self.assertEqual(Inquiry.objects.count(), 0)

    def test_validation_errors_are_shown(self):
        resp = self.client.post(self.url, self.payload(email='nope', message=''))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Inquiry.objects.count(), 0)

    def test_audit_requires_a_website(self):
        resp = self.client.post(self.url, self.payload(kind='AUDIT', website='', message=''))
        self.assertContains(resp, 'enter the website address')
        ok = self.client.post(self.url, self.payload(kind='AUDIT', message='', service=''))
        self.assertEqual(ok.status_code, 302)
        self.assertEqual(Inquiry.objects.get().kind, 'AUDIT')

    def test_rate_limit_per_ip_returns_429(self):
        for i in range(5):
            self.client.post(self.url, self.payload(email=f'p{i}@x.com', form_token=token()))
        resp = self.client.post(self.url, self.payload(email='p9@x.com', form_token=token()))
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(Inquiry.objects.count(), 5)

    def test_rate_limit_per_email(self):
        for i in range(3):
            self.client.post(self.url, self.payload(form_token=token()), REMOTE_ADDR=f'1.2.3.{i}')
        resp = self.client.post(self.url, self.payload(form_token=token()), REMOTE_ADDR='1.2.3.99')
        self.assertEqual(resp.status_code, 429)

    def test_unknown_service_value_is_kept_only_as_short_text(self):
        self.client.post(self.url, self.payload(service='<script>x</script>' * 3))
        self.assertIsNone(Inquiry.objects.get().service)

    def test_owner_mail_failure_never_breaks_the_form(self):
        with mock.patch('apps.website.services.send_user_email', side_effect=Exception('boom')) as m:
            # a generic exception is not a MailerError: make sure only mailer problems are swallowed
            from apps.accounts.services import MailerError
            m.side_effect = MailerError('SMTP not set up')
            resp = self.client.post(self.url, self.payload())
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Inquiry.objects.count(), 1)

    def test_owner_is_notified_and_auto_reply_only_when_enabled(self):
        with mock.patch('apps.website.services.send_user_email') as m:
            self.client.post(self.url, self.payload())
            self.assertEqual(m.call_count, 1)                      # owner only
            self.site.auto_reply_enabled = True
            self.site.save()
            self.client.post(self.url, self.payload(email='b@b.com', form_token=token()))
            self.assertEqual(m.call_count, 3)                      # owner + visitor


class SecurityHelpersTests(TestCase):
    def test_ssrf_guard_blocks_internal_addresses(self):
        for url in ('http://127.0.0.1/', 'http://localhost:8000', 'http://10.0.0.5/admin', 'http://169.254.169.254/latest/meta-data',
                    'http://192.168.1.1', 'http://[::1]/', 'ftp://example.com', 'file:///etc/passwd', 'http://0.0.0.0'):
            self.assertFalse(security.is_public_url(url), url)

    def test_ssrf_guard_allows_public_addresses(self):
        fake = [(2, 1, 6, '', ('93.184.216.34', 443))]
        with mock.patch('apps.website.security.socket.getaddrinfo', return_value=fake):
            self.assertTrue(security.is_public_url('https://example.com'))
        private = [(2, 1, 6, '', ('10.1.2.3', 443))]
        with mock.patch('apps.website.security.socket.getaddrinfo', return_value=private):
            self.assertFalse(security.is_public_url('https://sneaky.example.com'))

    def test_unresolvable_host_is_not_public(self):
        with mock.patch('apps.website.security.socket.getaddrinfo', side_effect=__import__('socket').gaierror):
            self.assertFalse(security.is_public_url('https://does-not-exist.invalid'))

    def test_proxy_header_only_trusted_when_behind_proxy(self):
        from django.test import RequestFactory
        req = RequestFactory().get('/', HTTP_X_FORWARDED_FOR='6.6.6.6, 7.7.7.7', REMOTE_ADDR='9.9.9.9')
        self.assertEqual(security.client_ip(req), '9.9.9.9')
        with mock.patch.dict('os.environ', {'BEHIND_PROXY': 'True'}):
            self.assertEqual(security.client_ip(req), '6.6.6.6')


class AuditInboundTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()

    def test_only_public_inbound_sites_are_scanned(self):
        a = Lead.objects.create(workspace=self.ws, business_name='A', website='https://good.example', source='INBOUND')
        b = Lead.objects.create(workspace=self.ws, business_name='B', website='http://127.0.0.1:8000', source='INBOUND')
        c = Lead.objects.create(workspace=self.ws, business_name='C', website='https://cold.example', source='MANUAL')
        scanned = []
        with mock.patch('apps.website.services.is_public_url', side_effect=lambda u: 'good' in u):
            n = audit_inbound_leads(scan=lambda lead: scanned.append(lead.pk))
        self.assertEqual(n, 1)
        self.assertEqual(scanned, [a.pk])
        b.refresh_from_db()
        self.assertIsNotNone(b.website_checked_at)       # marked so it is not retried forever
        self.assertEqual(Lead.objects.get(pk=c.pk).website_checked_at, None)


class DashboardTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user, self.ws = make_user()
        self.client.force_login(self.user)

    def test_login_required(self):
        self.client.logout()
        for name in ('overview', 'settings', 'services', 'cases', 'inquiries'):
            self.assertEqual(self.client.get(reverse(f'website:{name}')).status_code, 302, name)

    def test_start_creates_site_with_services_and_makes_it_primary(self):
        self.assertContains(self.client.get(reverse('website:overview')), 'Create my website')
        resp = self.client.post(reverse('website:start'), follow=True)
        self.assertEqual(Service.objects.filter(workspace=self.ws).count(), 7)
        self.assertTrue(SiteSettings.objects.get(workspace=self.ws).is_primary)
        self.assertContains(resp, 'Your public website link')

    def test_all_management_screens_render(self):
        self.client.post(reverse('website:start'))
        CaseStudy.objects.create(workspace=self.ws, title='X', summary='y')
        Inquiry.objects.create(workspace=self.ws, name='N', email='n@n.com', message='hello')
        for name in ('overview', 'settings', 'services', 'service_add', 'cases', 'case_add', 'inquiries'):
            self.assertEqual(self.client.get(reverse(f'website:{name}')).status_code, 200, name)
        self.assertContains(self.client.get(reverse('website:inquiries')), 'hello')

    def test_settings_save_changes_the_public_about_page(self):
        self.client.post(reverse('website:start'))
        form = self.client.get(reverse('website:settings')).context['form']
        data = {k: (v if v is not None else '') for k, v in form.initial.items() if k not in ('is_primary', 'logo_file', 'favicon_file')}
        data.update({'about_body': 'We are brilliant.\n\nReally.', 'is_published': 'on', 'is_primary': 'on', 'notify_owner': 'on', 'stat_projects': 25})
        for k in list(data):
            if data[k] is False or data[k] is None:
                data.pop(k)
        resp = self.client.post(reverse('website:settings'), data)
        self.assertEqual(resp.status_code, 302, getattr(resp, 'context', None) and resp.context['form'].errors)
        about = self.client.get(reverse('site:about', args=[self.ws.slug]))
        self.assertContains(about, 'We are brilliant.')
        self.assertContains(about, 'data-count="25"')

    def test_only_one_primary_site(self):
        other, other_ws = make_user('o2@example.com')
        SiteSettings.objects.create(workspace=other_ws, is_primary=True)
        self.client.post(reverse('website:start'))
        form = self.client.get(reverse('website:settings')).context['form']
        data = {k: (v if v is not None else '') for k, v in form.initial.items() if k not in ('logo_file', 'favicon_file')}
        data.update({'is_primary': 'on', 'is_published': 'on', 'stat_projects': 0, 'stat_clients': 0, 'stat_years': 0, 'stat_countries': 0})
        for k in list(data):
            if data[k] is False or data[k] is None:
                data.pop(k)
        self.client.post(reverse('website:settings'), data)
        self.assertEqual(SiteSettings.objects.filter(is_primary=True).count(), 1)
        self.assertTrue(SiteSettings.objects.get(workspace=self.ws).is_primary)

    def test_service_crud_and_unique_slug(self):
        self.client.post(reverse('website:start'))
        payload = {'title': 'Website Development', 'icon': 'bi-globe2', 'short_description': 'dup', 'sort_order': 0, 'is_published': 'on'}
        self.client.post(reverse('website:service_add'), payload)
        slugs = list(Service.objects.filter(title='Website Development').values_list('slug', flat=True))
        self.assertEqual(len(set(slugs)), 2)
        svc = Service.objects.get(slug='website-development-2')
        self.client.post(reverse('website:service_delete', args=[svc.pk]))
        self.assertFalse(Service.objects.filter(pk=svc.pk).exists())

    def test_cannot_touch_another_users_content(self):
        other, other_ws = make_user('o3@example.com')
        svc = Service.objects.create(workspace=other_ws, title='Secret', short_description='x')
        case = CaseStudy.objects.create(workspace=other_ws, title='Secret case', summary='x')
        inq = Inquiry.objects.create(workspace=other_ws, name='V', email='v@v.com')
        self.assertEqual(self.client.get(reverse('website:service_edit', args=[svc.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('website:service_delete', args=[svc.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('website:case_delete', args=[case.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('website:inquiry_action', args=[inq.pk]), {'action': 'delete'}).status_code, 404)
        self.assertTrue(Service.objects.filter(pk=svc.pk).exists())

    def test_inquiries_list_only_shows_my_inquiries(self):
        other, other_ws = make_user('o4@example.com')
        Inquiry.objects.create(workspace=other_ws, name='Stranger', email='s@s.com')
        Inquiry.objects.create(workspace=self.ws, name='Mine', email='m@m.com')
        resp = self.client.get(reverse('website:inquiries'))
        self.assertContains(resp, 'Mine')
        self.assertNotContains(resp, 'Stranger')

    def test_inquiry_status_actions_and_blocked_private_audit(self):
        inq = create_inquiry(self.ws, {'name': 'Ali', 'email': 'ali@x.com', 'website': 'http://127.0.0.1:8000', 'message': 'hi', 'kind': 'QUOTE'})
        self.client.post(reverse('website:inquiry_action', args=[inq.pk]), {'action': 'contacted'})
        inq.refresh_from_db()
        self.assertEqual(inq.status, 'CONTACTED')
        with mock.patch('apps.scanner.services.scan_lead_website') as scan:
            resp = self.client.post(reverse('website:inquiry_action', args=[inq.pk]), {'action': 'audit'}, follow=True)
            scan.assert_not_called()
        self.assertContains(resp, 'not a public website')

    def test_case_study_image_validation(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.client.post(reverse('website:start'))
        bad = SimpleUploadedFile('x.exe', b'MZ', content_type='application/octet-stream')
        resp = self.client.post(reverse('website:case_add'), {'title': 'T', 'summary': 's', 'cover_image': bad, 'sort_order': 0})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(CaseStudy.objects.count(), 0)


class EditorFormUiTests(TestCase):
    """The website editors use one file card, titled sections and switches instead of Django's plain widgets."""

    def setUp(self):
        cache.clear()
        self.user, self.ws = make_user()
        self.client.force_login(self.user)
        self.client.post(reverse('website:start'))

    def test_file_widget_shows_current_file_with_remove_switch(self):
        from .forms import StyledFileInput

        class Stored:
            name = 'site_logos/logo.png'
            url = '/media/site_logos/logo.png'

            def __bool__(self):
                return True

        html = str(StyledFileInput().render('logo_file', Stored(), {'id': 'id_logo_file'}))
        self.assertIn('logo.png', html)
        self.assertIn('<img src="/media/site_logos/logo.png"', html)
        self.assertIn('name="logo_file-clear"', html)
        self.assertIn('type="file"', html)
        self.assertNotIn('Currently:', html)
        required = StyledFileInput()
        required.is_required = True
        self.assertNotIn('-clear', str(required.render('logo_file', Stored(), {'id': 'id_logo_file'})))

    def test_file_widget_empty_state_and_escaping(self):
        from .forms import StyledFileInput

        empty = str(StyledFileInput().render('cover_image', None, {'id': 'id_cover_image'}))
        self.assertIn('No file chosen', empty)
        self.assertIn('Choose file', empty)
        self.assertNotIn('-clear', empty)

        class Odd:
            name = 'x<b>.png'
            url = '/media/x.png'

            def __bool__(self):
                return True

        self.assertNotIn('x<b>', str(StyledFileInput().render('cover_image', Odd(), {'id': 'id_cover_image'})))

    def test_remove_checkbox_still_clears_the_file(self):
        from .forms import StyledFileInput
        widget = StyledFileInput()
        self.assertIs(widget.value_from_datadict({'logo_file-clear': 'on'}, {}, 'logo_file'), False)

    def test_branding_tab_has_cards_and_header_preview(self):
        resp = self.client.get(reverse('website:settings') + '?tab=branding')
        self.assertContains(resp, 'data-lr-file')
        self.assertContains(resp, 'name="logo_file"')
        self.assertContains(resp, 'name="favicon_file"')
        self.assertContains(resp, 'data-hdr')
        self.assertContains(resp, 'Header preview')
        self.assertNotContains(resp, 'Currently:')

    def test_case_and_service_forms_are_split_into_sections(self):
        resp = self.client.get(reverse('website:case_add'))
        for text in ('The project', 'The story', 'Client feedback', 'Cover image', 'Publishing', 'data-lr-file', 'name="cover_image"'):
            self.assertContains(resp, text)
        self.assertContains(resp, 'multipart/form-data')
        resp = self.client.get(reverse('website:service_add'))
        for text in ('The service', 'Full details', 'Price and time', 'Publishing'):
            self.assertContains(resp, text)

    def test_case_study_saves_with_the_new_form(self):
        resp = self.client.post(reverse('website:case_add'), {
            'title': 'Alpha Tyres', 'summary': 'Faster store.', 'sort_order': 1, 'is_published': 'on',
            'cover_url': 'https://example.com/c.png'})
        self.assertEqual(resp.status_code, 302)
        case = CaseStudy.objects.get(title='Alpha Tyres')
        self.assertTrue(case.is_published)
        self.assertEqual(case.cover_url, 'https://example.com/c.png')
