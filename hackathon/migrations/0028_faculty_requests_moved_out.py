"""The requests to be faculty are in the access app now. Their table stays as it is."""

import pgtrigger.migrations
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("access", "0007_faculty_requests"),
        ("hackathon", "0027_rounds_and_marks_moved_out"),
    ]

    operations = [
        # The access app has made its own triggers on this table, which write the same history.
        *(pgtrigger.migrations.RemoveTrigger(model_name="facultyrequest", name=trigger) for trigger in ("insert_insert", "update_update")),
        migrations.SeparateDatabaseAndState(state_operations=[migrations.DeleteModel("FacultyRequestEvent"), migrations.DeleteModel("FacultyRequest")]),
    ]
