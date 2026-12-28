"""At a hackathon, teams can call for help: the kind has that block from now on, and so have the hackathons that aren't over."""

from django.db import migrations
from django.utils import timezone


def with_help(blocks):
    """These blocks, with the new one where it stands in their order: before the judges."""
    if "help" in blocks or "teams" not in blocks:
        return blocks
    at = blocks.index("judges") if "judges" in blocks else len(blocks)
    return [*blocks[:at], "help", *blocks[at:]]


def add_it(apps, schema_editor):
    for kind in apps.get_model("events", "EventKind").objects.filter(slug="hackathon"):
        kind.blocks = with_help(kind.blocks)
        kind.save(update_fields=["blocks"])
    for event in apps.get_model("events", "Event").objects.filter(kind="hackathon", ends_at__gt=timezone.now()):
        event.blocks = with_help(event.blocks)
        event.save(update_fields=["blocks"])


def take_it_out(apps, schema_editor):
    for model in ("EventKind", "Event"):
        for row in apps.get_model("events", model).objects.filter(blocks__contains=["help"]):
            row.blocks = [block for block in row.blocks if block != "help"]
            row.save(update_fields=["blocks"])


class Migration(migrations.Migration):

    dependencies = [
        ("events", "0015_the_report_is_in_reports"),
    ]

    operations = [
        migrations.RunPython(add_it, take_it_out),
    ]
