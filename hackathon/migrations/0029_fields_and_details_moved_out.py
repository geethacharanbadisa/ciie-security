"""The fields for details, and what was filled in, are in the details app now. Their tables stay as they are."""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("details", "0001_fields_and_details"),
        ("hackathon", "0028_faculty_requests_moved_out"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(state_operations=[migrations.DeleteModel("FieldDefinition"), migrations.DeleteModel("PersonDetails")]),
    ]
