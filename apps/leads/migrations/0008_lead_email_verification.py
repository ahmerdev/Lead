from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('leads', '0007_alter_lead_source'),
    ]

    operations = [
        migrations.AddField(
            model_name='lead',
            name='email_status',
            field=models.CharField(blank=True, choices=[('valid', 'Valid'), ('risky', 'Risky'), ('invalid', 'Invalid'), ('unknown', 'Unknown')], db_index=True, default='', help_text='Empty = not checked yet', max_length=10),
        ),
        migrations.AddField(
            model_name='lead',
            name='email_score',
            field=models.PositiveSmallIntegerField(blank=True, help_text='0-100 confidence that the address is deliverable', null=True),
        ),
        migrations.AddField(
            model_name='lead',
            name='email_reason',
            field=models.CharField(blank=True, max_length=250),
        ),
        migrations.AddField(
            model_name='lead',
            name='email_is_role',
            field=models.BooleanField(default=False, help_text='info@, sales@, support@ ...'),
        ),
        migrations.AddField(
            model_name='lead',
            name='email_is_catchall',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='lead',
            name='email_suggestion',
            field=models.CharField(blank=True, help_text='Suggested fix for a typo (gmial.com -> gmail.com)', max_length=254),
        ),
        migrations.AddField(
            model_name='lead',
            name='email_checked_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
