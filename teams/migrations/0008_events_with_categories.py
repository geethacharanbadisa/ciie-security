"""The events that have categories say yes to them, now that there is a question for it."""

from django.db import migrations


def say_yes(apps, schema_editor):
    apps.get_model("teams", "TeamRules").objects.exclude(categories=[]).update(by_category=True)


class Migration(migrations.Migration):

    dependencies = [
        ("teams", "0007_problems_in_categories"),
    ]

    operations = [
        migrations.RunPython(say_yes, migrations.RunPython.noop),
    ]
