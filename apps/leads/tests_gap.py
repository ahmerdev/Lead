from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import Workspace
from apps.leads import gap_finder
from apps.leads.models import Lead

User = get_user_model()

POOR_HTML = '<html><head><title>Hi</title></head><body><p>Welcome to our shop. We sell things and have been around for a long time.</p><footer>&copy; 2015</footer></body></html>'
GOOD_HTML = ('<html><head><title>Acme Foods - Karachi catering and takeaway</title><meta name="viewport" content="width=device-width">'
             '<meta name="description" content="Best food"><meta property="og:title" content="Acme">'
             '<script type="application/ld+json">{}</script><script>gtag("x");fbq("init")</script></head>'
             '<body><h1>Acme</h1><p>Order online today or book a table. Follow us on <a href="https://instagram.com/acme">Instagram</a>.</p>'
             '<footer>&copy; 2099</footer></body></html>')


class Resp:
    def __init__(self, text='', status=200, url='https://acme.pk/'):
        self.text, self.status_code, self.url = text, status, url
        self.content = text.encode()


def fake_get(html):
    def _get(url, **kw):
        if url.endswith('/sitemap.xml'):
            return Resp('<urlset></urlset>' if html is GOOD_HTML else '', 200 if html is GOOD_HTML else 404, url)
        return Resp(html, 200, 'https://acme.pk/')
    return _get


class SizeTests(TestCase):
    def test_branches_and_brand_raise_the_estimate(self):
        small, _ = gap_finder.size_from_tags({'name': 'x'})
        big, why = gap_finder.size_from_tags({'brand': 'Acme', 'opening_hours': '24/7', 'phone': '1', 'rooms': '120', 'stars': '4'}, branch_count=4)
        self.assertEqual(small, 0)
        self.assertGreater(big, 60)
        self.assertTrue(any('branches' in w for w in why))

    def test_score_is_capped(self):
        score, _ = gap_finder.size_from_tags({'brand': 'a', 'operator': 'b', 'rooms': '9', 'beds': '9', 'capacity': '9', 'stars': '5', 'building:levels': '12',
                                              'opening_hours': 'x', 'phone': '1', 'delivery': 'yes', 'takeaway': 'yes', 'payment:cards': 'yes'}, branch_count=9)
        self.assertLessEqual(score, 100)


class AuditTests(TestCase):
    def test_no_website_is_a_big_gap(self):
        a = gap_finder.audit_presence('')
        self.assertEqual(a['kind'], 'none')
        self.assertGreaterEqual(a['gap'], 60)
        self.assertIn('website', a['services'])

    def test_facebook_page_only_counts_as_no_real_site(self):
        a = gap_finder.audit_presence('https://www.facebook.com/acmefoods')
        self.assertEqual(a['kind'], 'social_only')
        self.assertGreaterEqual(a['gap'], 50)

    def test_private_addresses_are_never_fetched(self):
        with mock.patch('apps.leads.gap_finder.requests.get') as g:
            a = gap_finder.audit_presence('http://127.0.0.1:8000/')
        g.assert_not_called()
        self.assertEqual(a['kind'], 'skipped')

    @mock.patch('apps.leads.gap_finder.is_public_url', return_value=True)
    def test_poor_site_lists_real_findings(self, _):
        with mock.patch('apps.leads.gap_finder.requests.get', side_effect=fake_get(POOR_HTML)), \
                mock.patch('apps.leads.gap_finder.disc.is_live_response', return_value=True):
            a = gap_finder.audit_presence('acme.pk')
        text = ' '.join(a['findings'])
        for expected in ('mobile', 'meta description', 'analytics', 'outdated', 'sitemap'):
            self.assertIn(expected, text)
        self.assertGreater(a['gap'], 40)
        self.assertIn('seo', a['services'])

    @mock.patch('apps.leads.gap_finder.is_public_url', return_value=True)
    def test_good_site_has_a_small_gap(self, _):
        with mock.patch('apps.leads.gap_finder.requests.get', side_effect=fake_get(GOOD_HTML)), \
                mock.patch('apps.leads.gap_finder.disc.is_live_response', return_value=True):
            a = gap_finder.audit_presence('https://acme.pk')
        self.assertLess(a['gap'], 15, a['findings'])

    @mock.patch('apps.leads.gap_finder.is_public_url', return_value=True)
    def test_dead_site(self, _):
        import requests
        with mock.patch('apps.leads.gap_finder.requests.get', side_effect=requests.ConnectionError()), \
                mock.patch('apps.leads.gap_finder.requests.RequestException', requests.RequestException):
            a = gap_finder.audit_presence('https://gone.example.pk')
        self.assertEqual(a['kind'], 'dead')


class ParseTests(TestCase):
    def test_parse_list_formats(self):
        items = gap_finder.parse_list('Acme Foods | acmefoods.pk | Karachi\nacme2.com\nAl Noor Traders\n\n  City Lab , citylab.pk')
        self.assertEqual(items[0], {'business_name': 'Acme Foods', 'website': 'acmefoods.pk', 'city': 'Karachi'})
        self.assertEqual(items[1]['business_name'], 'acme2.com')
        self.assertEqual(items[2]['website'], '')
        self.assertEqual(items[3]['website'], 'citylab.pk')

    def test_parse_list_is_capped(self):
        self.assertEqual(len(gap_finder.parse_list('\n'.join(f'Biz {i}' for i in range(100)))), 40)


class RunTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='g', email='g@x.com', password='pw', is_approved=True)
        self.ws = Workspace.objects.create(name='G', owner=self.user)

    def test_list_audit_saves_scored_leads_best_first(self):
        res = gap_finder.run_list_audit(self.ws, 'Al Noor Traders | | Karachi\nFB Cafe | facebook.com/fbcafe')
        self.assertEqual(len(res['created']), 2)
        # no website was given -> nothing is checked and nothing is claimed
        unknown = Lead.objects.get(business_name='Al Noor Traders')
        self.assertEqual(unknown.source, 'GAP_FINDER')
        self.assertEqual(unknown.website, '')
        self.assertEqual(unknown.website_status, 'UNKNOWN')
        self.assertEqual(unknown.gap_score, 0)
        # a Facebook page is a measured fact: no real website of its own
        lead = Lead.objects.get(business_name='FB Cafe')
        self.assertEqual(lead.website_status, 'NOT_LISTED')
        self.assertGreaterEqual(lead.gap_score, 55)
        self.assertEqual(lead.opportunity_level, 'MEDIUM' if lead.opportunity_score < 70 else 'HIGH')
        self.assertIn('Website Development', lead.gap_report)
        self.assertIn('Website Development', lead.gap_service_labels)

    def test_second_run_updates_instead_of_duplicating(self):
        gap_finder.run_list_audit(self.ws, 'FB Cafe | facebook.com/fbcafe | Karachi')
        res = gap_finder.run_list_audit(self.ws, 'FB Cafe | facebook.com/fbcafe | Karachi')
        self.assertEqual(Lead.objects.filter(business_name='FB Cafe').count(), 1)
        # same name + city and no website / phone to compare: reported as a possible duplicate, never merged or overwritten
        self.assertEqual(len(res['possible_duplicates']), 1)
        self.assertEqual(res['created'], [])

    def test_same_domain_is_refreshed_not_duplicated(self):
        with mock.patch('apps.leads.gap_finder.audit_presence', return_value={'gap': 20, 'findings': ['x'], 'services': ['seo'], 'live': True, 'kind': 'site'}), \
                mock.patch('apps.leads.gap_finder.disc.check_website', return_value={}):
            gap_finder.run_list_audit(self.ws, 'Acme Foods | https://www.acmefoods.pk | Karachi')
            res = gap_finder.run_list_audit(self.ws, 'Acme Foods Ltd | acmefoods.pk | Lahore')
        self.assertEqual(Lead.objects.filter(domain_key='acmefoods.pk').count(), 1)
        self.assertEqual(res['refreshed'], 1)

    def test_empty_list_is_rejected(self):
        from apps.leads.discovery import DiscoveryError
        with self.assertRaises(DiscoveryError):
            gap_finder.run_list_audit(self.ws, '   \n ')

    def test_area_search_ranks_by_size_and_skips_uncontactable(self):
        elements = [
            {'type': 'node', 'id': 1, 'tags': {'name': 'Big Grill', 'phone': '+92 300 1', 'brand': 'Big', 'opening_hours': '10-23'}},
            {'type': 'node', 'id': 2, 'tags': {'name': 'Big Grill', 'phone': '+92 300 2', 'brand': 'Big'}},
            {'type': 'node', 'id': 3, 'tags': {'name': 'Tiny Tea', 'phone': '+92 300 3'}},
            {'type': 'node', 'id': 4, 'tags': {'name': 'No Contact Cafe'}},
        ]
        with mock.patch('apps.leads.gap_finder.disc._geocode', return_value=(1, 2, 3, 4)), \
                mock.patch('apps.leads.gap_finder.disc._fetch_overpass_elements', return_value=elements):
            res = gap_finder.run_area_search(self.ws, 'Restaurant', 'Karachi', 'Pakistan', count=10)
        names = [l.business_name for l in res['created']]
        self.assertEqual(names, ['Big Grill', 'Tiny Tea'])
        self.assertGreater(Lead.objects.get(business_name='Big Grill').size_score, Lead.objects.get(business_name='Tiny Tea').size_score)
        self.assertEqual(res['skipped'], 1)

    def test_min_size_filters_small_businesses(self):
        elements = [{'type': 'node', 'id': 3, 'tags': {'name': 'Tiny Tea', 'phone': '+92 300 3'}}]
        with mock.patch('apps.leads.gap_finder.disc._geocode', return_value=(1, 2, 3, 4)), \
                mock.patch('apps.leads.gap_finder.disc._fetch_overpass_elements', return_value=elements):
            res = gap_finder.run_area_search(self.ws, 'Restaurant', 'Karachi', 'Pakistan', min_size=30)
        self.assertEqual(res['created'], [])

    def test_unknown_city_gives_a_clear_error(self):
        from apps.leads.discovery import DiscoveryError
        with mock.patch('apps.leads.gap_finder.disc._geocode', return_value=None):
            with self.assertRaises(DiscoveryError):
                gap_finder.run_area_search(self.ws, 'Restaurant', 'Nowhereville', 'Pakistan')

    def test_scanning_a_no_website_gap_lead_keeps_its_score(self):
        from apps.scanner.services import scan_lead_website
        gap_finder.run_list_audit(self.ws, 'Al Noor Traders')
        lead = Lead.objects.get(business_name='Al Noor Traders')
        before = lead.opportunity_score
        scan_lead_website(lead)
        lead.refresh_from_db()
        self.assertEqual(lead.opportunity_score, before)


class ViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='v', email='v@x.com', password='pw', is_approved=True)
        self.ws = Workspace.objects.create(name='V', owner=self.user)

    def test_login_required(self):
        self.assertEqual(self.client.get(reverse('leads:gap_finder')).status_code, 302)

    def test_page_renders_and_list_post_works(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('leads:gap_finder')).status_code, 200)
        resp = self.client.post(reverse('leads:gap_finder'), {'mode': 'list', 'names': 'Al Noor Traders | | Karachi', 'industry': 'Other', 'country': 'Pakistan'}, follow=True)
        self.assertContains(resp, 'Al Noor Traders')
        self.assertContains(resp, 'no website')

    def test_user_only_sees_own_gap_leads(self):
        other = User.objects.create_user(username='o', email='o@x.com', password='pw', is_approved=True)
        ows = Workspace.objects.create(name='O', owner=other)
        Lead.objects.create(workspace=ows, business_name='Secret Co', source='GAP_FINDER', gap_score=90)
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(reverse('leads:gap_finder')), 'Secret Co')

    def test_unknown_city_shows_error_not_crash(self):
        self.client.force_login(self.user)
        with mock.patch('apps.leads.gap_finder.disc._geocode', return_value=None):
            resp = self.client.post(reverse('leads:gap_finder'), {'mode': 'area', 'city': 'Nope', 'country': 'X', 'industry': 'Restaurant'}, follow=True)
        self.assertContains(resp, 'Could not find')
