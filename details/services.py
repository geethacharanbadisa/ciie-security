"""The fields that an event asks people for, and keeping what is filled in."""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils.text import slugify

from ops.copies import copy_to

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


def set_up_like(event, old, how_far) -> None:
    """A new event asks about people what another one does, under the same names in the Excel files."""
    copy_to(event, old.detail_fields.all())


def save_field(field) -> None:
    """Keep a field that somebody added or changed. ValidationError when another one is called so already."""
    field.key = field.key or key_for(field.event, field.applies_to, field.label)
    field.required = field.required or field.always_required
    try:
        with transaction.atomic():
            field.save()
    except IntegrityError:
        raise ValidationError({"label": "Another field already has this name."}) from None


def delete_field(field) -> None:
    """Nobody is asked for it any more. What people filled in stays in the database."""
    field.delete()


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
