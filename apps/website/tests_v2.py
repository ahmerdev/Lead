"""Rich-text sanitiser/editor, branding, live-preview headers, merged dashboard menu."""
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from apps.portfolio.models import PortfolioFAQ

from .models import CaseStudy, Service, SiteSettings
from .richtext import RichTextWidget, has_text, looks_like_html, plain_to_html, render_rich, sanitize_html
from .starter import load_starter
from .tests import make_user


class SanitizerTests(SimpleTestCase):
    def test_removes_scripts_handlers_and_dangerous_urls(self):
        dirty = ('<p onclick="x()">Hi<script>alert(1)</script></p><iframe src="//evil"></iframe>'
                 '<a href="javascript:alert(1)">bad</a><img src=x onerror=alert(1)><style>p{}</style>')
        out = sanitize_html(dirty)
        for bad in ('script', 'onclick', 'iframe', 'javascript:', 'onerror', '<img', '<style', 'alert'):
            self.assertNotIn(bad, out)
        self.assertIn('Hi', out)

    def test_keeps_formatting_and_hardens_external_links(self):
        out = sanitize_html('<h1>Title</h1><p><strong>bold</strong> <em>it</em></p><ul><li>a</li></ul>'
                            '<a href="https://example.com">x</a><a href="/local">y</a><a href="mailto:a@b.co">m</a>')
        self.assertIn('<h2>Title</h2>', out)
        self.assertIn('<strong>bold</strong>', out)
        self.assertIn('<li>a</li>', out)
        self.assertIn('rel="noopener noreferrer nofollow"', out)
        self.assertIn('href="/local"', out)
        self.assertIn('mailto:a@b.co', out)

    def test_unbalanced_and_nested_garbage_does_not_break(self):
        out = sanitize_html('<p><b>open <i>unclosed')
        self.assertIn('open', out)
        self.assertEqual(sanitize_html(''), '')
        self.assertEqual(sanitize_html(None), '')

    def test_escaped_text_stays_text(self):
        self.assertNotIn('<script', render_rich('1 < 2 &lt;script&gt;alert(1)&lt;/script&gt;'))

    def test_plain_text_still_renders_as_paragraphs(self):
        self.assertFalse(looks_like_html('Line one\n\nLine two'))
        out = render_rich('Line one\n\nLine two & more')
        self.assertEqual(out.count('<p>'), 2)
        self.assertIn('&amp;', out)            # old plain text is escaped, never trusted

    def test_has_text(self):
        self.assertFalse(has_text('<p><br></p>'))
        self.assertTrue(has_text('<p>x</p>'))
        self.assertEqual(plain_to_html(''), '')

    def test_widget_renders_toolbar_and_hidden_value(self):
        html = RichTextWidget().render('about', '<p>Hello</p>')
        self.assertIn('contenteditable', html)
        self.assertIn('Hello', html)


class BrandingAndPreviewTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user, self.ws = make_user()
        self.site, _ = load_starter(self.ws)

    def test_branding_reaches_public_pages(self):
        self.site.brand_color, self.site.heading_font, self.site.body_font = '#ff0066', 'Poppins', 'Roboto'
        self.site.heading_size, self.site.body_size, self.site.site_title = 80, 18, 'Brand Test Studio'
        self.site.save()
        html = self.client.get(reverse('site:home', args=[self.ws.slug])).content.decode()
        self.assertIn('#ff0066', html)
        self.assertIn('Poppins', html)
        self.assertIn('Roboto', html)
        self.assertIn('Brand Test Studio', html)
        self.assertIn('fonts.googleapis.com', html)

    def test_unsafe_colour_and_font_are_ignored(self):
        self.site.brand_color = 'red;}</style><script>alert(1)</script>'
        self.site.heading_font = 'Evil Font;}'
        self.site.save()
        html = self.client.get(reverse('site:home', args=[self.ws.slug])).content.decode()
        self.assertNotIn('<script>alert(1)', html)
        self.assertNotIn('Evil Font', html)

    def test_public_pages_can_only_be_framed_by_same_origin(self):
        for name in ('home', 'about', 'services', 'portfolio', 'contact'):
            r = self.client.get(reverse(f'site:{name}', args=[self.ws.slug]))
            self.assertEqual(r.headers.get('X-Frame-Options'), 'SAMEORIGIN', name)

    def test_public_pages_are_compressed(self):
        r = self.client.get(reverse('site:home', args=[self.ws.slug]), HTTP_ACCEPT_ENCODING='gzip')
        self.assertEqual(r.headers.get('Content-Encoding'), 'gzip')

    def test_rich_text_is_sanitised_on_save_and_rendered(self):
        self.client.force_login(self.user)
        svc = Service.objects.filter(workspace=self.ws).first()
        payload = {'title': svc.title, 'icon': svc.icon, 'short_description': 'short', 'sort_order': 0, 'is_published': 'on',
                   'description': '<p>Great <strong>work</strong></p><script>alert(1)</script><p onclick="x()">tail</p>'}
        r = self.client.post(reverse('website:service_edit', args=[svc.pk]), payload)
        self.assertEqual(r.status_code, 302)
        svc.refresh_from_db()
        self.assertIn('<strong>work</strong>', svc.description)
        self.assertNotIn('script', svc.description)
        self.assertNotIn('onclick', svc.description)
        page = self.client.get(reverse('site:service', args=[self.ws.slug, svc.slug])).content.decode()
        self.assertIn('<strong>work</strong>', page)
        self.assertNotIn('<script>alert(1)', page)

    def test_case_study_rich_fields(self):
        self.client.force_login(self.user)
        case = CaseStudy.objects.create(workspace=self.ws, title='Case', summary='s')
        r = self.client.post(reverse('website:case_edit', args=[case.pk]), {
            'title': 'Case', 'summary': 's', 'challenge': '<p>Hard <u>thing</u></p><iframe src=x></iframe>', 'solution': '<ul><li>fix</li></ul>',
            'results': '<p>ok</p>', 'sort_order': 0, 'is_published': 'on'})
        self.assertEqual(r.status_code, 302, getattr(r, 'context', None) and r.context['form'].errors)
        case.refresh_from_db()
        self.assertIn('<u>thing</u>', case.challenge)
        self.assertNotIn('iframe', case.challenge)


class HubAndSettingsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user, self.ws = make_user()
        self.client.force_login(self.user)
        load_starter(self.ws)

    def test_settings_page_has_live_preview_with_desktop_and_mobile(self):
        html = self.client.get(reverse('website:settings')).content.decode()
        self.assertIn('<iframe', html)
        self.assertIn('Desktop', html)
        self.assertIn('Mobile', html)
        self.assertIn('Branding', html)

    def test_settings_tabs_all_render(self):
        for tab in ('home', 'about', 'contact', 'branding', 'seo', 'publish'):
            self.assertEqual(self.client.get(reverse('website:settings') + f'?tab={tab}').status_code, 200, tab)

    def test_overview_lists_every_public_page(self):
        html = self.client.get(reverse('website:overview')).content.decode()
        for label in ('Home', 'About', 'Services', 'Contact'):
            self.assertIn(label, html)

    def test_no_separate_my_website_menu_and_social_menu_present(self):
        html = self.client.get(reverse('website:overview')).content.decode()
        self.assertNotIn('>My Website<', html)
        self.assertIn('Agency Portfolio', html)
        self.assertIn(reverse('social:posts'), html)
        self.assertIn(reverse('leads:gap_finder'), html)

    def test_faq_and_testimonials_moved_out_of_account_settings(self):
        PortfolioFAQ.objects.create(workspace=self.ws, question='Q?', answer='A.')
        r = self.client.get(reverse('accounts:settings') + '?tab=faq')
        self.assertNotContains(r, 'Frequently Asked Questions')
        self.assertNotContains(r, 'Q?')
        hub = self.client.get(reverse('portfolio:list') + '?tab=faqs')
        self.assertContains(hub, 'Q?')
        self.assertContains(self.client.get(reverse('portfolio:list') + '?tab=testimonials'), 'estimonial')

    def test_faq_save_redirects_back_to_the_hub(self):
        r = self.client.post(reverse('portfolio:faq_create'), {'question': 'New?', 'answer': '<p>Yes</p>', 'sort_order': 0, 'is_published': 'on'})
        self.assertEqual(r.status_code, 302)
        self.assertIn('/my-portfolio/', r['Location'])
        self.assertIn('faqs', r['Location'])


class HeaderLogoAndGoogleFontsTests(TestCase):
    """Hide the site name in the header, logo size, and the picker with every Google font."""

    def setUp(self):
        cache.clear()
        self.user, self.ws = make_user()
        self.site, _ = load_starter(self.ws)
        self.site.site_title = 'Zed Studio Name'
        self.site.save()
        self.home = reverse('site:home', args=[self.ws.slug])

    def _form_data(self, **over):
        self.client.force_login(self.user)
        form = self.client.get(reverse('website:settings')).context['form']
        data = {k: ('' if v is None else v) for k, v in form.initial.items() if k not in ('logo_file', 'favicon_file')}
        for k in list(data):
            if data[k] is False:
                del data[k]
        data.update(over)
        return data

    def test_name_is_visible_by_default_and_hidden_on_request(self):
        html = self.client.get(self.home).content.decode()
        self.assertIn('<span class="brand-name">Zed Studio Name</span>', html)
        self.site.show_site_name = False
        self.site.save()
        html = self.client.get(self.home).content.decode()
        self.assertIn('brand-name visually-hidden', html)       # still readable by screen readers and search engines
        self.assertNotIn('<span class="brand-name">', html)

    def test_logo_size_is_used_and_clamped(self):
        self.site.logo_height = 64
        self.site.save()
        self.assertIn('height:64px', self.client.get(self.home).content.decode())
        self.site.logo_height = 500
        self.site.save()
        html = self.client.get(self.home).content.decode()
        self.assertIn('height:120px', html)
        self.assertNotIn('height:500px', html)

    def test_every_google_font_family_is_known(self):
        from .google_fonts import GOOGLE_FONTS
        self.assertGreater(len(GOOGLE_FONTS), 1500)
        for name in ('Roboto', 'Open Sans', 'Lobster', 'Pacifico', 'Noto Sans', 'Inter', 'Playfair Display'):
            self.assertIn(name, GOOGLE_FONTS)

    def test_any_google_font_can_be_saved_and_reaches_the_site_with_real_weights(self):
        data = self._form_data(heading_font='Lobster', body_font='open sans')     # case does not matter
        r = self.client.post(reverse('website:settings') + '?tab=branding', data)
        self.assertEqual(r.status_code, 302, getattr(r, 'context', None) and r.context['form'].errors)
        self.site.refresh_from_db()
        self.assertEqual((self.site.heading_font, self.site.body_font), ('Lobster', 'Open Sans'))
        html = self.client.get(self.home).content.decode()
        self.assertIn('family=Lobster:wght@400', html)             # Lobster only has weight 400
        self.assertNotIn('Lobster:wght@400;500', html)
        self.assertIn('Open+Sans:wght@400;500;600;700;800', html)

    def test_a_font_that_is_not_on_google_is_rejected(self):
        r = self.client.post(reverse('website:settings') + '?tab=branding', self._form_data(heading_font='Comic Sans'))
        self.assertEqual(r.status_code, 200)
        self.assertIn('heading_font', r.context['form'].errors)
        self.site.refresh_from_db()
        self.assertNotEqual(self.site.heading_font, 'Comic Sans')

    def test_empty_font_means_automatic(self):
        r = self.client.post(reverse('website:settings') + '?tab=branding', self._form_data(heading_font='', body_font=''))
        self.assertEqual(r.status_code, 302)
        self.assertIn('Space+Grotesk', self.client.get(self.home).content.decode())

    def test_weight_helper_never_asks_for_a_missing_weight(self):
        from .google_fonts import GOOGLE_FONTS
        from .views import _font_weights
        for name, (_cat, weights) in list(GOOGLE_FONTS.items()):
            have = {int(w) for w in weights.split(',') if w.strip().isdigit()}
            asked = {int(w) for w in _font_weights(name).split(';')}
            self.assertTrue(asked <= have, name)
            self.assertTrue(asked, name)

    def test_settings_page_has_the_picker_and_new_options(self):
        self.client.force_login(self.user)
        html = self.client.get(reverse('website:settings') + '?tab=branding').content.decode()
        self.assertIn('data-font-picker', html)
        self.assertIn('var GFONTS = {"cats"', html)
        self.assertIn('Lobster', html)                              # the list is in the page
        self.assertIn('id_show_site_name', html)
        self.assertIn('id_logo_height', html)

    def test_hide_name_and_logo_size_save_from_the_dashboard(self):
        data = self._form_data(logo_height=88)
        data.pop('show_site_name', None)                           # unticked checkbox sends nothing
        r = self.client.post(reverse('website:settings') + '?tab=branding', data)
        self.assertEqual(r.status_code, 302, getattr(r, 'context', None) and r.context['form'].errors)
        self.site.refresh_from_db()
        self.assertFalse(self.site.show_site_name)
        self.assertEqual(self.site.logo_height, 88)

    def test_logo_size_must_be_within_range(self):
        r = self.client.post(reverse('website:settings') + '?tab=branding', self._form_data(logo_height=500))
        self.assertEqual(r.status_code, 200)
        self.assertIn('logo_height', r.context['form'].errors)
