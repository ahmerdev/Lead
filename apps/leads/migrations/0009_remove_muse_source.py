from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('leads', '0008_lead_email_verification'),
    ]

    operations = [
        migrations.AlterField(
            model_name='lead',
            name='source',
            field=models.CharField(choices=[('MANUAL', 'Manual Entry'), ('CSV_IMPORT', 'CSV Import'), ('DISCOVERY', 'Lead Discovery Engine'), ('OSM', 'OpenStreetMap (Real Business Data)'), ('INBOUND', 'Website Inquiry (Inbound)'), ('GAP_FINDER', 'Gap Finder (no / weak web presence)'), ('MAPS_AGENT', 'Auto Lead Agent (Google Maps)')], default='MANUAL', max_length=30),
        ),
    ]
