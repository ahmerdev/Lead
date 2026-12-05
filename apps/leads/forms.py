from django import forms
from .models import Lead

class LeadForm(forms.ModelForm):
    class Meta:
        model = Lead
        fields = ['business_name', 'website', 'email', 'phone', 'city', 'country', 'industry', 'status', 'notes']
        widgets = {
            'business_name': forms.TextInput(attrs={
                'class': 'w-full px-3.5 py-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 text-sm text-slate-900 dark:text-white placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/60 focus:border-indigo-500 transition',
                'placeholder': 'e.g. ABC Restaurant LLC'
            }),
            'website': forms.TextInput(attrs={
                'class': 'w-full px-3.5 py-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 text-sm text-slate-900 dark:text-white placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/60 focus:border-indigo-500 transition',
                'placeholder': 'https://abcrestaurant.com'
            }),
            'email': forms.EmailInput(attrs={
                'class': 'w-full px-3.5 py-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 text-sm text-slate-900 dark:text-white placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/60 focus:border-indigo-500 transition',
                'placeholder': 'contact@abcrestaurant.com'
            }),
            'phone': forms.TextInput(attrs={
                'class': 'w-full px-3.5 py-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 text-sm text-slate-900 dark:text-white placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/60 focus:border-indigo-500 transition',
                'placeholder': '+971 50 123 4567'
            }),
            'city': forms.TextInput(attrs={
                'class': 'w-full px-3.5 py-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 text-sm text-slate-900 dark:text-white placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/60 focus:border-indigo-500 transition',
                'placeholder': 'Dubai',
                'data-lr-suggest': 'cities',
                'data-lr-country': '#id_country',
            }),
            'country': forms.TextInput(attrs={
                'class': 'w-full px-3.5 py-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 text-sm text-slate-900 dark:text-white placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/60 focus:border-indigo-500 transition',
                'placeholder': 'e.g. Pakistan',
                'data-lr-suggest': 'countries',
            }),
            'industry': forms.Select(attrs={
                'class': 'w-full px-3.5 py-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 text-sm text-slate-900 dark:text-white placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/60 focus:border-indigo-500 transition'
            }),
            'status': forms.Select(attrs={
                'class': 'w-full px-3.5 py-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 text-sm text-slate-900 dark:text-white placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/60 focus:border-indigo-500 transition'
            }),
            'notes': forms.Textarea(attrs={
                'class': 'w-full px-3.5 py-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 text-sm text-slate-900 dark:text-white placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/60 focus:border-indigo-500 transition',
                'rows': 3,
                'placeholder': 'Key context or observations about this business...'
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The model's default country (a database default) must not be pre-filled for a new lead:
        # a Karachi lead would be saved as "Karachi, United Arab Emirates" and show that to the client.
        if not self.instance.pk and not self.is_bound and not kwargs.get('initial', {}).get('country'):
            self.initial['country'] = ''
        self.fields['country'].required = True
        self.fields['country'].error_messages['required'] = 'Enter the lead\'s country (for example Pakistan).'
        self.fields['business_name'].error_messages['required'] = 'Enter the business name.'
        self.fields['country'].widget.attrs['placeholder'] = 'e.g. Pakistan'

    def clean_country(self):
        return (self.cleaned_data.get('country') or '').strip()

    def clean_business_name(self):
        return (self.cleaned_data.get('business_name') or '').strip()


class LeadCSVImportForm(forms.Form):
    csv_file = forms.FileField(
        label='Select CSV File',
        help_text='Allowed format: .csv containing headers (business_name, website, email, phone, city, industry)',
        widget=forms.FileInput(attrs={
            'class': 'block w-full text-xs text-slate-600 dark:text-slate-400 file:mr-4 file:py-2.5 file:px-4 file:rounded-xl file:border-0 file:text-xs file:font-bold file:bg-indigo-600 file:text-white hover:file:bg-indigo-500 cursor-pointer transition',
            'accept': '.csv'
        })
    )
