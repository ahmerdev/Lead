# E1: a campaign must be approved before it can start. Campaigns already started keep running (marked as legacy).

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models.functions import Coalesce


def mark_started_campaigns(apps, schema_editor):
    Campaign = apps.get_model("marketing", "EmailCampaign")
    Campaign.objects.exclude(status="DRAFT").update(
        approved_at=Coalesce("started_at", "created_at"),
        approval_notes="Started before the approval step existed.",
    )


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("marketing", "0001_initial"),
    ]

    operations = [
        migrations.AddField(model_name="emailcampaign", name="approved_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(
            model_name="emailcampaign",
            name="approved_by",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="approved_campaigns", to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(model_name="emailcampaign", name="approval_fingerprint", field=models.CharField(blank=True, max_length=64)),
        migrations.AddField(model_name="emailcampaign", name="approved_audience", field=models.PositiveIntegerField(default=0)),
        migrations.AddField(model_name="emailcampaign", name="approval_notes", field=models.TextField(blank=True)),
        migrations.AlterField(
            model_name="emailcampaign",
            name="status",
            field=models.CharField(
                choices=[
                    ("DRAFT", "Draft"),
                    ("APPROVED", "Approved - ready to start"),
                    ("SENDING", "Sending"),
                    ("PAUSED", "Paused"),
                    ("DONE", "Finished"),
                ],
                db_index=True, default="DRAFT", max_length=10,
            ),
        ),
        migrations.RunPython(mark_started_campaigns, migrations.RunPython.noop),
    ]
