"""The hackathons that have rules of their own for their teams ask for a link to the code and to a short video too, as new ones do
(teams.selectors.usual_rules)."""

from django.db import migrations


def ask_for_them(apps, schema_editor):
    apps.get_model("teams", "TeamRules").objects.filter(event__kind="hackathon").update(asks_for_code=True, asks_for_video=True)


class Migration(migrations.Migration):

    dependencies = [
        ("events", "0015_the_report_is_in_reports"),
        ("teams", "0004_links_and_asking_to_join"),
    ]

    operations = [
        migrations.RunPython(ask_for_them, migrations.RunPython.noop),
    ]
