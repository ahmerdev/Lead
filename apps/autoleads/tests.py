"""Tests for the Auto Lead Agent. They never touch the internet: the browser, website audits and AI are replaced."""
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import Workspace
from apps.autoleads import maps_scraper as ms
from apps.autoleads import qualify, runner
from apps.autoleads.models import AgentRun, LeadAgent
from apps.leads.models import Lead

User = get_user_model()


def audit(gap=60, services=('website', 'seo'), kind='none', live=False):
    return {'gap': gap, 'findings': ['x'], 'services': list(services), 'live': live, 'kind': kind}


def place(name='Spice Kitchen', **kw):
    base = {'name': name, 'category': 'Restaurant', 'rating': 4.4, 'reviews': 120, 'address': 'Block 5, Clifton, Karachi, Pakistan',
            'phone': '+923001234567', 'website': '', 'maps_url': 'https://maps.google.com/x', 'place_key': '0xabc:0x' + name[:3].encode().hex(),
            'temp_closed': False}
    base.update(kw)
    return base


class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='u', email='u@x.com', password='pw', is_approved=True)
        self.ws = Workspace.objects.create(name='W', owner=self.user)
        self.agent = LeadAgent.objects.create(workspace=self.ws, name='Karachi food', keywords='restaurant, cafe', city='Karachi, Lahore',
                                              country='Pakistan', per_run=3, min_gap=30)


# --------------------------------------------------------------------------
class CleaningTests(TestCase):
    def test_rating_reviews_phone_website(self):
        self.assertEqual(ms.parse_rating('4.5'), 4.5)
        self.assertEqual(ms.parse_rating('4,2 stars'), 4.2)
        self.assertIsNone(ms.parse_rating(''))
        self.assertIsNone(ms.parse_rating('9'))
        self.assertEqual(ms.parse_reviews('1,234 reviews'), 1234)
        self.assertEqual(ms.parse_reviews('(87)'), 87)
        self.assertEqual(ms.parse_reviews('2.1K reviews'), 2100)
        self.assertEqual(ms.parse_reviews(''), 0)
        self.assertEqual(ms.clean_phone('phone:tel:+92 300 1234567'), '+923001234567')
        self.assertEqual(ms.clean_phone('Phone: 0300 1234567'), '03001234567')
        self.assertEqual(ms.clean_phone('12'), '')
        self.assertEqual(ms.clean_website('https://www.google.com/url?q=https%3A%2F%2Facme.pk%2F&sa=D'), 'https://acme.pk/')
        self.assertEqual(ms.clean_website('https://acme.pk'), 'https://acme.pk')

    def test_place_key_prefers_google_feature_id(self):
        href = 'https://www.google.com/maps/place/X/data=!4m7!3m6!1s0x3eb33e06651d4bbf:0x9cf92f44555a0c23!8m2'
        self.assertEqual(ms.place_key(href), '0x3eb33e06651d4bbf:0x9cf92f44555a0c23')
        self.assertEqual(ms.place_key('', 'A', 'B'), ms.place_key('', 'A', 'B'))
        self.assertNotEqual(ms.place_key('', 'A', 'B'), ms.place_key('', 'A', 'C'))

    def test_normalise_skips_closed_and_nameless(self):
        self.assertIsNone(ms.normalise_place({'name': '', 'closed': False}))
        self.assertIsNone(ms.normalise_place({'name': 'X', 'closed': True}))
        p = ms.normalise_place({'name': 'Cafe Z', 'rating_text': '4.6', 'reviews_text': '(1,020)', 'phone': 'phone:tel:+92 21 111', 'website': '',
                                'address': 'Address: Main Rd, Karachi', 'url': 'https://www.google.com/maps/place/Cafe+Z'})
        self.assertEqual((p['name'], p['rating'], p['reviews'], p['address']), ('Cafe Z', 4.6, 1020, 'Main Rd, Karachi'))


class AgentModelTests(Base):
    def test_queries_are_keyword_x_city_and_capped(self):
        self.assertEqual(self.agent.queries(), [
            'restaurant in Karachi, Pakistan', 'cafe in Karachi, Pakistan', 'restaurant in Lahore, Pakistan', 'cafe in Lahore, Pakistan'])
        self.agent.keywords = '\n'.join(f'k{i}' for i in range(20))
        self.assertEqual(len(self.agent.queries()), 12)

    def test_due_schedule(self):
        from datetime import timedelta
        from django.utils import timezone
        now = timezone.now()
        self.assertTrue(self.agent.is_due(now))
        self.agent.last_run_at = now - timedelta(hours=2)
        self.assertFalse(self.agent.is_due(now))
        self.agent.last_run_at = now - timedelta(hours=24)
        self.assertTrue(self.agent.is_due(now))
        self.agent.is_active = False
        self.assertFalse(self.agent.is_due(now))


class QualifyTests(Base):
    def ev(self, p, a, mode='NEEDS', **agent_kw):
        for k, v in agent_kw.items():
            setattr(self.agent, k, v)
        self.agent.mode = mode
        return qualify.evaluate(p, self.agent, qualify.ExistingIndex(self.ws), auditor=lambda url: a, emailer=lambda url: 'info@spice.pk')

    def test_business_without_website_is_a_lead(self):
        ev = self.ev(place(), audit(60))
        self.assertTrue(ev['ok'])
        self.assertIn('website', ev['services'])
        self.assertIn('software', ev['services'])           # a busy restaurant also fits POS software
        self.assertGreater(ev['score'], 50)
        self.assertEqual(ev['city'], 'Karachi')

    def test_good_website_is_rejected(self):
        ev = self.ev(place(website='https://spice.pk'), audit(10, services=(), kind='site', live=True))
        self.assertFalse(ev['ok'])
        self.assertIn('looks fine', ev['reason'])

    def test_weak_website_is_accepted_and_email_found(self):
        ev = self.ev(place(website='https://spice.pk'), audit(45, services=('seo', 'redesign'), kind='site', live=True))
        self.assertTrue(ev['ok'])
        self.assertEqual(ev['email'], 'info@spice.pk')

    def test_agency_modes(self):
        agency = place('Pixel Digital Agency', category='Digital marketing agency', website='https://pixel.pk')
        a = audit(10, services=(), kind='site', live=True)
        self.assertFalse(self.ev(agency, a, 'NEEDS')['ok'])
        ev = self.ev(agency, a, 'AGENCIES')
        self.assertTrue(ev['ok'])
        self.assertTrue(ev['agency'])
        self.assertEqual(ev['services'], [])
        self.assertFalse(self.ev(place(), audit(60), 'AGENCIES')['ok'])
        self.assertTrue(self.ev(agency, a, 'BOTH')['ok'])
        self.assertTrue(self.ev(place(), audit(60), 'BOTH')['ok'])

    def test_quality_rules(self):
        self.assertIn('rating', self.ev(place(rating=3.1), audit(60), min_rating=4)['reason'])
        self.assertIn('reviews', self.ev(place(reviews=3), audit(60), min_reviews=20)['reason'])
        no_contact = self.ev(place(phone='', website=''), audit(60), require_contact=True)
        self.assertFalse(no_contact['ok'])
        self.assertTrue(self.ev(place(phone='', website=''), audit(60), require_contact=False)['ok'])
        self.assertFalse(self.ev(place(temp_closed=True), audit(60))['ok'])

    def test_duplicates_by_map_id_domain_phone_and_name(self):
        Lead.objects.create(workspace=self.ws, business_name='Old Place', website='https://old.pk', phone='0300-1234567', city='Karachi',
                            external_id='gmaps:0xabc:0x1')
        idx = qualify.ExistingIndex(self.ws)
        self.assertTrue(idx.has(place('A', place_key='0xabc:0x1'), 'Karachi'))
        self.assertTrue(idx.has(place('B', website='https://www.old.pk/contact', place_key='k2'), 'Karachi'))
        self.assertTrue(idx.has(place('C', phone='+92 300 1234567', place_key='k3'), 'Karachi'))
        self.assertTrue(idx.has(place('Old  Place!', place_key='k4', phone=''), 'karachi'))
        self.assertFalse(idx.has(place('Brand New', place_key='k5', phone='+923009999999'), 'Karachi'))
        # facebook pages are shared by many businesses and must not count as a duplicate domain
        Lead.objects.create(workspace=self.ws, business_name='FB One', website='https://facebook.com/one', city='X')
        self.assertFalse(qualify.ExistingIndex(self.ws).has(place('FB Two', website='https://facebook.com/two', place_key='k6', phone=''), 'Y'))

    def test_industry_guess(self):
        self.assertEqual(qualify.guess_industry({'category': 'Dental clinic', 'name': 'Smile'}), 'Dental')
        self.assertEqual(qualify.guess_industry({'category': 'Pizza restaurant', 'name': 'X'}), 'Restaurant')
        self.assertEqual(qualify.guess_industry({'category': 'Web designer', 'name': 'Pixel'}), 'IT Company')
        self.assertEqual(qualify.guess_industry({'category': 'Digital marketing agency', 'name': 'X'}), 'Advertising')
        self.assertEqual(qualify.guess_industry({'category': 'Yacht club', 'name': 'X'}, fallback='Other'), 'Other')


class RunnerTests(Base):
    def fake_scraper(self, places):
        calls = []

        def scraper(query, limit=30, log_fn=None):
            calls.append((query, limit))
            for p in places:
                yield dict(p)
        scraper.calls = calls
        return scraper

    def run_it(self, places, **kw):
        scraper = self.fake_scraper(places)
        audits = kw.pop('audits', None) or (lambda url: audit(60) if not url else audit(10, services=(), kind='site', live=True))
        run = runner.run_agent(self.agent, scraper=scraper, auditor=audits, emailer=lambda u: '',
                               researcher=kw.pop('researcher', lambda lead, user=None: None), **kw)
        return run, scraper

    def test_saves_only_proper_leads_and_stops_at_per_run(self):
        places = [place(f'Shop {i}', place_key=f'0x1:0x{i}', phone=f'+9230000000{i}') for i in range(6)]
        places.insert(1, place('Good Site Cafe', place_key='0x9:0x9', website='https://good.pk', phone='+923111111111'))
        run, scraper = self.run_it(places)
        self.assertEqual(run.status, 'DONE')
        self.assertEqual(run.saved, 3)                       # per_run = 3
        self.assertEqual(run.skipped, 1)                     # the good-site cafe
        self.assertEqual(len(scraper.calls), 1)              # stopped before the next search
        leads = Lead.objects.filter(workspace=self.ws, source='MAPS_AGENT')
        self.assertEqual(leads.count(), 3)
        lead = leads.first()
        self.assertTrue(lead.external_id.startswith('gmaps:'))
        self.assertGreaterEqual(lead.gap_score, 60)
        self.assertIn('Google Maps', lead.gap_report)
        self.assertIn('Auto Lead Agent', lead.notes)
        self.assertEqual(sorted(run.lead_ids), sorted(leads.values_list('pk', flat=True)))
        self.agent.refresh_from_db()
        self.assertEqual((self.agent.last_found, self.agent.total_found), (3, 3))
        self.assertIsNotNone(self.agent.last_run_at)

    def test_second_run_skips_what_is_already_saved(self):
        places = [place(f'Shop {i}', place_key=f'0x1:0x{i}', phone=f'+9230000000{i}') for i in range(3)]
        self.agent.per_run = 10
        self.run_it(places)
        run2, _ = self.run_it(places)
        self.assertEqual(run2.saved, 0)
        self.assertEqual(run2.duplicates, 3 * len(self.agent.queries()))
        self.assertEqual(Lead.objects.filter(workspace=self.ws).count(), 3)

    def test_goes_on_to_next_search_when_first_has_too_few(self):
        self.agent.per_run = 4
        places = [place(f'Shop {i}', place_key=f'0x1:0x{i}', phone=f'+9230000000{i}') for i in range(2)]
        run, scraper = self.run_it(places)
        self.assertGreater(len(scraper.calls), 1)
        self.assertEqual(run.saved, 2)                       # same two places: the rest are duplicates

    def test_research_and_sequence_enrolment(self):
        from apps.automation.models import Sequence, SequenceStep
        seq = Sequence.objects.create(workspace=self.ws, name='S')
        SequenceStep.objects.create(sequence=seq, order=1, subject='Hi', body='Hello')
        self.agent.sequence = seq
        researched = []
        places = [place('Mail Shop', place_key='0x2:0x1', website='https://mail.pk', phone='+923001111111')]
        run, _ = self.run_it(places, audits=lambda url: audit(50, services=('seo',), kind='site', live=True),
                             researcher=lambda lead, user=None: researched.append(lead.pk))
        self.assertEqual(run.saved, 1)
        self.assertEqual(run.researched, 1)
        self.assertEqual(len(researched), 1)
        self.assertEqual(run.enrolled, 0)                    # no email on the lead -> nothing to enrol
        lead = Lead.objects.get(pk=researched[0])
        lead.email = 'owner@mail.pk'
        lead.save()
        from apps.automation.services import enroll_leads
        self.assertEqual(enroll_leads(seq, [lead])['enrolled'], 1)

    def test_scrape_error_is_reported_not_raised(self):
        def boom(query, limit=30, log_fn=None):
            raise ms.ScrapeError('Google asked for a human check')
            yield
        run = runner.run_agent(self.agent, scraper=boom, auditor=lambda u: audit(), emailer=lambda u: '', researcher=lambda l, user=None: None)
        self.assertEqual(run.status, 'FAILED')
        self.assertIn('human check', run.error)
        self.agent.refresh_from_db()
        self.assertIn('human check', self.agent.last_error)

    def test_unexpected_crash_never_leaves_run_stuck(self):
        def boom(query, limit=30, log_fn=None):
            raise ValueError('kaboom')
            yield
        run = runner.run_agent(self.agent, scraper=boom, auditor=lambda u: audit(), emailer=lambda u: '', researcher=lambda l, user=None: None)
        self.assertNotEqual(run.status, 'RUNNING')
        self.assertIn('kaboom', run.error)

    def test_agencies_are_saved_with_agency_note(self):
        self.agent.mode = 'AGENCIES'
        places = [place('Pixel Agency', category='Web design company', website='https://pixel.pk', place_key='0x3:0x1')]
        run, _ = self.run_it(places, audits=lambda url: audit(5, services=(), kind='site', live=True))
        self.assertEqual(run.saved, 1)
        lead = Lead.objects.get(business_name='Pixel Agency')
        self.assertEqual(lead.gap_score, 0)
        self.assertIn('Agency prospect', lead.gap_report)
        self.assertIn('agency prospect', lead.notes)

    def test_one_run_at_a_time_and_stale_runs_are_closed(self):
        from datetime import timedelta
        from django.utils import timezone
        run, err = runner.start_run(self.agent)
        self.assertIsNone(err)
        again, err = runner.start_run(self.agent)
        self.assertIsNone(again)
        self.assertIn('already running', err)
        AgentRun.objects.filter(pk=run.pk).update(updated_at=timezone.now() - timedelta(minutes=30))
        runner.mark_stale_runs()
        run.refresh_from_db()
        self.assertEqual(run.status, 'FAILED')
        again, err = runner.start_run(self.agent)
        self.assertIsNone(err)

    def test_spawn_run_starts_a_separate_process(self):
        with mock.patch('apps.autoleads.runner.subprocess.Popen') as popen, mock.patch('apps.autoleads.runner.settings') as st, \
                mock.patch('apps.autoleads.runner.os.makedirs'), mock.patch('builtins.open', mock.mock_open()):
            st.BASE_DIR = '/tmp/proj'
            run, err = runner.spawn_run(self.agent)
        self.assertIsNone(err)
        cmd = popen.call_args[0][0]
        self.assertIn('run_lead_agents', cmd)
        self.assertEqual(cmd[cmd.index('--agent') + 1], str(self.agent.pk))
        self.assertEqual(cmd[cmd.index('--run') + 1], str(run.pk))

    def test_spawn_failure_marks_run_failed(self):
        with mock.patch('apps.autoleads.runner.subprocess.Popen', side_effect=OSError('nope')), mock.patch('apps.autoleads.runner.os.makedirs'), \
                mock.patch('builtins.open', mock.mock_open()):
            run, err = runner.spawn_run(self.agent)
        self.assertIsNone(run)
        self.assertIn('nope', err)
        self.assertEqual(AgentRun.objects.get().status, 'FAILED')

    def test_due_agents(self):
        self.assertEqual(runner.due_agents(), [self.agent])
        self.agent.is_active = False
        self.agent.save()
        self.assertEqual(runner.due_agents(), [])


# --------------------------------------------------------------------------
FORM = {'name': 'Karachi clinics', 'keywords': 'dental clinic\nprivate clinic', 'country': 'Pakistan', 'city': 'Karachi',
        'mode': 'BOTH', 'per_run': '20', 'min_gap': '40', 'min_rating': '4.0', 'min_reviews': '10', 'require_contact': 'on',
        'auto_research': 'on', 'run_every_hours': '12'}


class ViewTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)

    def test_login_required(self):
        self.client.logout()
        r = self.client.get(reverse('autoleads:dashboard'))
        self.assertEqual(r.status_code, 302)
        self.assertIn('login', r.url)

    def test_dashboard_renders_and_lists_leads(self):
        Lead.objects.create(workspace=self.ws, business_name='Found Biz', source='MAPS_AGENT', gap_score=70, gap_services='website,seo,software',
                            phone='0300 111', city='Karachi')
        r = self.client.get(reverse('autoleads:dashboard'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Found Biz')
        self.assertContains(r, 'Custom Software / POS / ERP / CRM')
        self.assertContains(r, 'Karachi food')

    def test_create_edit_toggle_delete(self):
        r = self.client.post(reverse('autoleads:agent_create'), FORM)
        self.assertRedirects(r, reverse('autoleads:dashboard'), fetch_redirect_response=False)
        a = LeadAgent.objects.get(name='Karachi clinics')
        self.assertEqual((a.mode, a.per_run, a.min_gap, str(a.min_rating), a.min_reviews, a.run_every_hours), ('BOTH', 20, 40, '4.0', 10, 12))
        self.assertTrue(a.is_active and a.require_contact and a.auto_research)
        self.assertEqual(a.workspace, self.ws)

        self.assertEqual(self.client.get(reverse('autoleads:agent_edit', args=[a.pk])).status_code, 200)
        data = dict(FORM, name='Renamed', per_run='999', is_active='on')
        data.pop('require_contact')
        self.client.post(reverse('autoleads:agent_edit', args=[a.pk]), data)
        a.refresh_from_db()
        self.assertEqual((a.name, a.per_run, a.require_contact), ('Renamed', 50, False))   # per_run is capped

        self.client.post(reverse('autoleads:agent_action', args=[a.pk]), {'action': 'toggle'})
        a.refresh_from_db()
        self.assertFalse(a.is_active)
        self.client.post(reverse('autoleads:agent_action', args=[a.pk]), {'action': 'delete'})
        self.assertFalse(LeadAgent.objects.filter(pk=a.pk).exists())

    def test_create_validation(self):
        r = self.client.post(reverse('autoleads:agent_create'), dict(FORM, keywords=''), follow=True)
        self.assertContains(r, 'at least one thing to search')
        r = self.client.post(reverse('autoleads:agent_create'), dict(FORM, city=''), follow=True)
        self.assertContains(r, 'at least one city')
        self.assertEqual(LeadAgent.objects.filter(name='Karachi clinics').count(), 0)

    def test_bad_numbers_fall_back_to_safe_defaults(self):
        self.client.post(reverse('autoleads:agent_create'), dict(FORM, per_run='abc', min_gap='-5', min_rating='x', mode='HACK', run_every_hours='7'))
        a = LeadAgent.objects.get(name='Karachi clinics')
        self.assertEqual((a.per_run, a.min_gap, str(a.min_rating), a.mode, a.run_every_hours), (15, 0, '0.0', 'NEEDS', 24))

    def test_run_now_spawns_process(self):
        with mock.patch('apps.autoleads.views.spawn_run', return_value=(AgentRun.objects.create(agent=self.agent), None)) as sp, \
                mock.patch('apps.autoleads.views.playwright_available', return_value=True):
            r = self.client.post(reverse('autoleads:agent_action', args=[self.agent.pk]), {'action': 'run'}, follow=True)
        sp.assert_called_once()
        self.assertContains(r, 'Agent started')

    def test_run_now_without_playwright_is_friendly_for_customers(self):
        with mock.patch('apps.autoleads.views.playwright_available', return_value=False):
            r = self.client.post(reverse('autoleads:agent_action', args=[self.agent.pk]), {'action': 'run'}, follow=True)
        self.assertContains(r, 'not switched on for this server yet')
        self.assertNotContains(r, 'playwright install chromium')       # developer commands are not for customers

    def test_run_now_without_playwright_explains_setup_to_admins(self):
        self.user.is_superuser = True
        self.user.save()
        with mock.patch('apps.autoleads.views.playwright_available', return_value=False):
            r = self.client.post(reverse('autoleads:agent_action', args=[self.agent.pk]), {'action': 'run'}, follow=True)
        self.assertContains(r, 'playwright install chromium')

    def test_other_users_cannot_touch_my_agent_or_runs(self):
        other = User.objects.create_user(username='o', email='o@x.com', password='pw', is_approved=True)
        Workspace.objects.create(name='O', owner=other)
        run = AgentRun.objects.create(agent=self.agent)
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse('autoleads:agent_edit', args=[self.agent.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('autoleads:agent_action', args=[self.agent.pk]), {'action': 'delete'}).status_code, 404)
        self.assertEqual(self.client.get(reverse('autoleads:run_detail', args=[run.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('autoleads:run_status', args=[run.pk])).status_code, 404)
        self.assertTrue(LeadAgent.objects.filter(pk=self.agent.pk).exists())

    def test_run_detail_and_status(self):
        lead = Lead.objects.create(workspace=self.ws, business_name='In Run', source='MAPS_AGENT')
        run = AgentRun.objects.create(agent=self.agent, status='DONE', saved=1, lead_ids=[lead.pk], log='[10:00:00] hello\n')
        r = self.client.get(reverse('autoleads:run_detail', args=[run.pk]))
        self.assertContains(r, 'In Run')
        self.assertContains(r, 'hello')
        data = self.client.get(reverse('autoleads:run_status', args=[run.pk])).json()
        self.assertEqual((data['status'], data['saved']), ('DONE', 1))

    def test_dashboard_refreshes_in_place_while_running(self):
        AgentRun.objects.create(agent=self.agent)
        resp = self.client.get(reverse('autoleads:dashboard'))
        # a running agent marks the block, and the page polls it and swaps the blocks without a full reload
        self.assertContains(resp, 'data-running="1"')
        self.assertContains(resp, "'ala-agents', 'ala-runs', 'ala-leads'")
        self.assertNotContains(resp, 'window.location.reload')


class CommandTests(Base):
    def test_due_command_starts_background_runs(self):
        from django.core.management import call_command
        from io import StringIO
        out = StringIO()
        with mock.patch('apps.autoleads.management.commands.run_lead_agents.spawn_run',
                        return_value=(AgentRun.objects.create(agent=self.agent), None)) as sp:
            call_command('run_lead_agents', '--due', stdout=out)
        sp.assert_called_once()
        self.assertIn('started', out.getvalue())

    def test_agent_command_runs_one_agent(self):
        from django.core.management import call_command
        from io import StringIO
        out = StringIO()
        fake = mock.Mock(return_value=AgentRun.objects.create(agent=self.agent, status='DONE', saved=2))
        with mock.patch('apps.autoleads.management.commands.run_lead_agents.run_agent_by_ids', fake):
            call_command('run_lead_agents', '--agent', str(self.agent.pk), stdout=out)
        self.assertIn('saved 2', out.getvalue())
