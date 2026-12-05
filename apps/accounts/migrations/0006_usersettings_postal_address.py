# E1: postal address for marketing emails (CAN-SPAM and similar laws)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_usersettings_booking_link"),
    ]

    operations = [
        migrations.AddField(
            model_name="usersettings",
            name="postal_address",
            field=models.TextField(
                blank=True,
                help_text="Shown at the bottom of every marketing email. Anti-spam laws such as CAN-SPAM require a real postal address (street address or registered P.O. box).",
                verbose_name="Business postal address",
            ),
        ),
    ]
