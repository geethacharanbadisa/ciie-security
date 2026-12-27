"""How one column is called on a page. No table changes."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("people", "0006_kinds_and_staff"),
    ]

    operations = [
        migrations.AlterField(model_name=model, name="is_staff", field=models.BooleanField(default=False, verbose_name="is an admin"))
        for model in ("person", "personevent")
    ]
