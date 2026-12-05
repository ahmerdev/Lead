from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0008_usersettings_ai_providers_muse'),
    ]

    operations = [
        migrations.AddField(
            model_name='usersettings',
            name='tool_name',
            field=models.CharField(blank=True, help_text='Shown in the sidebar and the top bar. Leave empty to keep "LeadRadar AI".', max_length=40, verbose_name='Tool name'),
        ),
        migrations.AddField(
            model_name='usersettings',
            name='tool_logo_file',
            field=models.ImageField(blank=True, null=True, upload_to='tool_logos/', verbose_name='Tool logo'),
        ),
        migrations.AddField(
            model_name='usersettings',
            name='tool_logo_url',
            field=models.URLField(blank=True, verbose_name='Tool logo link'),
        ),
        migrations.AddField(
            model_name='usersettings',
            name='tool_primary_color',
            field=models.CharField(default='#4f46e5', max_length=20, verbose_name='Main color'),
        ),
        migrations.AddField(
            model_name='usersettings',
            name='tool_accent_color',
            field=models.CharField(default='#FF5B26', max_length=20, verbose_name='Highlight color'),
        ),
        migrations.AddField(
            model_name='usersettings',
            name='tool_font_family',
            field=models.CharField(choices=[('Plus Jakarta Sans', 'Plus Jakarta Sans (Modern Clean)'), ('Inter', 'Inter (SaaS Standard)'), ('Space Grotesk', 'Space Grotesk (Tech & Agency)'), ('Outfit', 'Outfit (Futuristic & Sleek)'), ('Poppins', 'Poppins (Friendly Geometric)'), ('Montserrat', 'Montserrat (Bold Corporate)'), ('DM Sans', 'DM Sans (Minimalist Professional)')], default='Plus Jakarta Sans', max_length=60, verbose_name='Tool font'),
        ),
    ]
