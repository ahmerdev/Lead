import re

from django import forms
from django.core.files.uploadedfile import UploadedFile
from django.utils import timezone

from .models import AdCampaign, MetaConnection, SocialPost

INPUT = ('w-full px-4 py-2.5 rounded-2xl border border-slate-300 dark:border-slate-800 bg-white dark:bg-slate-950 text-slate-900 dark:text-slate-100 text-sm '
         'placeholder-slate-400 focus:ring-2 focus:ring-indigo-500 focus:outline-none transition shadow-sm')
FILE = ('block w-full text-sm text-slate-600 dark:text-slate-400 file:mr-4 file:py-2.5 file:px-4 file:rounded-xl file:border-0 '
        'file:text-xs file:font-bold file:bg-indigo-600 file:text-white hover:file:bg-indigo-500 shadow-sm')
CHECK = 'h-4 w-4 rounded border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-indigo-600 focus:ring-indigo-500'


def style_fields(form):
    for field in form.fields.values():
        w = field.widget
        if isinstance(w, forms.CheckboxInput):
            w.attrs['class'] = CHECK
        elif isinstance(w, forms.ClearableFileInput):
            w.attrs['class'] = FILE
            w.attrs['accept'] = 'image/jpeg,image/png'
        else:
            w.attrs['class'] = INPUT
            if isinstance(w, forms.Textarea):
                w.attrs.setdefault('rows', 5)


def check_image(image):
    if isinstance(image, UploadedFile):  # only a NEW upload is checked
        if not image.name.lower().endswith(('.jpg', '.jpeg', '.png')):
            raise forms.ValidationError('Meta accepts JPG or PNG images (WEBP and GIF are not reliable on Instagram).')
        if image.size > 8 * 1024 * 1024:
            raise forms.ValidationError('Image is too large (max 8 MB).')
    return image


class ConnectionForm(forms.ModelForm):
    access_token = forms.CharField(
        label='Access token', required=False, strip=True,
        widget=forms.PasswordInput(render_value=False, attrs={'autocomplete': 'off'}),
        help_text='A long-lived Page access token from your own Meta app. Stored encrypted. Leave blank to keep the saved one.')

    class Meta:
        model = MetaConnection
        fields = ['page_id', 'ig_user_id', 'ad_account_id']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)

    def _digits(self, name):
        value = (self.cleaned_data.get(name) or '').strip()
        if value and not value.isdigit():
            raise forms.ValidationError('Use only the numeric ID.')
        return value

    def clean_page_id(self):
        return self._digits('page_id')

    def clean_ig_user_id(self):
        return self._digits('ig_user_id')

    def clean_ad_account_id(self):
        value = (self.cleaned_data.get('ad_account_id') or '').strip()
        if value and not re.fullmatch(r'(act_)?\d+', value):
            raise forms.ValidationError('Looks like act_1234567890.')
        if value and not value.startswith('act_'):
            value = f'act_{value}'
        return value

    def save(self, commit=True):
        obj = super().save(commit=False)
        token = self.cleaned_data.get('access_token')
        if token:
            obj.access_token = token
            obj.last_check_ok = None
            obj.last_check_message = ''
        if commit:
            obj.save()
        return obj


class PostForm(forms.ModelForm):
    scheduled_at = forms.DateTimeField(
        label='Publish at', required=False, input_formats=['%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M'],
        widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
        help_text='Leave empty to save as a draft. Needs the scheduler (run_automation) running to publish on time.')

    class Meta:
        model = SocialPost
        fields = ['text', 'image', 'link', 'to_facebook', 'to_instagram', 'scheduled_at']
        widgets = {'text': forms.Textarea(attrs={'rows': 7, 'maxlength': 2200})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)
        # The page (templates/social/post_form.html) draws its own composer: platform cards, a text box with counter,
        # an image drop zone and a schedule picker. These classes hook the Django widgets into that layout.
        self.fields['text'].widget.attrs.update({
            'class': 'lp-field lp-text',
            'placeholder': 'What do you want to share? A service, a recent project, an offer or a useful tip...',
        })
        self.fields['link'].widget.attrs.update({'class': 'lp-field lp-icon-pad', 'placeholder': 'https://your-website.com/page'})
        self.fields['scheduled_at'].widget.attrs['class'] = 'lp-field'
        for name in ('to_facebook', 'to_instagram'):
            self.fields[name].widget.attrs['class'] = 'peer sr-only'

    def clean_image(self):
        return check_image(self.cleaned_data.get('image'))

    def clean_scheduled_at(self):
        when = self.cleaned_data.get('scheduled_at')
        if when and when < timezone.now() - timezone.timedelta(minutes=1) and 'scheduled_at' in self.changed_data:
            raise forms.ValidationError('Pick a time in the future.')
        return when

    def clean(self):
        data = super().clean()
        text = (data.get('text') or '').strip()
        if not text:
            self.add_error('text', 'Write something first.')
        if len(re.findall(r'#\w+', text)) > 30:
            self.add_error('text', 'Instagram allows at most 30 hashtags.')
        if not (data.get('to_facebook') or data.get('to_instagram')):
            raise forms.ValidationError('Choose Facebook, Instagram or both.')
        has_image = bool(data.get('image')) or (self.instance.pk and self.instance.image and data.get('image') is not False)
        if data.get('to_instagram') and not has_image:
            self.add_error('image', 'Instagram posts need an image.')
        return data


class AdForm(forms.ModelForm):
    class Meta:
        model = AdCampaign
        fields = ['name', 'objective', 'headline', 'primary_text', 'link_url', 'call_to_action', 'image',
                  'daily_budget', 'countries', 'age_min', 'age_max', 'gender', 'end_date']
        widgets = {'end_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
                   'primary_text': forms.Textarea(attrs={'rows': 4, 'maxlength': 500})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)

    def clean_image(self):
        return check_image(self.cleaned_data.get('image'))

    def clean_daily_budget(self):
        value = self.cleaned_data['daily_budget']
        if value < 1:
            raise forms.ValidationError('Daily budget must be at least 1.')
        if value > 100000:
            raise forms.ValidationError('That budget looks too high. Check the amount.')
        return value

    def clean_countries(self):
        codes = [c.strip().upper() for c in (self.cleaned_data.get('countries') or '').split(',') if c.strip()]
        if not codes or any(not re.fullmatch(r'[A-Z]{2}', c) for c in codes):
            raise forms.ValidationError('Use two-letter country codes separated by commas, e.g. PK, AE, GB.')
        return ', '.join(dict.fromkeys(codes))

    def clean_link_url(self):
        url = self.cleaned_data['link_url']
        if not url.lower().startswith(('http://', 'https://')):
            raise forms.ValidationError('Use a full http(s) address.')
        return url

    def clean(self):
        data = super().clean()
        lo, hi = data.get('age_min'), data.get('age_max')
        if lo is not None and hi is not None and (lo < 18 or hi > 65 or hi < lo):
            raise forms.ValidationError('Age range must be between 18 and 65 (minimum cannot be above maximum).')
        end = data.get('end_date')
        if end and end < timezone.localdate() and 'end_date' in self.changed_data:
            self.add_error('end_date', 'The stop date is in the past.')
        return data
