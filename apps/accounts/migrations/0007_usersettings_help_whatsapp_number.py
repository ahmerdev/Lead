# Help Center WhatsApp number becomes a setting. Existing accounts keep the number that used to be hardcoded in the sidebar.

from django.db import migrations, models


def keep_current_number(apps, schema_editor):
    apps.get_model("accounts", "UserSettings").objects.filter(help_whatsapp_number="").update(help_whatsapp_number="923062180602")


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0006_usersettings_postal_address"),
    ]

    operations = [
        migrations.AddField(
            model_name="usersettings",
            name="help_whatsapp_number",
            field=models.CharField(
                blank=True,
                help_text='The "Help Center" button in the sidebar opens a WhatsApp chat with this number. Leave empty to hide the button.',
                max_length=30,
                verbose_name="Help Center WhatsApp number",
            ),
        ),
        migrations.RunPython(keep_current_number, migrations.RunPython.noop),
    ]
