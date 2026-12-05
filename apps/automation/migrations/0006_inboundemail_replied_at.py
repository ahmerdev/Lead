from django.db import migrations


class Migration(migrations.Migration):
    """Intentionally empty. "Replied" on the Replies page is worked out from the sent-mail history, so no new column is needed."""

    dependencies = [
        ('automation', '0005_sequence_approval_required'),
    ]

    operations = []
