"""The uploaded sheets, and what their columns were, are in the uploads app now. Their tables stay as they are."""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("uploads", "0001_uploaded_sheets"),
        ("hackathon", "0029_fields_and_details_moved_out"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(state_operations=[migrations.DeleteModel("ImportUpload"), migrations.DeleteModel("ImportMapping")]),
    ]
