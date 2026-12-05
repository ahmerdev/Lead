import os
import re

from django import forms
from django.core.files.uploadedfile import UploadedFile
from django.utils.html import escape
from django.utils.safestring import mark_safe

from .google_fonts import GOOGLE_FONTS
from .models import CaseStudy, Inquiry, Service, SiteSettings
from .richtext import RichTextFormMixin

HEX_RE = re.compile(r'^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$')

INPUT = ('w-full px-4 py-2.5 rounded-2xl border border-slate-300 dark:border-slate-800 bg-white dark:bg-slate-950 text-slate-900 dark:text-slate-100 text-sm '
         'placeholder-slate-400 focus:ring-2 focus:ring-indigo-500 focus:outline-none transition shadow-sm')
CHECK = 'h-4 w-4 rounded border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-indigo-600 focus:ring-indigo-500'
FILE = ('block w-full text-sm text-slate-600 dark:text-slate-400 file:mr-4 file:py-2.5 file:px-4 file:rounded-xl file:border-0 '
        'file:text-xs file:font-bold file:bg-indigo-600 file:text-white hover:file:bg-indigo-500 shadow-sm')


_IMG_EXT = ('.png', '.jpg', '.jpeg', '.webp', '.gif', '.ico', '.svg')
_SVG_IMAGE = ('<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8" '
              'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="3"/>'
              '<circle cx="9" cy="9" r="1.8"/><path d="m21 15-4.5-4.5L6 21"/></svg>')
_SVG_UPLOAD = ('<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" '
               'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 16V4m0 0-4 4m4-4 4 4"/>'
               '<path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/></svg>')
_SVG_TRASH = ('<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" '
              'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18M8 6V4h8v2m-9 0 1 14h8l1-14"/></svg>')


class StyledFileInput(forms.ClearableFileInput):
    """Replaces Django's plain "Currently: ... Clear [] Change: [file]" stack with one tidy card.

    It keeps Django's field names (the file input and the "<name>-clear" checkbox), so saving works exactly as before.
    The look and the small script that shows a preview of a newly chosen file live in website_admin/_form_ui.html.
    """
    is_file = True

    def __init__(self, attrs=None, variant='thumb'):
        super().__init__(attrs)
        self.variant = variant

    def render(self, name, value, attrs=None, renderer=None):
        ctx = self.get_context(name, value, attrs)['widget']
        field_attrs = dict(ctx['attrs'])
        field_attrs['class'] = 'lr-file-input'
        input_id = field_attrs.get('id') or f'id_{name}'
        bits = []
        for key, val in field_attrs.items():
            if val is True:
                bits.append(escape(key))
            elif val not in (False, None):
                bits.append(f'{escape(key)}="{escape(str(val))}"')
        input_html = f'<input type="file" name="{escape(name)}" {" ".join(bits)}>'

        initial = bool(ctx.get('is_initial'))
        url = ''
        file_name = ''
        if initial:
            try:
                url = ctx['value'].url
            except (ValueError, AttributeError):
                url = ''
            file_name = os.path.basename(getattr(ctx['value'], 'name', '') or '')
        is_image = bool(url) and file_name.lower().endswith(_IMG_EXT)
        thumb = f'<img src="{escape(url)}" alt="">' if is_image else _SVG_IMAGE

        remove = ''
        if initial and not ctx.get('required'):
            remove = (f'<label class="lr-btn lr-btn-danger" for="{escape(ctx["checkbox_id"])}">{_SVG_TRASH}'
                      f'<input type="checkbox" name="{escape(ctx["checkbox_name"])}" id="{escape(ctx["checkbox_id"])}" class="lr-clear">'
                      f'<span>Remove</span></label>')
        classes = 'lr-file' + (' is-wide' if self.variant == 'wide' else '') + (' has-initial' if initial else '')
        html = (
            f'<div class="{classes}" data-lr-file>'
            f'<div class="lr-file-thumb" data-lr-thumb>{thumb}</div>'
            f'<div class="lr-file-main">'
            f'<p class="lr-file-name" data-lr-name>{escape(file_name) if initial else "No file chosen"}</p>'
            f'<p class="lr-file-meta" data-lr-meta>{"Current file" if initial else "Drop an image here or choose one"}</p>'
            f'<div class="lr-file-actions">'
            f'<label class="lr-btn" for="{escape(input_id)}">{_SVG_UPLOAD}<span data-lr-btn>{"Replace" if initial else "Choose file"}</span></label>'
            f'{remove}</div></div>{input_html}</div>')
        return mark_safe(html)


class DashboardStyleMixin:
    """Gives every field the same look as the rest of the dashboard."""
    textarea_rows = 3
    file_variants = {}          # field name -> 'wide' for a large preview (e.g. a cover image)

    def _polish_publish(self):
        """Clear wording for the two switches that every service and case study has."""
        if 'is_published' in self.fields:
            self.fields['is_published'].label = 'Published'
            self.fields['is_published'].help_text = 'Visitors can see it on your website. Switch off to hide it.'
        if 'is_featured' in self.fields:
            self.fields['is_featured'].label = 'Show on home page'
            self.fields['is_featured'].help_text = 'Also appears in the featured area of the home page.'
        if 'sort_order' in self.fields:
            self.fields['sort_order'].label = 'Order'

    def _style(self):
        for name, field in self.fields.items():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs['class'] = CHECK
            elif isinstance(widget, forms.ClearableFileInput):
                styled = StyledFileInput(attrs={'accept': 'image/*'},
                                         variant=getattr(self, 'file_variants', {}).get(name, 'thumb'))
                styled.is_required = field.required
                field.widget = styled
            else:
                widget.attrs['class'] = INPUT
                if isinstance(widget, forms.Textarea):
                    widget.attrs.setdefault('rows', self.textarea_rows)


class SiteSettingsForm(RichTextFormMixin, DashboardStyleMixin, forms.ModelForm):
    rich_fields = ('about_body',)

    class Meta:
        model = SiteSettings
        exclude = ['workspace', 'updated_at']
        widgets = {
            'hero_subtitle': forms.Textarea(attrs={'rows': 3}),
            'about_body': forms.Textarea(attrs={'rows': 9}),
            'mission': forms.Textarea(attrs={'rows': 3}),
            'vision': forms.Textarea(attrs={'rows': 3}),
            'why_choose_us': forms.Textarea(attrs={'rows': 6, 'placeholder': 'Fast delivery | Most websites go live in 2-4 weeks'}),
            'process_steps': forms.Textarea(attrs={'rows': 6, 'placeholder': 'Discover | We learn about your business and goals'}),
            'brand_color': forms.TextInput(attrs={'placeholder': '#6366f1'}),
            'accent_color': forms.TextInput(attrs={'placeholder': '#06b6d4'}),
            'heading_color': forms.TextInput(attrs={'placeholder': 'automatic'}),
            'text_color': forms.TextInput(attrs={'placeholder': 'automatic'}),
            'heading_size': forms.NumberInput(attrs={'type': 'range', 'min': 36, 'max': 96, 'step': 1}),
            'body_size': forms.NumberInput(attrs={'type': 'range', 'min': 14, 'max': 20, 'step': 1}),
            'logo_height': forms.NumberInput(attrs={'type': 'range', 'min': 20, 'max': 120, 'step': 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._setup_rich()
        self._style()
        for name in ('brand_color', 'accent_color', 'heading_color', 'text_color'):
            self.fields[name].widget.attrs['type'] = 'text'
            self.fields[name].widget.attrs['maxlength'] = 7
            self.fields[name].widget.attrs['data-color'] = '1'
        for name in ('heading_size', 'body_size', 'logo_height'):
            self.fields[name].widget.attrs['class'] = 'w-full accent-indigo-600'
        for name in ('heading_font', 'body_font'):
            # Plain text input; the dashboard turns it into a searchable list of every Google font.
            widget = self.fields[name].widget
            widget.attrs.update({'data-font-picker': '1', 'placeholder': 'Automatic (type to search Google fonts)',
                                 'autocomplete': 'off', 'spellcheck': 'false'})

    def _clean_hex(self, name):
        value = (self.cleaned_data.get(name) or '').strip()
        if value and not HEX_RE.match(value):
            raise forms.ValidationError('Use a colour like #6366f1 (3 or 6 hex digits).')
        return value.lower()

    def _clean_font(self, name):
        value = re.sub(r'\s+', ' ', (self.cleaned_data.get(name) or '').strip())
        if not value:
            return ''
        if value in GOOGLE_FONTS:
            return value
        lowered = {family.lower(): family for family in GOOGLE_FONTS}
        if value.lower() in lowered:                      # "open sans" -> "Open Sans"
            return lowered[value.lower()]
        raise forms.ValidationError('This is not a Google font. Pick one from the list (or leave it empty for automatic).')

    def clean_heading_font(self):
        return self._clean_font('heading_font')

    def clean_body_font(self):
        return self._clean_font('body_font')

    def clean_brand_color(self):
        return self._clean_hex('brand_color')

    def clean_accent_color(self):
        return self._clean_hex('accent_color')

    def clean_heading_color(self):
        return self._clean_hex('heading_color')

    def clean_text_color(self):
        return self._clean_hex('text_color')

    def _clean_image(self, name, extra=()):
        image = self.cleaned_data.get(name)
        if isinstance(image, UploadedFile):
            if not image.name.lower().endswith(('.png', '.jpg', '.jpeg', '.webp', '.gif') + tuple(extra)):
                raise forms.ValidationError('Please upload a PNG, JPG or WEBP image.' if not extra else 'Please upload a PNG, JPG, WEBP or ICO image.')
            if image.size > 2 * 1024 * 1024:
                raise forms.ValidationError('Image is too large (max 2 MB).')
        return image

    def clean_logo_file(self):
        return self._clean_image('logo_file')

    def clean_favicon_file(self):
        return self._clean_image('favicon_file', extra=('.ico',))


class ServiceForm(RichTextFormMixin, DashboardStyleMixin, forms.ModelForm):
    rich_fields = ('description',)

    class Meta:
        model = Service
        fields = ['title', 'icon', 'short_description', 'description', 'features', 'starting_price', 'turnaround',
                  'sort_order', 'is_featured', 'is_published']
        widgets = {'description': forms.Textarea(attrs={'rows': 7}), 'features': forms.Textarea(attrs={'rows': 6})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._setup_rich()
        self._style()
        self._polish_publish()


class CaseStudyForm(RichTextFormMixin, DashboardStyleMixin, forms.ModelForm):
    rich_fields = ('challenge', 'solution', 'results')
    file_variants = {'cover_image': 'wide'}

    class Meta:
        model = CaseStudy
        fields = ['title', 'client_name', 'industry', 'service', 'summary', 'cover_image', 'cover_url', 'challenge', 'solution',
                  'results', 'metrics', 'technologies', 'live_url', 'testimonial', 'testimonial_author',
                  'sort_order', 'is_featured', 'is_published']
        widgets = {'challenge': forms.Textarea(attrs={'rows': 3}), 'solution': forms.Textarea(attrs={'rows': 3}),
                   'results': forms.Textarea(attrs={'rows': 3}),
                   'metrics': forms.Textarea(attrs={'rows': 3, 'placeholder': '+40% | direct orders\n2.1s | page load time'})}

    def __init__(self, *args, workspace=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._setup_rich()
        self._style()
        self._polish_publish()
        if workspace is not None:
            self.fields['service'].queryset = Service.objects.filter(workspace=workspace)
        self.fields['service'].required = False

    def clean_cover_image(self):
        image = self.cleaned_data.get('cover_image')
        if isinstance(image, UploadedFile):
            if not image.name.lower().endswith(('.png', '.jpg', '.jpeg', '.webp', '.gif')):
                raise forms.ValidationError('Please upload a PNG, JPG, WEBP or GIF image.')
            if image.size > 5 * 1024 * 1024:
                raise forms.ValidationError('Image is too large (max 5 MB).')
        return image


class InquiryForm(forms.Form):
    """The public form. Plain Bootstrap markup is rendered by the template, not by widgets."""
    name = forms.CharField(max_length=150)
    email = forms.EmailField(max_length=254)
    phone = forms.CharField(max_length=40, required=False)
    company = forms.CharField(max_length=200, required=False)
    website = forms.CharField(max_length=500, required=False)
    country = forms.CharField(max_length=80, required=False)
    service = forms.CharField(max_length=80, required=False)
    budget = forms.ChoiceField(choices=Inquiry.BUDGET_CHOICES, required=False)
    message = forms.CharField(max_length=4000, required=False, widget=forms.Textarea)
    kind = forms.ChoiceField(choices=Inquiry.KIND_CHOICES, required=False)
    # spam traps
    nickname = forms.CharField(required=False, max_length=200)       # honeypot: hidden, bots fill it
    form_token = forms.CharField(required=False, max_length=400)

    def clean_name(self):
        return ' '.join(self.cleaned_data['name'].split())

    def clean_website(self):
        value = (self.cleaned_data.get('website') or '').strip()
        if not value:
            return ''
        if not value.lower().startswith(('http://', 'https://')):
            value = 'https://' + value
        validator = forms.URLField()
        try:
            return validator.clean(value)
        except forms.ValidationError:
            raise forms.ValidationError('Please enter a valid website address, e.g. https://example.com')

    def clean(self):
        data = super().clean()
        kind = data.get('kind') or 'QUOTE'
        data['kind'] = kind
        if kind == 'AUDIT' and not data.get('website') and 'website' not in self.errors:
            self.add_error('website', 'Please enter the website address you want us to review.')
        if kind != 'AUDIT' and not (data.get('message') or '').strip() and 'message' not in self.errors:
            self.add_error('message', 'Please tell us a little about your project.')
        if (data.get('message') or '').count('http') > 3:
            self.add_error('message', 'Please remove extra links from your message.')
        return data
