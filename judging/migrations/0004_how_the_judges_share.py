"""How many judges look at each team of an event, and whether every round has other ones. A website that goes back to the version
before this one goes on without these columns: the database fills them in."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("judging", "0003_a_plural"),
    ]

    operations = [
        migrations.AddField(
            model_name="rubricsettings",
            name="judges_per_team",
            field=models.PositiveSmallIntegerField(db_default=2, default=2, verbose_name="judges for each team"),
        ),
        migrations.AddField(
            model_name="rubricsettings",
            name="judges_change",
            field=models.BooleanField(
                db_default=False, default=False, help_text="Off: the same judges stay with a team all the time.", verbose_name="other judges in every round"),
        ),
    ]
