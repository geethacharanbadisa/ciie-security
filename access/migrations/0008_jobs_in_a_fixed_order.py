"""Somebody's jobs at an event always stand in the same order."""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("access", "0007_faculty_requests"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="eventjob",
            options={"ordering": ["event", "person__full_name", "job"], "verbose_name": "job at an event", "verbose_name_plural": "jobs at events"},
        ),
    ]
