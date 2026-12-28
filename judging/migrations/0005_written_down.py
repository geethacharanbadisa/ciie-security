"""Two things that a round of a hackathon had without anybody choosing them are written down now, so that people can change them or
take them away: the questions that its judges answer in words, and how much each of three rounds counts. The version before this
one reads what is written here just as well."""

from decimal import Decimal

from django.db import migrations
from django.db.models import Count

QUESTIONS = ["One strength to tell the team", "One thing the team must test next"]
THREE_COUNT = {1: Decimal("0.25"), 2: Decimal("0.35"), 3: Decimal("0.40")}


def write_down(apps, schema_editor):
    rounds = apps.get_model("judging", "Round").objects.filter(event__kind="hackathon")
    rounds.filter(comment_prompts=[]).update(comment_prompts=QUESTIONS)
    of_three = rounds.order_by().values("event").annotate(many=Count("pk")).filter(many=3).values_list("event", flat=True)
    for position, weight in THREE_COUNT.items():
        rounds.filter(event__in=list(of_three), position=position, weight=None).update(weight=weight)


class Migration(migrations.Migration):

    dependencies = [
        ("judging", "0004_how_the_judges_share"),
    ]

    operations = [
        migrations.RunPython(write_down, migrations.RunPython.noop),
    ]
