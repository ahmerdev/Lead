import re

from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.forms import PasswordChangeForm, PasswordResetForm
from django.core.mail import EmailMultiAlternatives
from django.template import loader
from .models import PlatformSettings, User, Workspace, UserSettings

class UserRegistrationForm(forms.ModelForm):
    password = forms.CharField(widget=forms.PasswordInput(attrs={
        'class': 'w-full px-4 py-2.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:ring-2 focus:ring-indigo-500 focus:outline-none transition',
        'placeholder': 'Create strong password'
    }))
    password_confirm = forms.CharField(widget=forms.PasswordInput(attrs={
        'class': 'w-full px-4 py-2.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:ring-2 focus:ring-indigo-500 focus:outline-none transition',
        'placeholder': 'Confirm password'
    }))

    class Meta:
        model = User
        fields = ['full_name', 'email', 'password']
        widgets = {
            'full_name': forms.TextInput(attrs={
                'class': 'w-full px-4 py-2.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:ring-2 focus:ring-indigo-500 focus:outline-none transition',
                'placeholder': 'Jordan Miller'
            }),
            'email': forms.EmailInput(attrs={
                'class': 'w-full px-4 py-2.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:ring-2 focus:ring-indigo-500 focus:outline-none transition',
                'placeholder': 'you@company.com'
            }),
        }

    def clean(self):
        cleaned_data = super().clean()
        p1 = cleaned_data.get('password')
        p2 = cleaned_data.get('password_confirm')
        if p1 and p2 and p1 != p2:
            self.add_error('password_confirm', 'Passwords do not match.')
        return cleaned_data


class UserLoginForm(forms.Form):
    email = forms.EmailField(widget=forms.EmailInput(attrs={
        'class': 'w-full px-4 py-2.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:ring-2 focus:ring-indigo-500 focus:outline-none transition',
        'placeholder': 'name@company.com'
    }))
    password = forms.CharField(widget=forms.PasswordInput(attrs={
        'class': 'w-full px-4 py-2.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:ring-2 focus:ring-indigo-500 focus:outline-none transition',
        'placeholder': '••••••••'
    }))


class UserProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ['full_name', 'phone', 'avatar_url']
        widgets = {
            'full_name': forms.TextInput(attrs={
                'class': 'w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:ring-2 focus:ring-indigo-500',
            }),
            'phone': forms.TextInput(attrs={
                'class': 'w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:ring-2 focus:ring-indigo-500',
            }),
            'avatar_url': forms.URLInput(attrs={
                'class': 'w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:ring-2 focus:ring-indigo-500',
                'placeholder': 'https://...'
            }),
        }


# ==========================================================================
# Settings hub forms
# ==========================================================================
INPUT_CLASS = ('w-full px-4 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-slate-100 text-sm '
               'placeholder-slate-400 dark:placeholder-slate-500 focus:ring-2 focus:ring-indigo-500 focus:outline-none transition shadow-sm')


class StyledFormMixin:
    """Gives every field the same dark Tailwind look."""
    def _style(self):
        for field in self.fields.values():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs.setdefault('class', 'h-4 w-4 rounded border-slate-600 bg-slate-950 text-indigo-600')
            else:
                field.widget.attrs.setdefault('class', INPUT_CLASS)
                if isinstance(field.widget, forms.Textarea):
                    field.widget.attrs.setdefault('rows', 4)


class EmailSettingsForm(StyledFormMixin, forms.ModelForm):
    smtp_password = forms.CharField(
        label='SMTP password / App Password', required=False,
        widget=forms.PasswordInput(render_value=False, attrs={'autocomplete': 'new-password', 'placeholder': 'Leave empty to keep the saved password'}),
        help_text='Stored encrypted. Gmail/Outlook with 2-step verification need an App Password.')

    class Meta:
        model = UserSettings
        fields = ['smtp_host', 'smtp_port', 'smtp_security', 'smtp_username', 'smtp_password',
                  'from_name', 'from_email', 'reply_to', 'email_signature', 'email_footer', 'postal_address']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style()
        self.fields['email_signature'].widget.attrs['rows'] = 3
        self.fields['email_footer'].widget.attrs['rows'] = 2
        self.fields['postal_address'].widget.attrs['rows'] = 2
        if not self.is_bound:                       # an old or odd saved value must still select the right option
            sec = str(getattr(self.instance, 'smtp_security', '') or 'TLS').upper()
            self.initial['smtp_security'] = 'TLS' if sec == 'STARTTLS' else (sec if sec in ('TLS', 'SSL', 'NONE') else 'TLS')

    def clean_smtp_host(self):
        host = (self.cleaned_data.get('smtp_host') or '').strip().lower()
        for prefix in ('https://', 'http://', 'smtp://'):
            if host.startswith(prefix):
                host = host[len(prefix):]
        host = host.split('/')[0].split(':')[0].strip()
        if host and not re.match(r'^[a-z0-9._-]+$', host):
            raise forms.ValidationError('Enter only the mail server name, e.g. smtp.gmail.com or mail.yourdomain.com.')
        return host

    def clean_smtp_username(self):
        return (self.cleaned_data.get('smtp_username') or '').strip()

    def clean_from_email(self):
        return (self.cleaned_data.get('from_email') or '').strip().lower()

    def clean(self):
        data = super().clean()
        port, sec = data.get('smtp_port'), data.get('smtp_security')
        if port == 465 and sec == 'TLS':            # the classic mix-up: port 465 is always SSL, 587 is STARTTLS
            data['smtp_security'] = 'SSL'
        elif port == 587 and sec == 'SSL':
            data['smtp_security'] = 'TLS'
        return data

    def save(self, commit=True):
        obj = super().save(commit=False)
        password = self.cleaned_data.get('smtp_password')
        if password:
            obj.smtp_password = password
        if commit:
            obj.save()
        return obj


class WhatsAppSettingsForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = UserSettings
        fields = ['whatsapp_number', 'default_country_code', 'whatsapp_default_message']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style()

    def clean_whatsapp_number(self):
        value = self.cleaned_data.get('whatsapp_number', '').strip()
        digits = ''.join(ch for ch in value if ch.isdigit())
        if value and len(digits) < 8:
            raise forms.ValidationError('Enter the full number with country code, e.g. +92 300 1234567.')
        return value


class PlatformSettingsForm(StyledFormMixin, forms.ModelForm):
    smtp_password = forms.CharField(
        label='SMTP password / App Password', required=False,
        widget=forms.PasswordInput(render_value=False, attrs={'autocomplete': 'new-password', 'placeholder': 'Leave empty to keep the saved password'}),
        help_text='Stored encrypted. Gmail/Outlook with 2-step verification need an App Password.')

    class Meta:
        model = PlatformSettings
        fields = [
            'smtp_host', 'smtp_port', 'smtp_security', 'smtp_username', 'smtp_password',
            'from_name', 'from_email', 'admin_notification_email', 'help_whatsapp_number',
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style()
        if not self.is_bound:
            sec = str(getattr(self.instance, 'smtp_security', '') or 'TLS').upper()
            self.initial['smtp_security'] = 'TLS' if sec == 'STARTTLS' else (sec if sec in ('TLS', 'SSL', 'NONE') else 'TLS')

    def clean_smtp_host(self):
        host = (self.cleaned_data.get('smtp_host') or '').strip().lower()
        for prefix in ('https://', 'http://', 'smtp://'):
            if host.startswith(prefix):
                host = host[len(prefix):]
        host = host.split('/')[0].split(':')[0].strip()
        if host and not re.match(r'^[a-z0-9._-]+$', host):
            raise forms.ValidationError('Enter only the mail server name, e.g. smtp.gmail.com or mail.yourdomain.com.')
        return host

    def clean_smtp_username(self):
        return (self.cleaned_data.get('smtp_username') or '').strip()

    def clean_from_email(self):
        return (self.cleaned_data.get('from_email') or '').strip().lower()

    def clean_admin_notification_email(self):
        return (self.cleaned_data.get('admin_notification_email') or '').strip().lower()

    def clean_help_whatsapp_number(self):
        value = (self.cleaned_data.get('help_whatsapp_number') or '').strip()
        digits = ''.join(ch for ch in value if ch.isdigit())
        if value and not 8 <= len(digits) <= 15:
            raise forms.ValidationError('Enter the full number with country code, e.g. +92 300 1234567.')
        return value

    def clean(self):
        data = super().clean()
        port, sec = data.get('smtp_port'), data.get('smtp_security')
        if port == 465 and sec == 'TLS':
            data['smtp_security'] = 'SSL'
        elif port == 587 and sec == 'SSL':
            data['smtp_security'] = 'TLS'
        return data

    def save(self, commit=True):
        obj = super().save(commit=False)
        password = self.cleaned_data.get('smtp_password')
        if password:
            obj.smtp_password = password
        if commit:
            obj.save()
        return obj


def _key_field(label, help_text):
    return forms.CharField(
        label=label, required=False, max_length=400,
        widget=forms.PasswordInput(render_value=False, attrs={'autocomplete': 'new-password', 'placeholder': 'Paste a new key to replace the saved one'}),
        help_text=help_text)


class ApiSettingsForm(StyledFormMixin, forms.Form):
    """AI & Muse tab: which AI to use, the keys (stored encrypted) and the Muse connection."""
    ai_provider = forms.ChoiceField(label='Which AI should LeadRadar use?', choices=UserSettings.AI_PROVIDER_CHOICES, initial='auto')

    anthropic_api_key = _key_field('Claude API key', 'From console.anthropic.com. Starts with sk-ant-.')
    clear_anthropic = forms.BooleanField(label='Remove my saved Claude key', required=False)
    anthropic_model = forms.CharField(label='Claude model', required=False, max_length=60)

    openai_api_key = _key_field('OpenAI API key', 'From platform.openai.com/api-keys. Starts with sk-.')
    clear_openai = forms.BooleanField(label='Remove my saved OpenAI key', required=False)
    openai_model = forms.CharField(label='OpenAI model', required=False, max_length=60)

    gemini_api_key = _key_field('Google Gemini API key', 'Free key at aistudio.google.com. Starts with AIza.')
    clear_gemini = forms.BooleanField(label='Remove my saved Gemini key', required=False)
    gemini_model = forms.CharField(label='Gemini model', required=False, max_length=60)

    muse_api_key = _key_field('Muse API key', 'The key from your Meta / Muse API account.')
    clear_muse = forms.BooleanField(label='Remove my saved Muse key', required=False)
    muse_api_endpoint = forms.CharField(label='Muse API address', required=False, max_length=255)

    def __init__(self, *args, settings_obj=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._style()
        if settings_obj is not None and not self.is_bound:
            for name in ('ai_provider', 'anthropic_model', 'openai_model', 'gemini_model', 'muse_api_endpoint'):
                self.initial[name] = getattr(settings_obj, name, '') or self.fields[name].initial or ''
        for name, hint in (('anthropic_model', 'claude-sonnet-4-5'), ('openai_model', 'gpt-4o-mini'),
                           ('gemini_model', 'gemini-2.5-flash'), ('muse_api_endpoint', 'https://api.meta.ai/v1')):
            self.fields[name].widget.attrs['placeholder'] = f'Leave empty for {hint}'

    def _clean_model(self, name):
        value = (self.cleaned_data.get(name) or '').strip()
        if value and not re.fullmatch(r'[A-Za-z0-9._:/-]{2,60}', value):
            raise forms.ValidationError('Use only letters, numbers and . _ - : / (for example gpt-4o-mini).')
        return value

    def clean_anthropic_model(self):
        return self._clean_model('anthropic_model')

    def clean_openai_model(self):
        return self._clean_model('openai_model')

    def clean_gemini_model(self):
        return self._clean_model('gemini_model')

    def clean_muse_api_endpoint(self):
        value = (self.cleaned_data.get('muse_api_endpoint') or '').strip()
        if value and not re.match(r'^https?://[^\s]+$', value, re.I):
            raise forms.ValidationError('Enter the full address, starting with https://')
        return value.rstrip('/')

    def _clean_key(self, name):
        value = (self.cleaned_data.get(name) or '').strip()
        if value and re.search(r'\s', value):
            raise forms.ValidationError('A key has no spaces. Copy it again without extra text.')
        return value

    def clean_anthropic_api_key(self):
        return self._clean_key('anthropic_api_key')

    def clean_openai_api_key(self):
        return self._clean_key('openai_api_key')

    def clean_gemini_api_key(self):
        return self._clean_key('gemini_api_key')

    def clean_muse_api_key(self):
        return self._clean_key('muse_api_key')


class AgencySettingsForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = UserSettings
        fields = ['agency_name', 'agency_tagline', 'agency_about', 'agency_website', 'logo_file', 'logo_url',
                  'font_family', 'brand_color', 'accent_color', 'dark_mode',
                  'booking_link', 'portfolio_enabled']
        widgets = {
            'brand_color': forms.TextInput(attrs={'type': 'color', 'class': 'h-10 w-20 p-1 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 cursor-pointer shadow-sm'}),
            'accent_color': forms.TextInput(attrs={'type': 'color', 'class': 'h-10 w-20 p-1 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 cursor-pointer shadow-sm'}),
            'font_family': forms.Select(attrs={'class': 'w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white text-sm font-medium focus:ring-2 focus:ring-indigo-500 shadow-sm'}),
            'logo_file': forms.FileInput(attrs={'class': 'w-full text-xs text-slate-500 dark:text-slate-400 file:mr-4 file:py-2 file:px-4 file:rounded-xl file:border-0 file:text-xs file:font-bold file:bg-indigo-50 dark:file:bg-indigo-950 file:text-indigo-600 dark:file:text-indigo-400 hover:file:bg-indigo-100 cursor-pointer'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style()
        self.fields['agency_about'].widget.attrs['rows'] = 4


class ToolBrandingForm(StyledFormMixin, forms.ModelForm):
    """How the dashboard itself looks (name, logo, colours, font). The portfolio and client pages are NOT affected:
    they use AgencySettingsForm (agency logo, brand colours, font)."""
    remove_logo = forms.BooleanField(required=False, label='Remove the saved logo')

    class Meta:
        model = UserSettings
        fields = ['tool_name', 'tool_logo_file', 'tool_logo_url', 'tool_primary_color', 'tool_accent_color', 'tool_font_family']
        widgets = {
            'tool_primary_color': forms.TextInput(attrs={'type': 'color', 'class': 'h-11 w-24 p-1 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 cursor-pointer shadow-sm'}),
            'tool_accent_color': forms.TextInput(attrs={'type': 'color', 'class': 'h-11 w-24 p-1 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 cursor-pointer shadow-sm'}),
            'tool_logo_file': forms.FileInput(attrs={'accept': 'image/png,image/jpeg,image/webp,image/gif', 'class': 'w-full text-xs text-slate-500 dark:text-slate-400 file:mr-4 file:py-2 file:px-4 file:rounded-xl file:border-0 file:text-xs file:font-bold file:bg-indigo-50 dark:file:bg-indigo-950 file:text-indigo-600 dark:file:text-indigo-300 file:cursor-pointer'}),
            'tool_name': forms.TextInput(attrs={'placeholder': 'LeadRadar AI', 'maxlength': 40, 'autocomplete': 'off'}),
            'tool_logo_url': forms.URLInput(attrs={'placeholder': 'https://...'}),
        }
        help_texts = {'tool_logo_url': 'Or paste the address of a logo image. An uploaded logo wins over this link.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style()
        self.fields['tool_name'].required = False
        self.fields['tool_font_family'].widget.attrs['class'] = INPUT_CLASS

    def _color(self, name, default):
        from .branding import clean_hex
        value = (self.cleaned_data.get(name) or '').strip()
        if value and clean_hex(value, '') != value.lower():
            raise forms.ValidationError('Pick a colour from the colour box (a value like #4f46e5).')
        return value.lower() or default

    def clean_tool_primary_color(self):
        from .branding import DEFAULT_PRIMARY
        return self._color('tool_primary_color', DEFAULT_PRIMARY.lower())

    def clean_tool_accent_color(self):
        from .branding import DEFAULT_ACCENT
        return self._color('tool_accent_color', DEFAULT_ACCENT.lower())

    def clean_tool_name(self):
        return ' '.join((self.cleaned_data.get('tool_name') or '').split())

    def save(self, commit=True):
        obj = super().save(commit=False)
        if self.cleaned_data.get('remove_logo'):
            obj.tool_logo_file = None
            obj.tool_logo_url = ''
        if commit:
            obj.save()
        return obj


class PublicLinksForm(StyledFormMixin, forms.Form):
    """The two parts of every public link: the website address (domain) and the link name (workspace slug)."""
    public_base_url = forms.CharField(
        label='Website address (domain)', required=False, max_length=200,
        widget=forms.TextInput(attrs={'placeholder': 'https://app.yourdomain.com', 'autocomplete': 'off', 'spellcheck': 'false'}),
        help_text='The address clients open, for example https://app.yourdomain.com. Leave it empty to use the default address.')
    link_name = forms.CharField(
        label='Link name', max_length=60, min_length=3,
        widget=forms.TextInput(attrs={'placeholder': 'your-agency', 'autocomplete': 'off', 'spellcheck': 'false'}),
        help_text='The last part of your links, for example /site/your-agency/. Letters, numbers and hyphens only.')

    def __init__(self, *args, workspace=None, settings_obj=None, **kwargs):
        self.workspace = workspace
        super().__init__(*args, **kwargs)
        if not self.is_bound:
            self.initial.setdefault('public_base_url', getattr(settings_obj, 'public_base_url', '') or '')
            self.initial.setdefault('link_name', getattr(workspace, 'slug', '') or '')
        self._style()

    def clean_public_base_url(self):
        from urllib.parse import urlparse
        value = (self.cleaned_data.get('public_base_url') or '').strip()
        if not value:
            return ''
        if not re.match(r'^[a-z][a-z0-9+.-]*://', value, re.I):
            value = 'https://' + value
        parts = urlparse(value)
        host = parts.hostname or ''
        if parts.scheme.lower() not in ('http', 'https') or not host or ' ' in value or not re.match(r'^[a-z0-9.-]+$', host, re.I) \
                or ('.' not in host and host.lower() != 'localhost'):
            raise forms.ValidationError('Enter a web address like https://app.yourdomain.com (just the domain, no page after it).')
        return f"{parts.scheme.lower()}://{parts.netloc.lower()}"

    def clean_link_name(self):
        from django.utils.text import slugify
        raw = (self.cleaned_data.get('link_name') or '').strip()
        value = slugify(raw)
        if len(value) < 3:
            raise forms.ValidationError('Use at least 3 letters or numbers.')
        if self.workspace is not None and Workspace.objects.filter(slug=value).exclude(pk=self.workspace.pk).exists():
            raise forms.ValidationError('That link name is already taken. Try another one.')
        return value


class PublicAddressForm(PublicLinksForm):
    """Only the website address (used by the quick "change address" box on the proposal page)."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields.pop('link_name', None)


class SuperAdminCreateUserForm(StyledFormMixin, forms.Form):
    full_name = forms.CharField(max_length=150, label='Full Name')
    email = forms.EmailField(label='Email Address')
    password = forms.CharField(widget=forms.PasswordInput(), label='Temporary Password')
    role = forms.ChoiceField(choices=User.ROLE_CHOICES, initial='admin', label='Role')
    is_approved = forms.BooleanField(initial=True, required=False, label='Approve Immediately')
    is_superuser = forms.BooleanField(initial=False, required=False, label='Grant Super Admin Access')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style()

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("A user with this email address already exists.")
        return email



class StyledPasswordChangeForm(StyledFormMixin, PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style()


class UserSMTPPasswordResetForm(PasswordResetForm):
    """
    Password-reset email:
    1. Tries the Super Admin's Platform System SMTP (Admin Settings).
    2. Tries the user's own saved SMTP mailbox.
    3. Otherwise uses global .env SMTP (or Super Admin UserSettings fallback).
    """
    def send_mail(self, subject_template_name, email_template_name, context, from_email, to_email,
                  html_email_template_name=None):
        import logging
        from django.conf import settings
        from .services import get_user_settings, _connection, _from_header, platform_mail_config

        logger = logging.getLogger(__name__)
        subject = ''.join(loader.render_to_string(subject_template_name, context).splitlines())
        body = loader.render_to_string(email_template_name, context)
        user = context.get('user')

        candidates = []
        ps_conn, ps_sender = platform_mail_config()
        if ps_conn is not None or ps_sender is not None:
            candidates.append((ps_conn, ps_sender or from_email))

        if user is not None:
            s = get_user_settings(user)
            if s.smtp_ready:
                candidates.append((_connection(s), _from_header(user, s)))

        if not candidates:
            candidates.append((None, from_email or settings.DEFAULT_FROM_EMAIL))

        last_err = None
        for connection, sender in candidates:
            try:
                EmailMultiAlternatives(subject, body, sender, [to_email], connection=connection).send(fail_silently=False)
                return
            except Exception as exc:
                last_err = exc
                logger.exception('Password reset email send failed via %s', sender)

        if last_err is not None:
            raise last_err
