"""Phase 2A: duplicate detection, honest website status, worldwide filters. No network (everything is mocked)."""
import importlib
from unittest import mock

from django.apps import apps as django_apps
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User, Workspace

from . import dedupe, discovery, gap_finder, world_cities, worldwide
from .models import Lead
from .services import import_leads_from_csv


def make_user(name='p2a'):
    user = User.objects.create_user(username=name, email=f'{name}@example.com', password='x-test-pass', is_approved=True)
    return user, Workspace.objects.create(name='WS ' + name, owner=user)


class NormalizeTests(TestCase):
    def test_domain(self):
        self.assertEqual(dedupe.normalize_domain('https://www.Acme.com:443/menu?x=1'), 'acme.com')
        self.assertEqual(dedupe.normalize_domain('acme.pk/contact'), 'acme.pk')
        self.assertEqual(dedupe.normalize_domain(''), '')
        self.assertEqual(dedupe.normalize_domain('not a domain'), '')

    def test_social_and_map_links_are_not_identities(self):
        for url in ('https://facebook.com/one', 'https://www.instagram.com/x', 'https://linktr.ee/x', 'https://maps.app.goo.gl/abc',
                    'https://wa.me/123'):
            self.assertEqual(dedupe.normalize_domain(url), '', url)

    def test_phone(self):
        self.assertEqual(dedupe.normalize_phone('+92 300 1234567'), dedupe.normalize_phone('0300-1234567'))
        self.assertEqual(dedupe.normalize_phone('12345'), '')
        self.assertEqual(dedupe.normalize_phone(''), '')


class LeadModelTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()

    def test_keys_are_filled_on_save(self):
        lead = Lead.objects.create(workspace=self.ws, business_name='A', website='www.Acme.com/x', phone='+92 300 1234567')
        self.assertEqual(lead.domain_key, 'acme.com')
        self.assertEqual(lead.phone_key, dedupe.normalize_phone('+92 300 1234567'))

    def test_website_status_is_never_none_by_default(self):
        self.assertEqual(Lead.objects.create(workspace=self.ws, business_name='B').website_status, 'UNKNOWN')

    def test_website_makes_status_listed_and_removal_makes_it_unknown(self):
        lead = Lead.objects.create(workspace=self.ws, business_name='C', website='https://c.example')
        self.assertEqual(lead.website_status, 'LISTED')
        lead.website = ''
        lead.save()
        self.assertEqual(lead.website_status, 'UNKNOWN')

    def test_confirmed_none_survives_a_resave(self):
        lead = Lead.objects.create(workspace=self.ws, business_name='D', website_status='CONFIRMED_NONE')
        lead.notes = 'checked by phone'
        lead.save()
        self.assertEqual(lead.website_status, 'CONFIRMED_NONE')

    def test_update_fields_save_keeps_keys_in_sync(self):
        lead = Lead.objects.create(workspace=self.ws, business_name='E')
        lead.website = 'https://e.example'
        lead.save(update_fields=['website'])
        lead.refresh_from_db()
        self.assertEqual(lead.domain_key, 'e.example')
        self.assertEqual(lead.website_status, 'LISTED')


class FindExistingTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()
        self.old = Lead.objects.create(workspace=self.ws, business_name='Old Place', website='https://old.pk', phone='0300-1234567',
                                       city='Karachi', external_id='node/1')

    def test_each_identifier(self):
        self.assertEqual(dedupe.find_existing(self.ws, external_id='node/1')[1], 'source_id')
        self.assertEqual(dedupe.find_existing(self.ws, website='https://www.old.pk/menu')[1], 'domain')
        self.assertEqual(dedupe.find_existing(self.ws, phone='+92 300 1234567')[1], 'phone')

    def test_similar_names_are_not_merged(self):
        Lead.objects.create(workspace=self.ws, business_name='Pizza Hut Dubai Mall', city='Dubai', phone='+971 4 111 2222')
        hit, reason = dedupe.find_existing(self.ws, name='Pizza Hut Dubai Marina', city='Dubai')
        self.assertIsNone(hit)
        self.assertEqual(reason, '')

    def test_exact_name_and_city_without_other_identifiers_is_only_a_possible_duplicate(self):
        Lead.objects.create(workspace=self.ws, business_name='Al Noor Traders', city='Karachi')
        hit, reason = dedupe.find_existing(self.ws, name='al noor traders', city='karachi')
        self.assertEqual(reason, 'possible_name')
        self.assertIsNotNone(hit)

    def test_name_match_is_ignored_when_the_candidate_has_a_website_or_phone(self):
        Lead.objects.create(workspace=self.ws, business_name='Al Noor Traders', city='Karachi')
        hit, _ = dedupe.find_existing(self.ws, website='https://alnoor-new.pk', name='Al Noor Traders', city='Karachi')
        self.assertIsNone(hit)

    def test_other_workspace_is_never_matched(self):
        _, other = make_user('someone_else')
        self.assertIsNone(dedupe.find_existing(other, external_id='node/1')[0])

    def test_workspace_index_agrees_with_find_existing(self):
        idx = dedupe.WorkspaceIndex(self.ws)
        self.assertEqual(idx.check(ext='node/1'), 'source_id')
        self.assertEqual(idx.check(website='https://old.pk'), 'domain')
        self.assertEqual(idx.check(phone='03001234567'), 'phone')
        self.assertEqual(idx.check(name='OLD place', city='karachi'), 'possible_name')
        self.assertEqual(idx.check(name='Brand New', city='Karachi', phone='+92 321 7654321'), '')
        idx.add('node/9', 'https://new.pk', '', 'New One', 'Lahore')
        self.assertEqual(idx.check(website='new.pk'), 'domain')


class WebsiteStatusInGapFinderTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()

    def test_area_search_marks_not_listed_with_source_and_osm_link(self):
        elements = [{'type': 'node', 'id': 77, 'tags': {'name': 'Tiny Tea', 'phone': '+92 300 1234567', 'addr:state': 'Sindh'}}]
        with mock.patch('apps.leads.gap_finder.disc._geocode', return_value=(1, 2, 3, 4)), \
                mock.patch('apps.leads.gap_finder.disc._fetch_overpass_elements', return_value=elements):
            res = gap_finder.run_area_search(self.ws, 'Restaurant', 'Karachi', 'Pakistan', count=5)
        lead = res['created'][0]
        self.assertEqual(lead.website_status, 'NOT_LISTED')
        self.assertEqual(lead.website_status_source, 'OpenStreetMap')
        self.assertEqual(lead.source_url, 'https://www.openstreetmap.org/node/77')
        self.assertEqual(lead.state_province, 'Sindh')
        self.assertEqual(lead.client_type, 'WEB_GAP')
        self.assertIn('No website listed in OpenStreetMap', lead.gap_report)

    def test_same_phone_is_not_saved_twice(self):
        elements = [{'type': 'node', 'id': 1, 'tags': {'name': 'Tea House', 'phone': '+92 300 1234567'}}]
        with mock.patch('apps.leads.gap_finder.disc._geocode', return_value=(1, 2, 3, 4)), \
                mock.patch('apps.leads.gap_finder.disc._fetch_overpass_elements', return_value=elements):
            gap_finder.run_area_search(self.ws, 'Restaurant', 'Karachi', 'Pakistan', count=5)
            elements[0] = {'type': 'node', 'id': 2, 'tags': {'name': 'Tea House (new tag)', 'phone': '0300 1234567'}}
            res = gap_finder.run_area_search(self.ws, 'Restaurant', 'Karachi', 'Pakistan', count=5)
        self.assertEqual(Lead.objects.filter(source='GAP_FINDER').count(), 1)
        self.assertEqual(res['created'], [])

    def test_maps_place_with_nothing_read_is_not_called_a_no_website_lead(self):
        from apps.autoleads import qualify
        from apps.autoleads.models import LeadAgent
        agent = LeadAgent.objects.create(workspace=self.ws, name='x', keywords='cafe', city='Karachi', country='Pakistan', require_contact=False)
        empty = {'name': 'Mystery', 'category': '', 'rating': None, 'reviews': 0, 'address': '', 'phone': '', 'website': '',
                 'maps_url': '', 'place_key': 'k1', 'temp_closed': False}
        ev = qualify.evaluate(empty, agent, qualify.ExistingIndex(self.ws), auditor=lambda url: gap_finder.audit_presence(url, source='x'))
        self.assertFalse(ev['ok'])
        self.assertIn('website status unknown', ev['reason'])


class DiscoveryTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()

    def fake_enrich(self, cand):
        return cand, {'final_url': cand['website'], 'email': ''}

    def test_curated_samples_are_off_by_default(self):
        with mock.patch.object(discovery, '_search_nominatim', return_value=[]), mock.patch.object(discovery, '_geocode', return_value=None), \
                mock.patch.object(discovery, '_enrich', side_effect=self.fake_enrich):
            res = discovery.discover_real_leads(self.ws, 'Restaurant', 'Pakistan', 'Lahore', 5)
        self.assertEqual(res['created'], [])

    @override_settings(DISCOVERY_USE_CURATED=True)
    def test_curated_samples_can_be_switched_on(self):
        with mock.patch.object(discovery, '_search_nominatim', return_value=[]), mock.patch.object(discovery, '_geocode', return_value=None), \
                mock.patch.object(discovery, '_enrich', side_effect=self.fake_enrich):
            res = discovery.discover_real_leads(self.ws, 'Restaurant', 'Pakistan', 'Lahore', 3)
        self.assertGreaterEqual(len(res['created']), 1)

    def test_state_is_passed_on_and_saved_and_source_url_kept(self):
        cand = {'external_id': 'node/55', 'business_name': 'Sol', 'website': 'https://sol.example', 'phone': '', 'osm_email': '',
                'city': 'Austin', 'country': 'United States', 'industry': 'Other'}
        with mock.patch.object(discovery, '_search_nominatim', return_value=[cand]) as nom, mock.patch.object(discovery, '_enrich', side_effect=self.fake_enrich):
            res = discovery.discover_real_leads(self.ws, 'Other', 'United States', 'Austin', 3, keyword='solar', state='Texas')
        self.assertEqual(nom.call_args.kwargs['state'], 'Texas')
        lead = res['created'][0]
        self.assertEqual(lead.state_province, 'Texas')
        self.assertEqual(lead.source_url, 'https://www.openstreetmap.org/node/55')
        self.assertEqual(lead.website_status, 'LISTED')

    def test_existing_domain_is_a_duplicate(self):
        Lead.objects.create(workspace=self.ws, business_name='Sol', website='https://www.sol.example/about')
        cand = {'external_id': 'node/56', 'business_name': 'Sol Energy', 'website': 'https://sol.example', 'phone': '', 'osm_email': '',
                'city': 'Austin', 'country': 'United States', 'industry': 'Other'}
        with mock.patch.object(discovery, '_search_nominatim', return_value=[cand]), mock.patch.object(discovery, '_enrich', side_effect=self.fake_enrich):
            res = discovery.discover_real_leads(self.ws, 'Other', 'United States', 'Austin', 3, keyword='solar')
        self.assertEqual(res['created'], [])
        self.assertEqual(res['duplicates'], 1)

    def test_split_terms(self):
        self.assertEqual(discovery.split_terms('Lahore, Karachi; lahore\nMultan', limit=5), ['Lahore', 'Karachi', 'Multan'])
        self.assertEqual(len(discovery.split_terms('a,b,c,d,e,f,g', limit=4)), 4)


class ViewTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()
        self.client.force_login(self.user)

    def test_find_leads_searches_every_city_and_business_type(self):
        with mock.patch('apps.leads.views.discover_real_leads', return_value={'created': [], 'duplicates': 0}) as d:
            self.client.post(reverse('leads:find_leads'), {'industry': 'Other', 'country': 'Pakistan', 'city': 'Lahore, Karachi',
                                                           'count': 10, 'keyword': 'solar, battery', 'state': 'Punjab'})
        pairs = {(c.args[3], c.kwargs['keyword']) for c in d.call_args_list}
        self.assertEqual(pairs, {('Lahore', 'solar'), ('Lahore', 'battery'), ('Karachi', 'solar'), ('Karachi', 'battery')})
        self.assertTrue(all(c.kwargs['state'] == 'Punjab' for c in d.call_args_list))

    def test_seed_samples_is_post_only_and_clearly_fictional(self):
        url = reverse('leads:seed_samples')
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(Lead.objects.filter(workspace=self.ws).count(), 0)
        self.client.post(url)
        leads = Lead.objects.filter(workspace=self.ws)
        self.assertGreater(leads.count(), 0)
        for lead in leads:
            self.assertIn('[DEMO DATA]', lead.notes)
            self.assertEqual(lead.status, 'NEW')
            self.assertEqual(lead.source, 'MANUAL')

    def test_list_filters(self):
        Lead.objects.create(workspace=self.ws, business_name='Listed Co', website='https://listed.example', country='Pakistan', city='Lahore',
                            source='OSM', client_type='WEB_GAP', opportunity_score=80, state_province='Punjab')
        Lead.objects.create(workspace=self.ws, business_name='NoSite Co', country='Qatar', city='Doha', source='GAP_FINDER',
                            website_status='NOT_LISTED', opportunity_score=20)
        Lead.objects.create(workspace=self.ws, business_name='Unknown Co', country='Qatar', city='Doha')

        def names(**params):
            return sorted(l.business_name for l in self.client.get(reverse('leads:list'), params).context['leads'])

        self.assertEqual(names(website='NOT_LISTED'), ['NoSite Co'])
        self.assertEqual(names(website='UNKNOWN'), ['Unknown Co'])
        self.assertEqual(names(country='qatar'), ['NoSite Co', 'Unknown Co'])
        self.assertEqual(names(state='Punjab'), ['Listed Co'])
        self.assertEqual(names(source='GAP_FINDER'), ['NoSite Co'])
        self.assertEqual(names(client_type='WEB_GAP'), ['Listed Co'])
        self.assertEqual(names(client_type='none'), ['NoSite Co', 'Unknown Co'])
        self.assertEqual(names(min_score='70'), ['Listed Co'])
        self.assertEqual(names(website='nonsense'), ['Listed Co', 'NoSite Co', 'Unknown Co'])   # bad value is ignored, not an error

    def test_list_page_renders_website_status_wording(self):
        Lead.objects.create(workspace=self.ws, business_name='NoSite Co', website_status='NOT_LISTED', website_status_source='OpenStreetMap')
        Lead.objects.create(workspace=self.ws, business_name='Unknown Co')
        html = self.client.get(reverse('leads:list')).content.decode()
        self.assertIn('No website listed (OpenStreetMap)', html)
        self.assertIn('Website unknown', html)

    def test_gap_finder_accepts_several_cities(self):
        calls = []

        def fake(workspace, industry, city, country, count=15, min_size=0, state=''):
            calls.append((city, state))
            return {'created': [], 'refreshed': 0, 'skipped': 0, 'found': 0, 'possible_duplicates': []}

        with mock.patch('apps.leads.gap_finder.run_area_search', side_effect=fake):
            self.client.post(reverse('leads:gap_finder'), {'mode': 'area', 'industry': 'Restaurant', 'country': 'Pakistan',
                                                           'city': 'Karachi, Lahore', 'state': 'X'})
        self.assertEqual(calls, [('Karachi', 'X'), ('Lahore', 'X')])


class CsvImportTests(TestCase):
    def setUp(self):
        self.user, self.ws = make_user()

    def upload(self, text):
        return import_leads_from_csv(SimpleUploadedFile('l.csv', text.encode('utf-8')), self.ws)

    def test_missing_city_country_industry_are_not_invented(self):
        created, _ = self.upload('business name,website\nAcme Foods,acme.pk\n')
        self.assertEqual(created, 1)
        lead = Lead.objects.get(business_name='Acme Foods')
        self.assertEqual((lead.city, lead.country, lead.industry), ('', '', 'Other'))
        self.assertEqual(lead.website_status, 'LISTED')

    def test_blank_website_is_unknown_not_none(self):
        self.upload('business name,phone\nNo Site Co,+92 300 1112223\n')
        self.assertEqual(Lead.objects.get(business_name='No Site Co').website_status, 'UNKNOWN')

    def test_duplicates_are_skipped_and_reported(self):
        self.upload('business name,website,city\nAcme Foods,acme.pk,Karachi\n')
        created, errors = self.upload('business name,website,city\nAcme Foods Pvt,https://www.acme.pk/home,Lahore\nBeta,beta.pk,Lahore\n')
        self.assertEqual(created, 1)
        self.assertEqual(Lead.objects.filter(domain_key='acme.pk').count(), 1)
        self.assertTrue(any('duplicate' in e for e in errors))

    def test_state_and_source_url_columns(self):
        self.upload('business name,state,source url\nGamma,Texas,https://example.com/post/1\n')
        lead = Lead.objects.get(business_name='Gamma')
        self.assertEqual(lead.state_province, 'Texas')
        self.assertEqual(lead.source_url, 'https://example.com/post/1')
        self.assertEqual(lead.website, '')          # the source URL must not be mistaken for the business website


class CatalogTests(TestCase):
    def test_wholesale_and_distribution_are_searchable_choices(self):
        keys = {k for k, _ in Lead.INDUSTRY_CHOICES}
        for key in ('Wholesale', 'Distribution'):
            self.assertIn(key, keys)
            self.assertIn(key, discovery.OSM_FILTERS)

    def test_no_broken_city_entries(self):
        for country, cities in world_cities.PRESET_CITIES.items():
            for city in cities:
                self.assertTrue(len(city) >= 3 and '\\' not in city and city.strip(', ') == city, (country, city))
        self.assertIn('Manama', world_cities.PRESET_CITIES['Bahrain'])


class MigrationBackfillTests(TestCase):
    def test_backfill_fills_helper_columns_without_claiming_no_website(self):
        mig = importlib.import_module('apps.leads.migrations.0010_lead_worldwide_finder_fields')
        _, ws = make_user()
        a = Lead.objects.create(workspace=ws, business_name='A', website='https://www.a.example/x', phone='+92 300 1234567')
        b = Lead.objects.create(workspace=ws, business_name='B')
        Lead.objects.filter(pk__in=[a.pk, b.pk]).update(domain_key='', phone_key='', website_status='UNKNOWN', website_status_source='')
        mig.backfill(django_apps, None)
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual((a.domain_key, a.website_status), ('a.example', 'LISTED'))
        self.assertEqual(a.phone_key, dedupe.normalize_phone('+92 300 1234567'))
        self.assertEqual(b.website_status, 'UNKNOWN')
