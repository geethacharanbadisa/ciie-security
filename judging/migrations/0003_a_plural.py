"""How several of these rows are called on a page. No table changes."""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("judging", "0002_who_is_best"),
    ]

    operations = [
        migrations.AlterModelOptions(name="rubricsettings", options={"verbose_name_plural": "rubric settings"}),
    ]
