# AI provider choice and keys (Claude, OpenAI, Gemini) plus the Muse key, all entered in Settings instead of .env.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0007_usersettings_help_whatsapp_number"),
    ]

    operations = [
        migrations.AddField(
            model_name="usersettings",
            name="ai_provider",
            field=models.CharField(
                choices=[("auto", "Automatic (best connected one)"), ("anthropic", "Claude (Anthropic)"), ("openai", "ChatGPT (OpenAI)"), ("gemini", "Gemini (Google)"), ("none", "Off (built-in rules only)")],
                default="auto", max_length=20, verbose_name="AI provider"),
        ),
        migrations.AddField(model_name="usersettings", name="anthropic_api_key_enc", field=models.TextField(blank=True)),
        migrations.AddField(model_name="usersettings", name="openai_api_key_enc", field=models.TextField(blank=True)),
        migrations.AddField(model_name="usersettings", name="anthropic_model", field=models.CharField(blank=True, max_length=60, verbose_name="Claude model")),
        migrations.AddField(model_name="usersettings", name="openai_model", field=models.CharField(blank=True, max_length=60, verbose_name="OpenAI model")),
        migrations.AddField(model_name="usersettings", name="gemini_model", field=models.CharField(blank=True, max_length=60, verbose_name="Gemini model")),
        migrations.AddField(model_name="usersettings", name="muse_api_key_enc", field=models.TextField(blank=True)),
        migrations.AddField(model_name="usersettings", name="muse_api_endpoint", field=models.CharField(blank=True, max_length=255, verbose_name="Muse API address")),
    ]
