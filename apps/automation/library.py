"""
Starter 4-step email sequences, one per service. Plain, short, honest, no fake urgency.

Placeholders: {{first_name}} {{business_name}} {{website}} {{city}} {{industry}} {{sender_name}}
              {{service}} {{service_pitch}} {{opening}} {{unsubscribe_link}}
{{opening}} becomes the AI's real, specific opening line when research exists, else a neutral sentence.
"""

SERVICE_ANGLES = {
    'WEBSITE': {
        'subject': 'A faster website for {{business_name}}?',
        'hook': "I had a look at {{website}} on my phone and think a faster, cleaner site could bring {{business_name}} more enquiries.",
        'proof': "We rebuild business websites so they load fast, look right on mobile and make it obvious how to contact you.",
        'ask': "Would you like me to send two or three quick ideas for {{website}}? No cost, no strings.",
    },
    'DJANGO': {
        'subject': 'Software built around how {{business_name}} works',
        'hook': "Many {{industry}} businesses end up running on spreadsheets and WhatsApp threads because off-the-shelf software never quite fits.",
        'proof': "We build custom web software (Django) for exactly those workflows: orders, jobs, approvals, reports, customer portals.",
        'ask': "If something in your day-to-day feels clunky, tell me what it is and I will tell you honestly whether software would fix it.",
    },
    'MOBILE': {
        'subject': 'An app for {{business_name}} customers?',
        'hook': "Customers in {{city}} increasingly expect to order, book or get updates from an app instead of calling.",
        'proof': "We design and build iOS and Android apps for local businesses, from a simple booking app to a full ordering experience.",
        'ask': "Want a short walk-through of what an app could look like for {{business_name}}?",
    },
    'ERP_POS_CRM': {
        'subject': 'One system for sales, stock and customers at {{business_name}}',
        'hook': "Running sales, stock, accounts and customer records in separate places costs {{industry}} businesses time and money every week.",
        'proof': "We build POS, ERP and CRM systems that put it all in one place, with reports you can read on your phone.",
        'ask': "Would a 15-minute call to see a demo built for {{industry}} businesses be useful?",
    },
    'AI_AUTOMATION': {
        'subject': 'Answering customers 24/7 at {{business_name}}',
        'hook': "Enquiries that arrive after hours or sit waiting for a reply are often the ones that go to a competitor.",
        'proof': "We set up AI chat and automations (WhatsApp, website, email) that answer common questions, book appointments and follow up for you.",
        'ask': "Happy to show a quick example using your own business details. Shall I send it over?",
    },
    'SHOPIFY': {
        'subject': 'Selling online with Shopify: {{business_name}}',
        'hook': "A store that is easy to manage and quick to buy from makes a big difference to online sales.",
        'proof': "We build and improve Shopify stores: design, product setup, payments, shipping and the apps that actually help.",
        'ask': "Would you like a short review of your current store with 3 specific improvements?",
    },
    'SEO': {
        'subject': 'Being found in {{city}}: {{business_name}}',
        'hook': "When people in {{city}} search for a {{industry}} business, the first few results get most of the clicks.",
        'proof': "We help local businesses show up with practical SEO: Google Business Profile, on-page fixes and content that matches what people search for.",
        'ask': "Want me to send a quick report of where {{website}} stands today and the three fixes with the biggest effect?",
    },
    'GENERAL': {
        'subject': 'Quick idea for {{business_name}}',
        'hook': "I help {{industry}} businesses in {{city}} get more customers from their website, WhatsApp and search.",
        'proof': "{{service_pitch}}.",
        'ask': "Would it be useful if I sent two or three specific ideas for {{business_name}}?",
    },
}


def default_steps(service_key):
    """Returns [(order, delay_days, subject, body)] for a new sequence."""
    a = SERVICE_ANGLES.get(service_key) or SERVICE_ANGLES['GENERAL']
    step1 = (
        1, 0, a['subject'],
        "Hi {{first_name}},\n\n{{opening}}\n\n" + a['hook'] + "\n\n" + a['proof'] + "\n\n" + a['ask'] + "\n\nRegards,\n{{sender_name}}",
    )
    step2 = (
        2, 3, '',
        "Hi {{first_name}},\n\nJust following up on my note about " + "{{service}}" + " for {{business_name}}. "
        "Happy to share a short example if that is easier than a call.\n\nRegards,\n{{sender_name}}",
    )
    step3 = (
        3, 4, '',
        "Hi {{first_name}},\n\nOne more thought: most of our {{industry}} clients started with one small, "
        "specific fix and grew from there. If a small first step makes sense for {{business_name}}, reply with "
        "\"yes\" and I will send options.\n\nRegards,\n{{sender_name}}",
    )
    step4 = (
        4, 5, '',
        "Hi {{first_name}},\n\nI will stop here so I do not clutter your inbox. If the timing changes, just reply "
        "and I will pick it up.\n\nWishing {{business_name}} a great season.\n{{sender_name}}",
    )
    return [step1, step2, step3, step4]
