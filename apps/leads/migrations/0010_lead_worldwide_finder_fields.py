# Phase 2A: website status, client type, source url, state/province, duplicate keys (+ Wholesale / Distribution industries)

from django.db import migrations, models


def backfill(apps, schema_editor):
    """Existing records are kept as they are. Only the new helper columns are filled.

    A lead with a website becomes LISTED. A lead without one becomes UNKNOWN (never "no website"):
    older rows do not record whether the business really has none or the source simply gave no answer.
    """
    import re
    from urllib.parse import urlparse

    skip = ("facebook.com", "fb.com", "instagram.com", "twitter.com", "x.com", "linkedin.com", "youtube.com",
            "tiktok.com", "linktr.ee", "wa.me", "whatsapp.com", "google.com", "goo.gl", "maps.app", "g.page", "business.site")

    def domain(url):
        raw = (url or "").strip().lower()
        if not raw:
            return ""
        if "//" not in raw:
            raw = "//" + raw
        host = (urlparse(raw).hostname or "").strip(".")
        if host.startswith("www."):
            host = host[4:]
        if "." not in host or " " in host or any(host == h or host.endswith("." + h) for h in skip):
            return ""
        return host[:255]

    def phone(value):
        digits = re.sub(r"\D", "", value or "")
        return digits[-9:] if len(digits) >= 7 else ""

    Lead = apps.get_model("leads", "Lead")
    batch = []
    for lead in Lead.objects.all().only("id", "website", "phone").iterator(chunk_size=500):
        lead.domain_key = domain(lead.website)
        lead.phone_key = phone(lead.phone)
        if lead.website:
            lead.website_status = "LISTED"
            lead.website_status_source = "existing record"
        batch.append(lead)
        if len(batch) >= 500:
            Lead.objects.bulk_update(batch, ["domain_key", "phone_key", "website_status", "website_status_source"])
            batch = []
    if batch:
        Lead.objects.bulk_update(batch, ["domain_key", "phone_key", "website_status", "website_status_source"])


class Migration(migrations.Migration):

    dependencies = [
        ("leads", "0009_remove_muse_source"),
    ]

    operations = [
        migrations.AddField(
            model_name="lead",
            name="website_status",
            field=models.CharField(
                choices=[
                    ("LISTED", "Website listed"),
                    ("NOT_LISTED", "No website listed in the source"),
                    ("UNKNOWN", "Website status unknown"),
                    ("CONFIRMED_NONE", "Confirmed: no website"),
                ],
                db_index=True,
                default="UNKNOWN",
                help_text="UNKNOWN = never checked / the source gave no answer. NOT_LISTED = the source lists no website. CONFIRMED_NONE = verified by you.",
                max_length=15,
            ),
        ),
        migrations.AddField(
            model_name="lead",
            name="website_status_source",
            field=models.CharField(
                blank=True,
                help_text="Where the website status came from (e.g. OpenStreetMap, Google Maps listing, manual)",
                max_length=60,
            ),
        ),
        migrations.AddField(
            model_name="lead",
            name="client_type",
            field=models.CharField(
                blank=True,
                choices=[
                    ("", "Not classified"),
                    ("INTENT", "Buying-intent client"),
                    ("WEB_GAP", "Website & digital gap"),
                    ("SOFTWARE", "Business software prospect"),
                ],
                db_index=True,
                default="",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="lead",
            name="service_category",
            field=models.CharField(
                blank=True,
                help_text="Service this lead is most likely to need (key from the AI service catalog)",
                max_length=30,
            ),
        ),
        migrations.AddField(
            model_name="lead",
            name="source_url",
            field=models.URLField(
                blank=True,
                help_text="Original public page this lead was found on",
                max_length=500,
            ),
        ),
        migrations.AddField(
            model_name="lead",
            name="state_province",
            field=models.CharField(blank=True, max_length=100),
        ),
        migrations.AddField(
            model_name="lead",
            name="domain_key",
            field=models.CharField(blank=True, db_index=True, editable=False, max_length=255),
        ),
        migrations.AddField(
            model_name="lead",
            name="phone_key",
            field=models.CharField(blank=True, db_index=True, editable=False, max_length=20),
        ),
        migrations.AlterField(
            model_name="lead",
            name="industry",
            field=models.CharField(
                choices=[
                    ("Restaurant", "Restaurant & Cafe"),
                    ("Dental", "Dental & Clinic"),
                    ("Fitness", "Fitness & Gym"),
                    ("Real Estate", "Real Estate & Property"),
                    ("E-Commerce", "E-Commerce & Retail"),
                    ("Healthcare", "Healthcare & Medical"),
                    ("Legal", "Legal & Law Firm"),
                    ("Hospitality", "Hospitality & Hotel"),
                    ("Automotive", "Automotive & Garage"),
                    ("Home Services", "Home Services & Repairs"),
                    ("Manufacturing", "Manufacturing & Industry"),
                    ("Other", "Other Industry"),
                    ("Pharmacy", "Pharmacy & Chemist"),
                    ("Supermarket", "Supermarket & Grocery"),
                    ("Bakery", "Bakery & Sweets"),
                    ("Beauty Salon", "Beauty Salon & Spa"),
                    ("Barber", "Barber Shop"),
                    ("School", "School & Academy"),
                    ("University", "University & College"),
                    ("Tutoring", "Tutoring & Training Center"),
                    ("Bank", "Bank & Finance"),
                    ("Insurance", "Insurance Agency"),
                    ("Accounting", "Accounting & Tax"),
                    ("Travel Agency", "Travel Agency & Tours"),
                    ("Photography", "Photography & Video"),
                    ("Printing", "Printing & Packaging"),
                    ("Architecture", "Architects & Interior Design"),
                    ("Construction", "Construction & Contractors"),
                    ("Furniture", "Furniture & Home Decor"),
                    ("Fashion", "Clothing & Fashion"),
                    ("Jewelry", "Jewellery & Watches"),
                    ("Electronics", "Electronics & Mobile Shop"),
                    ("Pet Shop", "Pet Shop"),
                    ("Veterinary", "Veterinary Clinic"),
                    ("Laundry", "Laundry & Dry Cleaning"),
                    ("Car Rental", "Car Rental"),
                    ("Car Wash", "Car Wash & Detailing"),
                    ("Logistics", "Courier & Logistics"),
                    ("Events", "Wedding & Event Planning"),
                    ("Florist", "Florist & Gifts"),
                    ("IT Company", "Software & IT Company"),
                    ("Advertising", "Advertising & Marketing Agency"),
                    ("NGO", "NGO & Non-profit"),
                    ("Optician", "Optician & Eye Care"),
                    ("Physiotherapy", "Physiotherapy & Rehab"),
                    ("Yoga", "Yoga & Wellness Studio"),
                    ("Cinema", "Cinema & Entertainment"),
                    ("Bookshop", "Bookshop & Stationery"),
                    ("Hardware", "Hardware & Building Material"),
                    ("Coworking", "Coworking & Offices"),
                    ("Petrol Station", "Petrol Station"),
                    ("Agriculture", "Farm & Agriculture"),
                    ("Textile", "Textile & Garments"),
                    ("Hospital", "Hospital"),
                    ("Event Hall", "Event Halls & Banquets"),
                    ("Medical Lab", "Medical Lab & Diagnostics"),
                    ("Electrician", "Electrician & Solar"),
                    ("Cleaning", "Cleaning & Pest Control"),
                    ("Security", "Security Services"),
                    ("Recruitment", "Recruitment & HR"),
                    ("Consulting", "Consulting & Business Services"),
                    ("Wholesale", "Wholesale & Trading"),
                    ("Distribution", "Distribution & Warehousing"),
                ],
                default="Restaurant",
                max_length=100,
            ),
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
