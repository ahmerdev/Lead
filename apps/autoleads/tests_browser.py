"""Drives the scraper in a real (headless) browser against a local imitation of the Google Maps pages.

This proves the scrolling / opening / reading mechanics. It cannot prove Google's live page still uses the same selectors:
those are all in maps_scraper.SELECTORS / EXTRACT_JS so a change on Google's side is a one-place fix.
"""
import unittest

from django.test import SimpleTestCase

from apps.autoleads import maps_scraper as ms

TOTAL = 23

LIST_HTML = """<html><body>
<div role="feed" id="feed" style="height:300px;overflow:auto">
 <div id="items"></div>
 <div id="end" style="display:none">You've reached the end of the list.</div>
</div>
<script>
 var total = %(total)d, shown = 0;
 function more(n) {
   for (var i = 0; i < n && shown < total; i++, shown++) {
     var a = document.createElement('a'); a.className = 'hfpxzc';
     a.href = 'https://www.google.com/maps/place/Biz+' + shown + '/data=!1s0x%(hex)s:0x' + (1000 + shown).toString(16);
     a.setAttribute('aria-label', 'Biz ' + shown); a.style.display = 'block'; a.style.height = '90px'; a.textContent = 'Biz ' + shown;
     document.getElementById('items').appendChild(a);
   }
   if (shown >= total) document.getElementById('end').style.display = 'block';
 }
 more(7);
 document.getElementById('feed').addEventListener('scroll', function () { more(6); });
</script></body></html>"""

PLACE_HTML = """<html><body>
<h1 class="DUwDvf">%(name)s</h1>
<button class="DkEOxe">%(cat)s</button>
<div class="F7nice"><span aria-hidden="true">4,5</span><span aria-label="1,204 reviews">(1,204)</span></div>
<button data-item-id="address" aria-label="Address: Main Road, Karachi, Pakistan">Main Road</button>
<button data-item-id="phone:tel:+92 300 1234567" aria-label="Phone: +92 300 1234567">+92 300 1234567</button>
%(site)s
%(extra)s
</body></html>"""


def _route(route):
    url = route.request.url
    if '/maps/search/' in url:
        route.fulfill(status=200, content_type='text/html', body=LIST_HTML % {'total': TOTAL, 'hex': 'abc'})
    elif '/maps/place/' in url:
        name = url.split('/maps/place/')[1].split('/')[0].replace('+', ' ')
        n = int(name.split()[-1])
        site = '<a data-item-id="authority" href="https://www.google.com/url?q=https%3A%2F%2Fbiz{0}.pk%2F&sa=D">biz{0}.pk</a>'.format(n) if n % 2 == 0 else ''
        extra = 'Permanently closed' if n == 3 else ''
        route.fulfill(status=200, content_type='text/html', body=PLACE_HTML % {'name': name, 'cat': 'Restaurant', 'site': site, 'extra': extra})
    else:
        route.fulfill(status=404, body='')


class MapsBrowserTest(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        try:
            from playwright.sync_api import sync_playwright
            cls.pw = sync_playwright().start()
            cls.browser = cls.pw.chromium.launch()
        except Exception as exc:                         # browser not installed here
            raise unittest.SkipTest(f'Chromium not available: {exc}')

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
            cls.pw.stop()
        except Exception:
            pass
        super().tearDownClass()

    def make_context(self):
        ctx = self.browser.new_context()
        ctx.route('**/*', _route)
        return ctx

    OPTS = {'profile_dir': '/tmp/x', 'headless': True, 'channel': None, 'max_seconds': 60, 'delay_min': 0.01, 'delay_max': 0.02, 'language': 'en', 'grow_wait': 2}

    def test_scrolls_the_list_and_reads_places(self):
        ctx = self.make_context()
        logs = []
        places = list(ms.search_places('restaurant in Karachi, Pakistan', limit=15, opts=self.OPTS, context=ctx, log_fn=logs.append))
        ctx.close()
        self.assertEqual(len(places), 15)                         # 15 usable places requested; closed Biz 3 is skipped, not counted
        names = [p['name'] for p in places]
        self.assertNotIn('Biz 3', names)
        self.assertEqual(len(set(p['place_key'] for p in places)), 15)     # unique ids
        p = next(x for x in places if x['name'] == 'Biz 4')
        self.assertEqual(p['category'], 'Restaurant')
        self.assertEqual(p['rating'], 4.5)
        self.assertEqual(p['reviews'], 1204)
        self.assertEqual(p['phone'], '+923001234567')
        self.assertEqual(p['address'], 'Main Road, Karachi, Pakistan')
        self.assertEqual(p['website'], 'https://biz4.pk/')         # unwrapped from the google.com/url redirect
        odd = next(x for x in places if x['name'] == 'Biz 5')
        self.assertEqual(odd['website'], '')
        self.assertTrue(p['place_key'].startswith('0xabc:0x'))
        self.assertTrue(any('places in the list' in m for m in logs))

    def test_reads_the_whole_list_when_it_is_shorter_than_the_limit(self):
        ctx = self.make_context()
        places = list(ms.search_places('x', limit=60, opts=self.OPTS, context=ctx))
        ctx.close()
        self.assertEqual(len(places), TOTAL - 1)                  # all 23 minus the closed one

    def test_stops_early_when_the_caller_stops(self):
        ctx = self.make_context()
        gen = ms.search_places('x', limit=60, opts=self.OPTS, context=ctx)
        first = next(gen)
        gen.close()
        ctx.close()
        self.assertEqual(first['name'], 'Biz 0')

    def test_google_human_check_is_reported_clearly(self):
        ctx = self.browser.new_context()
        ctx.route('**/*', lambda route: route.fulfill(status=200, content_type='text/html',
                                                      body='<html><body>Our systems have detected unusual traffic from your computer network.</body></html>'))
        with self.assertRaises(ms.ScrapeError) as cm:
            list(ms.search_places('x', limit=5, opts=self.OPTS, context=ctx))
        ctx.close()
        self.assertIn('human check', str(cm.exception))

    def test_no_results_list_returns_nothing(self):
        ctx = self.browser.new_context()
        ctx.route('**/*', lambda route: route.fulfill(status=200, content_type='text/html', body='<html><body><p>nothing</p></body></html>'))
        opts = dict(self.OPTS)
        self.assertEqual(list(ms.search_places('x', limit=5, opts=opts, context=ctx)), [])
        ctx.close()
