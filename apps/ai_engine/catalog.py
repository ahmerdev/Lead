"""The 7 services Avexia Digital sells, and the signals that tell us a lead needs each one."""

SERVICES = {
    'WEBSITE': {
        'label': 'Website Development',
        'pitch': 'a fast, modern, mobile-first website that turns visitors into enquiries',
    },
    'DJANGO': {
        'label': 'Custom Software / Django',
        'pitch': 'custom software built around how your business actually works',
    },
    'MOBILE': {
        'label': 'Mobile App Development',
        'pitch': 'a mobile app so customers can order, book or reach you in two taps',
    },
    'ERP_POS_CRM': {
        'label': 'ERP / POS / CRM Software',
        'pitch': 'one system for sales, stock, accounts and customers instead of spreadsheets',
    },
    'AI_AUTOMATION': {
        'label': 'AI Automation',
        'pitch': 'AI chat and workflow automation that answers customers and follows up for you 24/7',
    },
    'SHOPIFY': {
        'label': 'E-commerce / Shopify',
        'pitch': 'a Shopify store that sells online and is easy for your team to manage',
    },
    'SEO': {
        'label': 'SEO & Digital Marketing',
        'pitch': 'SEO and local marketing so people searching for you find you first',
    },
}

SERVICE_CHOICES = [('GENERAL', 'General (any service)')] + [(k, v['label']) for k, v in SERVICES.items()]


def service_label(key):
    return SERVICES.get(key, {}).get('label', 'Digital services')


def service_pitch(key):
    return SERVICES.get(key, {}).get('pitch', 'a better digital presence')
