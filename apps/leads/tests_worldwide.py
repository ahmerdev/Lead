"""Worldwide discovery: every country, many industries, any typed business type. No network (everything is mocked)."""
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User, Workspace

from . import discovery, worldwide
from .models import Lead


def make_user():
    user = User.objects.create_user(username='w', email='w@example.com', password='x-test-pass', is_approved=True)
    return user, Workspace.objects.create(name='W', owner=user)


class CatalogTests(TestCase):
    def test_countries(self):
        self.assertGreaterEqual(len(worldwide.COUNTRIES), 190)
        self.assertEqual(len(set(worldwide.COUNTRIES)), len(worldwide.COUNTRIES))
        for name in ('Pakistan', 'United States', 'Japan', 'Nigeria', 'Brazil'):
            self.assertIn(name, worldwide.COUNTRIES)

    def test_every_extra_industry_is_searchable_and_selectable(self):
        base_keys = {k for k, _ in Lead.INDUSTRY_CHOICES[:12]}
        self.assertGreaterEqual(len(worldwide.EXTRA_CHOICES), 40)
        choice_keys = {k for k, _ in Lead.INDUSTRY_CHOICES}
        for key, (label, filters) in worldwide.EXTRA_INDUSTRIES.items():
            self.assertNotIn(key, base_keys)
            self.assertIn(key, discovery.OSM_FILTERS)
            self.assertIn(key, choice_keys)
            self.assertTrue(filters and all(f.startswith('["') and f.endswith('"]') for f in filters), key)
        self.assertIn('Pharmacy', discovery.OSM_FILTERS)
        self.assertEqual(len(Lead.INDUSTRY_CHOICES), 12 + len(worldwide.EXTRA_CHOICES))

    def test_overpass_query_for_new_industry(self):
        q = discovery._build_query('Pharmacy', (1, 2, 3, 4), 20)
        self.assertIn('["amenity"="pharmacy"]', q)


class DiscoverTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()

    def fake_enrich(self, cand):
        return cand, {'final_url': cand['website'], 'email': 'info@' + cand['website'].split('//')[1]}

    def cand(self, name, industry='Other'):
        return {'external_id': f'n/{name}', 'business_name': name, 'website': f'https://{name.lower()}.example', 'phone': '1',
                'osm_email': '', 'city': 'Lagos', 'country': 'Nigeria', 'industry': industry}

    def test_keyword_search_uses_typed_word_and_skips_curated_and_overpass(self):
        with mock.patch.object(discovery, '_search_nominatim', return_value=[self.cand('Solar1')]) as nom, \
                mock.patch.object(discovery, '_geocode') as geo, mock.patch.object(discovery, '_enrich', side_effect=self.fake_enrich):
            res = discovery.discover_real_leads(self.ws, 'Restaurant', 'Nigeria', 'Lagos', 5, keyword='solar panel installer!!')
        self.assertEqual(nom.call_args.kwargs['term'], 'solar panel installer')
        geo.assert_not_called()
        self.assertEqual(len(res['created']), 1)
        self.assertEqual(res['created'][0].industry, 'Other')
        self.assertEqual(res['created'][0].country, 'Nigeria')

    def test_new_industry_key_is_kept(self):
        with mock.patch.object(discovery, '_search_nominatim', return_value=[self.cand('Chem1', 'Pharmacy')]) as nom, \
                mock.patch.object(discovery, '_geocode', return_value=None), mock.patch.object(discovery, '_enrich', side_effect=self.fake_enrich):
            res = discovery.discover_real_leads(self.ws, 'Pharmacy', 'Nigeria', 'Lagos', 5)
        self.assertEqual(nom.call_args.args[0], 'Pharmacy')
        self.assertEqual(res['created'][0].industry, 'Pharmacy')

    def test_unknown_industry_without_keyword_falls_back(self):
        with mock.patch.object(discovery, '_search_nominatim', return_value=[]) as nom, mock.patch.object(discovery, '_geocode', return_value=None):
            discovery.discover_real_leads(self.ws, 'Nonsense', 'Nigeria', 'Lagos', 5)
        self.assertEqual(nom.call_args.args[0], 'Restaurant')


class ViewTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()
        self.client.force_login(self.user)

    def test_page_lists_all_countries_and_more_industries(self):
        html = self.client.get(reverse('leads:find_leads')).content.decode()
        self.assertIn('Nigeria', html)
        self.assertIn('Vanuatu', html)
        self.assertIn('Pharmacy &amp; Chemist', html)
        self.assertIn('name="keyword"', html)

    def test_post_passes_keyword_country_and_city(self):
        with mock.patch('apps.leads.views.discover_real_leads', return_value={'created': [], 'duplicates': 0}) as d:
            self.client.post(reverse('leads:find_leads'), {'industry': 'Pharmacy', 'country': 'Nigeria', 'city': 'Lagos', 'count': 10, 'keyword': 'x ray'})
        args, kwargs = d.call_args
        self.assertEqual(args[1:5], ('Pharmacy', 'Nigeria', 'Lagos', '10'))
        self.assertEqual(kwargs['keyword'], 'x ray')

    def test_empty_city_defaults_to_country(self):
        with mock.patch('apps.leads.views.discover_real_leads', return_value={'created': [], 'duplicates': 0}) as d:
            self.client.post(reverse('leads:find_leads'), {'industry': 'Pharmacy', 'country': 'Vanuatu', 'city': '', 'count': 10})
        self.assertEqual(d.call_args.args[3], 'Vanuatu')
