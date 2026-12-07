"""The sidebar / mobile menu come from one list (NAV_GROUPS). These tests keep it honest."""
from django.test import RequestFactory, TestCase
from django.urls import resolve, reverse

from apps.accounts.context_processors import NAV_GROUPS, build_nav
from apps.accounts.models import User, Workspace
from apps.accounts.services import get_user_settings


def flat(groups):
    return [item for g in groups for item in g['items']]


class NavStructureTests(TestCase):
    def test_every_menu_url_exists(self):
        keys = [item['key'] for item in flat(build_nav(None, is_superuser=True))]
        expected = [entry[0] for _, items in NAV_GROUPS for entry in items] + ['superadmin']
        self.assertEqual(keys, expected, 'a menu item could not be reversed (wrong url name)')

    def test_worldwide_lead_search_is_a_real_menu_and_points_at_discovery(self):
        item = next(i for i in flat(build_nav(None)) if i['key'] == 'worldwide')
        self.assertEqual(item['label'], 'Worldwide Lead Search')
        self.assertEqual(item['url'], reverse('leads:find_leads'))

    def test_previously_hidden_pages_are_now_in_the_menu(self):
        urls = {i['url'] for i in flat(build_nav(None))}
        for name in ('automation:approvals', 'automation:replies', 'automation:searches', 'opportunities:index',
                     'outreach:campaigns', 'outreach:templates_list', 'reports:index', 'ai_engine:pitches_list'):
            self.assertIn(reverse(name), urls, name)

    def test_no_muse_anywhere(self):
        for item in flat(build_nav(None, is_superuser=True)):
            self.assertNotIn('muse', (item['label'] + item['url'] + item['key']).lower())

    def test_items_without_a_real_feature_are_not_listed(self):
        labels = ' '.join(i['label'] for i in flat(build_nav(None))).lower()
        self.assertNotIn('buying-intent', labels)        # not built yet: no dead menu entries
        self.assertNotIn('software prospect', labels)

    def test_super_admin_only_for_superusers(self):
        self.assertNotIn('superadmin', [i['key'] for i in flat(build_nav(None, False))])
        self.assertIn('superadmin', [i['key'] for i in flat(build_nav(None, True))])

    def test_keys_are_unique(self):
        keys = [i['key'] for i in flat(build_nav(None, True))]
        self.assertEqual(len(keys), len(set(keys)))

    def test_only_one_item_is_active_per_page(self):
        pages = ['leads:list', 'leads:find_leads', 'leads:gap_finder', 'automation:sequences', 'automation:searches',
                 'automation:approvals', 'automation:replies', 'outreach:inbox', 'outreach:campaigns', 'outreach:templates_list',
                 'ai_engine:pitches_list', 'dashboard:index', 'scanner:index', 'accounts:settings', 'website:overview',
                 'crm:kanban', 'reports:index', 'autoleads:dashboard', 'opportunities:index']
        for name in pages:
            active = [i['key'] for i in flat(build_nav(resolve(reverse(name)), True)) if i['active']]
            self.assertEqual(len(active), 1, f'{name}: {active}')

    def test_each_page_highlights_the_right_item(self):
        expect = {'leads:list': 'leads', 'leads:find_leads': 'worldwide', 'leads:gap_finder': 'gap',
                  'automation:sequences': 'sequences', 'automation:searches': 'daily', 'automation:approvals': 'approvals',
                  'automation:replies': 'replies', 'outreach:inbox': 'inbox', 'outreach:campaigns': 'campaigns',
                  'outreach:templates_list': 'templates', 'ai_engine:pitches_list': 'pitches'}
        for name, key in expect.items():
            active = [i['key'] for i in flat(build_nav(resolve(reverse(name)))) if i['active']]
            self.assertEqual(active, [key], name)


class NavRenderingTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='nav', email='nav@example.com', password='x-test-pass', is_approved=True)
        Workspace.objects.create(name='Nav WS', owner=self.user)
        self.client.force_login(self.user)

    def test_sidebar_and_mobile_menu_show_the_same_groups(self):
        html = self.client.get(reverse('leads:list')).content.decode()
        for title in ('Find Clients', 'Leads &amp; Research', 'CRM &amp; Outreach'):
            self.assertGreaterEqual(html.count(title), 2, title)     # once in the sidebar, once in the mobile menu
        self.assertGreaterEqual(html.count('Worldwide Lead Search'), 2)
        self.assertNotIn('Muse', html)

    def test_logged_out_pages_do_not_break(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse('login')).status_code, 200)

    def test_pitches_page_renders_and_lists_only_own_pitches(self):
        from apps.ai_engine.models import AIPitch
        from apps.leads.models import Lead
        mine = Lead.objects.create(workspace=self.user.owned_workspaces.first() if hasattr(self.user, 'owned_workspaces') else Workspace.objects.get(owner=self.user),
                                   business_name='Mine Co')
        AIPitch.objects.create(lead=mine, subject='Hello Mine', email_body='x')
        other = User.objects.create_user(username='o', email='o@example.com', password='x-test-pass', is_approved=True)
        theirs = Lead.objects.create(workspace=Workspace.objects.create(name='O', owner=other), business_name='Theirs Co')
        AIPitch.objects.create(lead=theirs, subject='Hello Theirs', email_body='x')
        response = self.client.get(reverse('ai_engine:pitches_list'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Mine Co')
        self.assertNotContains(response, 'Theirs Co')
        self.assertContains(response, 'Worldwide Lead Search')


class HelpCenterNumberTests(TestCase):
    """The sidebar Help Center button takes its WhatsApp number from Admin Settings and is shown to members only."""

    def setUp(self):
        self.admin = User.objects.create_user(username='admin', email='admin@example.com', password='x-test-pass', is_approved=True, is_superuser=True)
        self.member = User.objects.create_user(username='helper', email='helper@example.com', password='x-test-pass', is_approved=True, is_superuser=False)
        Workspace.objects.create(name='Member WS', owner=self.member)
        self.client.force_login(self.member)

    def page(self):
        return self.client.get(reverse('accounts:settings'), {'tab': 'profile'})

    def test_button_uses_admin_saved_number_for_members_and_hides_for_admin(self):
        from apps.accounts.models import PlatformSettings
        ps = PlatformSettings.load()
        ps.help_whatsapp_number = '+92 300 1234567'
        ps.save()
        html = self.page().content.decode()
        self.assertIn('wa.me/923001234567', html)
        self.assertIn('Help Center', html)

        self.client.force_login(self.admin)
        admin_html = self.page().content.decode()
        self.assertNotIn('Help Center', admin_html)

    def test_button_is_hidden_without_a_number(self):
        from apps.accounts.models import PlatformSettings
        ps = PlatformSettings.load()
        ps.help_whatsapp_number = ''
        ps.save()
        html = self.page().content.decode()
        self.assertNotIn('wa.me/', html.replace('wa.me/?', ''))
        self.assertNotIn('Help Center', html)

    def test_number_is_changed_in_super_admin_settings_and_validated(self):
        from apps.accounts.models import PlatformSettings
        self.client.force_login(self.admin)
        url = reverse('accounts:super_admin_settings')
        base = {'smtp_host': '', 'smtp_port': 587, 'smtp_security': 'TLS', 'smtp_username': '', 'from_name': 'LeadRadar AI', 'from_email': '', 'admin_notification_email': ''}
        self.client.post(url, {**base, 'help_whatsapp_number': '+971 50 123 4567'})
        self.assertEqual(PlatformSettings.load().help_whatsapp_number, '+971 50 123 4567')
        self.client.post(url, {**base, 'help_whatsapp_number': '12'})                 # too short: rejected, old value kept
        self.assertEqual(PlatformSettings.load().help_whatsapp_number, '+971 50 123 4567')

    def test_regular_whatsapp_settings_does_not_show_help_center_field(self):
        html = self.client.get(reverse('accounts:settings'), {'tab': 'whatsapp'}).content.decode()
        self.assertNotIn('name="help_whatsapp_number"', html)
