"""A hackathon has a plan of the day and news. Those that are over get both too, and the calls for help, because the next one is made
like the last one."""

from django.db import migrations

ORDER = ["signup", "excel", "questions", "yes", "teams", "problems", "ideas", "plan", "news", "pass", "names", "rooms", "times", "mentors",
         "help", "judges", "rounds", "winners", "certificates", "feedback", "report"]


def add_them(apps, schema_editor):
    events = apps.get_model("events", "Event").objects.filter(kind="hackathon")
    for row in [*apps.get_model("events", "EventKind").objects.filter(slug="hackathon"), *events]:
        has = {*row.blocks, "plan", "news", *(["help"] if "teams" in row.blocks else [])}
        row.blocks = [block for block in ORDER if block in has]
        row.save(update_fields=["blocks"])


def take_them_out(apps, schema_editor):
    for model in ("EventKind", "Event"):
        for row in apps.get_model("events", model).objects.all():
            row.blocks = [block for block in row.blocks if block not in ("plan", "news")]
            row.save(update_fields=["blocks"])


class Migration(migrations.Migration):

    dependencies = [
        ("events", "0016_teams_can_call_for_help"),
    ]

    operations = [
        migrations.RunPython(add_them, take_them_out),
    ]
