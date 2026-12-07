"""Tool branding (this dashboard) is separate from portfolio branding (what clients see)."""
import tempfile
from types import SimpleNamespace

from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.accounts import branding
from apps.accounts.models import User, UserSettings, Workspace
from apps.leads.models import Lead
from apps.proposals.models import Proposal


class BrandingMathTests(SimpleTestCase):
    def test_bad_colours_fall_back_to_the_default(self):
        self.assertEqual(branding.clean_hex('red;}</style><script>', '#4f46e5'), '#4f46e5')
        self.assertEqual(branding.clean_hex('#ABCDEF', '#000000'), '#abcdef')
        css = branding.theme_css('"><script>', 'url(x)')
        self.assertNotIn('<', css)
        self.assertIn('--lr-a:#ff5b26', css)

    def test_default_theme_is_exactly_tailwind_indigo(self):
        css = branding.theme_css(branding.DEFAULT_PRIMARY, branding.DEFAULT_ACCENT)
        self.assertIn('--lr-p-600:79 70 229;', css)
        self.assertIn('--lr-v-600:124 58 237;', css)
        self.assertIn('--lr-a2:#ff8c66;', css)

    def test_custom_main_colour_is_the_600_shade(self):
        css = branding.theme_css('#047857', '#f59e0b')
        self.assertIn('--lr-p-600:4 120 87;', css)
        self.assertIn('--lr-a:#f59e0b;', css)
        self.assertIn('--lr-a-rgb:245 158 11;', css)

    def test_font_link_only_for_non_default_fonts(self):
        self.assertEqual(branding.font_link('Plus Jakarta Sans'), '')
        self.assertIn('family=DM+Sans', branding.font_link('DM Sans'))
        self.assertNotIn('800', branding.font_link('Space Grotesk'))     # that font has no 800/900 weight: asking for it breaks the whole request

    def test_unknown_font_is_ignored(self):
        s = SimpleNamespace(tool_font_family='Evil;font', tool_name='', tool_logo_file=None, tool_logo_url='',
                            tool_primary_color='#4f46e5', tool_accent_color='#ff5b26')
        self.assertEqual(branding.tool_brand(s, {'Inter'})['font'], branding.DEFAULT_FONT)

    def test_default_flag(self):
        self.assertTrue(branding.tool_brand(None)['is_default'])
        self.assertFalse(branding.tool_brand(SimpleNamespace(tool_name='Acme'))['is_default'])


class ToolBrandingPageTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='owner', email='owner@example.com', password='x-test-pass', is_approved=True, is_superuser=True)
        self.ws = Workspace.objects.create(name='Avexia', owner=self.user)
        self.s = UserSettings.objects.create(user=self.user, agency_name='Client Agency', brand_color='#112233', font_family='Inter')
        self.client.force_login(self.user)
        self.url = reverse('accounts:settings')

    def test_members_cannot_see_or_submit_tool_branding(self):
        member = User.objects.create_user(username='mem', email='mem@example.com', password='x-test-pass', is_approved=True, is_superuser=False)
        Workspace.objects.create(name='Mem WS', owner=member)
        self.client.force_login(member)
        r = self.client.get(self.url + '?tab=tool')
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'name="tool_primary_color"')
        post_r = self.client.post(self.url + '?tab=tool', {'section': 'tool', 'tool_name': 'Hack'})
        self.assertEqual(post_r.status_code, 302)
        self.assertEqual(UserSettings.objects.get(user=member).tool_name, '')

    def _post(self, **data):
        base = {'section': 'tool', 'tool_name': '', 'tool_primary_color': '#4f46e5', 'tool_accent_color': '#ff5b26', 'tool_font_family': 'Plus Jakarta Sans'}
        base.update(data)
        return self.client.post(self.url + '?tab=tool', base)

    def test_both_branding_tabs_open_and_are_named_apart(self):
        tool = self.client.get(self.url + '?tab=tool')
        self.assertEqual(tool.status_code, 200)
        self.assertContains(tool, 'Tool Branding')
        self.assertContains(tool, 'name="tool_primary_color"')
        agency = self.client.get(self.url + '?tab=agency')
        self.assertContains(agency, 'Portfolio Branding Studio')
        self.assertNotContains(agency, 'name="tool_primary_color"')

    def test_saving_changes_the_dashboard_but_not_the_portfolio(self):
        r = self._post(tool_name='Acme Radar', tool_primary_color='#047857', tool_accent_color='#f59e0b', tool_font_family='Poppins')
        self.assertEqual(r.status_code, 302)
        self.s.refresh_from_db()
        self.assertEqual((self.s.tool_name, self.s.tool_primary_color, self.s.tool_accent_color, self.s.tool_font_family),
                         ('Acme Radar', '#047857', '#f59e0b', 'Poppins'))
        self.assertEqual((self.s.agency_name, self.s.brand_color, self.s.font_family), ('Client Agency', '#112233', 'Inter'))
        page = self.client.get(reverse('dashboard:index'))
        self.assertContains(page, '--lr-a:#f59e0b')
        self.assertContains(page, 'Acme Radar')
        self.assertContains(page, 'family=Poppins')

    def test_portfolio_form_does_not_touch_the_tool_branding(self):
        self._post(tool_name='Acme Radar', tool_primary_color='#047857')
        self.client.post(self.url + '?tab=agency', {'section': 'agency', 'agency_name': 'New Name', 'brand_color': '#445566', 'accent_color': '#10b981',
                                                    'font_family': 'Outfit', 'dark_mode': 'on'})
        self.s.refresh_from_db()
        self.assertEqual(self.s.brand_color, '#445566')
        self.assertEqual((self.s.tool_name, self.s.tool_primary_color), ('Acme Radar', '#047857'))

    def test_bad_colour_is_rejected_and_not_saved(self):
        self._post(tool_primary_color='red;}</style>')
        self.s.refresh_from_db()
        self.assertEqual(self.s.tool_primary_color, '#4f46e5')

    def test_unknown_font_is_rejected(self):
        self._post(tool_font_family='Comic Sans')
        self.s.refresh_from_db()
        self.assertEqual(self.s.tool_font_family, 'Plus Jakarta Sans')

    def test_back_to_default(self):
        self.s.tool_name, self.s.tool_primary_color, self.s.tool_logo_url = 'Acme', '#047857', 'https://example.com/l.png'
        self.s.save()
        r = self.client.post(self.url + '?tab=tool', {'section': 'tool', 'reset': '1'})
        self.assertEqual(r.status_code, 302)
        self.s.refresh_from_db()
        self.assertEqual((self.s.tool_name, self.s.tool_primary_color, self.s.tool_logo_url), ('', '#4f46e5', ''))
        self.assertEqual(self.s.brand_color, '#112233')

    def test_remove_saved_logo_link(self):
        self.s.tool_logo_url = 'https://example.com/l.png'
        self.s.save()
        self._post(tool_logo_url='https://example.com/l.png', remove_logo='on')
        self.s.refresh_from_db()
        self.assertEqual(self.s.tool_logo_url, '')

    def test_logo_link_shows_in_the_sidebar(self):
        self._post(tool_logo_url='https://example.com/logo.png')
        self.assertContains(self.client.get(reverse('dashboard:index')), 'src="https://example.com/logo.png"')

    def test_tool_name_cannot_break_the_page(self):
        self._post(tool_name='</title><script>alert(1)</script>')
        page = self.client.get(reverse('dashboard:index')).content.decode()
        self.assertNotIn('<script>alert(1)</script>', page)

    def test_clients_never_see_the_tool_branding(self):
        self._post(tool_name='Secret Tool Name', tool_primary_color='#047857', tool_accent_color='#f59e0b')
        lead = Lead.objects.create(workspace=self.ws, business_name='Al-Noor', city='Karachi', country='Pakistan', industry='Dental', status='CONTACTED')
        p = Proposal.objects.create(lead=lead, client_name='Al-Noor', status='SENT', investment_amount='100.00', currency='USD', scope_summary='- Site')
        self.client.logout()
        page = self.client.get(reverse('public_proposal', args=[p.access_token])).content.decode()
        self.assertNotIn('Secret Tool Name', page)
        self.assertNotIn('--lr-p-600', page)
        self.assertIn('#112233', page)                       # the portfolio brand colour is what clients get

    def test_logout_pages_still_get_default_colours(self):
        self.client.logout()
        r = self.client.get(reverse('login'))
        self.assertEqual(r.status_code, 200)
