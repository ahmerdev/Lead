from django import forms

from apps.leads.models import Lead

from .models import EmailCampaign

INPUT = ('w-full px-4 py-2.5 rounded-2xl border border-slate-300 dark:border-slate-800 bg-white dark:bg-slate-950 text-slate-900 dark:text-slate-100 text-sm '
         'placeholder-slate-400 focus:ring-2 focus:ring-indigo-500 focus:outline-none transition shadow-sm')


class CampaignForm(forms.ModelForm):
    industries = forms.MultipleChoiceField(required=False, choices=(), widget=forms.CheckboxSelectMultiple, label='Industries',
                                           help_text='Leave all unticked for every industry.')
    statuses = forms.MultipleChoiceField(required=True, choices=[(k, v) for k, v in Lead.STATUS_CHOICES if k in ('NEW', 'CONTACTED')],
                                         widget=forms.CheckboxSelectMultiple, label='Pipeline stages',
                                         help_text='People who already replied or are in a deal are never included.')
    scheduled_at = forms.DateTimeField(
        required=False, input_formats=['%Y-%m-%dT%H:%M'], label='Start sending at',
        widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
        help_text='Optional. Empty = start as soon as you press Start.')

    class Meta:
        model = EmailCampaign
        fields = ['name', 'subject', 'body', 'countries', 'cities', 'industries', 'statuses', 'min_score',
                  'skip_in_sequences', 'daily_limit', 'scheduled_at']
        widgets = {'body': forms.Textarea(attrs={'rows': 12}),
                   'countries': forms.TextInput(attrs={'placeholder': 'Pakistan, United Arab Emirates'}),
                   'cities': forms.TextInput(attrs={'placeholder': 'Karachi, Dubai'}),
                   'min_score': forms.NumberInput(attrs={'min': 0, 'max': 100}),
                   'daily_limit': forms.NumberInput(attrs={'min': 1, 'max': 500})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['industries'].choices = list(Lead.INDUSTRY_CHOICES)
        if self.instance.pk:
            self.initial['industries'] = self.instance.industry_list
            self.initial['statuses'] = self.instance.status_list
        else:
            self.initial.setdefault('statuses', ['NEW', 'CONTACTED'])
            self.initial.setdefault('body', DEFAULT_BODY)
            self.initial.setdefault('subject', 'A quick idea for {{business_name}}')
        for name, field in self.fields.items():
            w = field.widget
            if isinstance(w, (forms.CheckboxSelectMultiple, forms.CheckboxInput)):
                continue
            w.attrs['class'] = INPUT

    def clean_industries(self):
        return ','.join(self.cleaned_data.get('industries') or [])

    def clean_statuses(self):
        return ','.join(self.cleaned_data.get('statuses') or ['NEW', 'CONTACTED'])

    def clean_min_score(self):
        v = self.cleaned_data.get('min_score') or 0
        if v > 100:
            raise forms.ValidationError('Use 0 to 100.')
        return v

    def clean_daily_limit(self):
        v = self.cleaned_data.get('daily_limit') or 50
        if not 1 <= v <= 500:
            raise forms.ValidationError('Use a number between 1 and 500. Start with 20-50 for a new mailbox.')
        return v


DEFAULT_BODY = """Hi {{first_name}},

I run a small digital agency and I came across {{business_name}} in {{city}}. We help {{industry}} businesses get more customers online with a fast website, better Google visibility and simple marketing.

If that is useful, you can see our work and send us a message here:
{{website_link}}

Or just reply to this email. Happy to share a few free ideas for {{business_name}}.

Regards,
{{sender_name}}"""
