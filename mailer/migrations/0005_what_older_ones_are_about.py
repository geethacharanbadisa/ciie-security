from django.db import migrations


def read_the_keys(apps, schema_editor):
    """The key of an older email names its event: "added-12-345" went to a person who was added to event 12."""
    OutboxEmail, Event = apps.get_model("mailer", "OutboxEmail"), apps.get_model("events", "Event")
    for event in Event.objects.values_list("pk", flat=True):
        for about in ("added", "invite"):
            OutboxEmail.objects.filter(dedupe_key__startswith=f"{about}-{event}-").update(event=event, about=about)


class Migration(migrations.Migration):

    dependencies = [("mailer", "0004_letters_of_an_event")]

    operations = [migrations.RunPython(read_the_keys, migrations.RunPython.noop)]
