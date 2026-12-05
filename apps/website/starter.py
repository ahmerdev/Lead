"""Ready-made, honest starter content so the website looks complete on day one. Everything is editable in the dashboard."""
from .models import Service, SiteSettings

STARTER_SERVICES = [
    dict(title='Website Development', icon='bi-globe2',
         short_description='Fast, modern, mobile-first websites that look professional and turn visitors into enquiries.',
         description='Your website is your hardest-working salesperson. We design and build business websites, landing pages and portals that load fast, rank well and make it easy for customers to contact you.\n\nEvery site is responsive, SEO-ready and easy for your team to update.',
         features='Custom design - no cookie-cutter templates\nMobile-first, responsive layout\nSEO-ready structure and fast loading\nContact forms, WhatsApp and booking integration\nEasy content management\nHosting and launch support'),
    dict(title='Custom Software (Django)', icon='bi-code-slash',
         short_description='Web applications and portals built around how your business actually works.',
         description='When off-the-shelf tools do not fit, we build software that does. Django and Python give us a secure, scalable foundation for dashboards, portals, booking systems, marketplaces and internal tools.\n\nWe start with your process, not with technology, so the result saves your team real time.',
         features='Custom web apps and client portals\nSecure user accounts and permissions\nAPIs and third-party integrations\nAdmin dashboards and reports\nClean, documented, maintainable code\nOngoing support and improvements'),
    dict(title='Mobile App Development', icon='bi-phone',
         short_description='Android and iOS apps so customers can order, book or reach you in two taps.',
         description='We build mobile apps that are simple to use and reliable in the real world - from ordering and booking apps to field-staff tools.\n\nWe help you decide what to build first, launch quickly and improve from real user feedback.',
         features='Android and iOS apps from one codebase\nModern, easy-to-use interface\nPush notifications\nBackend and admin panel included\nApp store publishing help\nMaintenance and updates'),
    dict(title='ERP, POS & CRM Systems', icon='bi-diagram-3',
         short_description='One system for sales, stock, accounts and customers instead of scattered spreadsheets.',
         description='Replace spreadsheets and disconnected tools with a single system your whole team uses. We build ERP, point-of-sale and CRM software tailored to retail, distribution, clinics, restaurants and service businesses.\n\nYou see stock, sales and customer history in real time.',
         features='Inventory and purchasing\nPOS and invoicing\nCustomer and lead management (CRM)\nStaff roles and approvals\nReports and dashboards\nData migration from your old files'),
    dict(title='AI Automation', icon='bi-cpu',
         short_description='AI chat and workflow automation that answers customers and follows up for you, 24/7.',
         description='We use AI to remove repetitive work: answering common customer questions, qualifying enquiries, drafting replies, sorting documents and keeping your CRM up to date.\n\nEvery automation keeps a human in control where it matters.',
         features='AI chatbots for website and WhatsApp\nAutomatic lead follow-up\nDocument and email processing\nWorkflow automation between your tools\nReports generated automatically\nHuman approval where you want it'),
    dict(title='E-commerce & Shopify', icon='bi-cart3',
         short_description='Online stores that sell around the clock and are easy for your team to manage.',
         description='Whether you are starting a Shopify store or fixing a slow one, we design stores that make buying simple: clear product pages, fast checkout, local payment and shipping options.\n\nWe also connect your store to inventory, accounting and marketing tools.',
         features='Shopify and custom store builds\nProduct, collection and checkout design\nPayment and courier integrations\nSpeed and conversion optimisation\nInventory and order automation\nTraining for your team'),
    dict(title='SEO & Digital Marketing', icon='bi-graph-up-arrow',
         short_description='SEO and local marketing so people searching for your services find you first.',
         description='Being good is not enough if nobody finds you. We improve your technical SEO, content and Google Business presence, and run marketing that is measured by enquiries, not vanity numbers.\n\nYou receive clear reports in plain language.',
         features='Technical SEO audit and fixes\nKeyword research and content plan\nGoogle Business Profile optimisation\nLanding pages built to convert\nLocal and international SEO\nMonthly reporting'),
]

STARTER_ABOUT = (
    "We are a software house that builds websites, custom software, mobile apps, ERP/POS/CRM systems, AI automation and "
    "online stores for businesses in Pakistan and around the world.\n\n"
    "We keep things simple: understand your business first, build something that solves a real problem, and stay available "
    "after launch. You talk directly to the people building your project - no layers, no jargon."
)
STARTER_WHY = (
    "Business first | We start with your goals and customers, then choose the technology.\n"
    "Clear communication | Regular updates in plain language, and one person who always answers.\n"
    "Built to last | Clean, documented code and designs your team can maintain and grow.\n"
    "Honest pricing | A written scope and quote before work starts - no surprise costs."
)
STARTER_PROCESS = (
    "Discover | A short call to understand your business, goals and budget.\n"
    "Plan | A written scope, timeline and fixed quote you can approve.\n"
    "Build | Design and development with regular demos so there are no surprises.\n"
    "Launch & grow | We launch, train your team and keep improving with support."
)


def load_starter(workspace, agency_settings=None):
    """Create the website settings and the 7 services if they do not exist yet. Never overwrites existing text."""
    site, created = SiteSettings.objects.get_or_create(workspace=workspace)
    changed = []
    for field, value in (('about_body', STARTER_ABOUT), ('why_choose_us', STARTER_WHY), ('process_steps', STARTER_PROCESS),
                         ('mission', 'To give every business, big or small, software and a web presence that genuinely helps it grow.'),
                         ('vision', 'To be the technology partner businesses trust for the long term.')):
        if not getattr(site, field):
            setattr(site, field, value)
            changed.append(field)
    if changed:
        site.save(update_fields=changed)
    made = 0
    if not Service.objects.filter(workspace=workspace).exists():
        for order, row in enumerate(STARTER_SERVICES):
            Service.objects.create(workspace=workspace, sort_order=order, **row)
            made += 1
    return site, made
