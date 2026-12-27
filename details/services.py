"""Adding a field to an event, and keeping what is filled in. The page of the fields itself saves through its form."""

from django.utils.text import slugify

from .fields import clean_value
from .models import FieldDefinition, PersonDetails


def key_for(event, applies_to, label) -> str:
    """What a new field is called in the downloads for good: its name in small letters, with a number when that one is taken."""
    taken = set(event.detail_fields.filter(applies_to=applies_to).values_list("key", flat=True))
    base = key = slugify(label)[:40] or "field"
    n = 2
    while key in taken:
        key, n = f"{base}-{n}", n + 1
    return key


def add_field(event, applies_to, label) -> FieldDefinition:
    """A field for a short text with this name, or the one that is called so already."""
    label = " ".join(label.split())[:150] or "New field"
    there = event.detail_fields.filter(applies_to=applies_to)
    last = there.order_by("-position").first()
    return there.filter(label__iexact=label).first() or FieldDefinition.objects.create(
        event=event, applies_to=applies_to, key=key_for(event, applies_to, label), label=label, position=last.position + 1 if last else 20)


def save_values(event, person, given) -> None:
    """Keep these values of somebody next to the ones there are. given: {the key of a field that the event added: its value}."""
    row, _ = PersonDetails.objects.get_or_create(event=event, person=person)
    row.values |= given
    row.save()


def save_from_sheet(event, person, applies_to, cells) -> None:
    """The same from the row of an Excel sheet: a cell that is empty or that doesn't fit its field changes nothing."""
    if not any(cells.values()):
        return
    fields, given = {field.key: field for field in event.detail_fields.filter(applies_to=applies_to, builtin="")}, {}
    for key, cell in cells.items():
        value, problem = clean_value(fields[key], cell) if key in fields and cell else ("", "")
        if value != "" and not problem:
            given[key] = value
    if given:
        save_values(event, person, given)


def forget(event, person_ids) -> None:
    PersonDetails.objects.filter(event=event, person__in=person_ids).delete()
