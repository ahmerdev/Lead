# E1: sequences can no longer be set to "send without approval"; existing ones become "approve the first email".

from django.db import migrations, models


def no_approval_to_first(apps, schema_editor):
    apps.get_model("automation", "Sequence").objects.filter(approval="NONE").update(approval="FIRST")


class Migration(migrations.Migration):

    dependencies = [
        ("automation", "0004_alter_savedsearch_industry"),
    ]

    operations = [
        migrations.AlterField(
            model_name="sequence",
            name="approval",
            field=models.CharField(
                choices=[
                    ("FIRST", "Approve the first email of every lead (recommended)"),
                    ("ALL", "Approve every email"),
                ],
                default="FIRST",
                max_length=10,
            ),
        ),
        migrations.RunPython(no_approval_to_first, migrations.RunPython.noop),
    ]
