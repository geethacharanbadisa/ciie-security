"""The fields of an event, what somebody has in them, and what may go into each. The pages, the Excel uploads and the downloads
all go by these."""

import datetime
import re
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from people.models import normalise_email

from .models import FieldDefinition, PersonDetails

K = FieldDefinition.Kind
# key, label, type, attribute of the person
BUILTINS = {
    "student": [
        ("name", "Name", K.TEXT, "full_name"),
        ("email", "Email", K.EMAIL, "email"),
        ("phone", "Phone", K.PHONE, "phone"),
        ("student_id", "KL ID", K.TEXT, "student_id"),
        ("institution", "College", K.TEXT, "institution"),  # only where people from other colleges take part
        ("branch", "Branch", K.TEXT, "branch"),
        ("year", "Year", K.TEXT, "year_of_study"),
    ],
    "faculty": [
        ("name", "Name", K.TEXT, "full_name"),
        ("email", "Email", K.EMAIL, "email"),
        ("employee_id", "Employee ID", K.TEXT, "employee_id"),
        ("designation", "Designation", K.TEXT, "designation"),
        ("department", "Department", K.TEXT, "branch"),
        ("phone", "Phone", K.PHONE, "phone"),
    ],
}
ATTR = {applies_to: {key: attr for key, _, _, attr in rows} for applies_to, rows in BUILTINS.items()}


def whom_of(event) -> dict[str, str]:
    """The people that this event knows something about: {"student" or "faculty": who that is}."""
    whom = {"student": "Everyone who takes part"}
    if event.has("judges") or event.has("mentors"):
        whom["faculty"] = "Judges and mentors"
    return whom


def fields_of(event, applies_to) -> list[FieldDefinition]:
    """The fields for those who take part ("student") or for the faculty of this event. The built-in ones are made here, the first
    time somebody asks."""
    existing = set(event.detail_fields.filter(applies_to=applies_to, builtin__gt="").values_list("builtin", flat=True))
    for i, (key, label, kind, _) in enumerate(BUILTINS[applies_to]):
        if key not in existing and not (key == "institution" and event.needs_kl_ids):
            FieldDefinition.objects.get_or_create(
                event=event, applies_to=applies_to, key=key,
                defaults={"label": label, "kind": kind, "builtin": key, "position": i, "required": key in ("name", "email")},
            )
    return list(FieldDefinition.objects.filter(event=event, applies_to=applies_to))


# --- What somebody has in them ------------------------------------------------------------------------


def values_at(event, person) -> dict:
    """{key: value} of the fields that this event added."""
    if person is None or person.pk is None:
        return {}  # someone being added: nothing saved yet
    row = PersonDetails.objects.filter(event=event, person=person).first()
    return row.values if row else {}


def value_of(field, person, values):
    """What somebody has in a field. values: theirs in the fields that the event added."""
    if field.builtin:
        return getattr(person, ATTR[field.applies_to][field.builtin], "") or ""
    return values.get(field.key, "")


def display(field, value) -> str:
    if value in (None, ""):
        return ""
    if field.kind == K.YES_NO:
        return "Yes" if value in (True, "yes") else "No"
    return str(value)


def details_of(event, person, applies_to="student", *, added_only=False) -> list[tuple[str, str]]:
    """What this event knows about someone who takes part ("student") or about one of its faculty, besides their name: [(label, what it
    says)], without the empty ones. added_only: not what is on their account."""
    values = values_at(event, person)
    known = [(field.label, display(field, value_of(field, person, values))) for field in fields_of(event, applies_to)
             if field.builtin != "name" and not (added_only and field.builtin)]
    return [(label, text) for label, text in known if text]


def added_columns(event, applies_to):
    """(the headings, a function from the ID of a person to their cells) for a table with the fields that this event added."""
    fields = [field for field in fields_of(event, applies_to) if not field.builtin]
    values = {row.person_id: row.values for row in event.person_details.all()} if fields else {}
    return [field.label for field in fields], lambda person_id: [display(field, values.get(person_id, {}).get(field.key)) for field in fields]


# --- What may go into a field ---------------------------------------------------------------------------


def clean_value(field, raw):
    """(the value to keep, ""), or (None, what is wrong with it). raw: a word, a number or a date from a form or an Excel cell."""
    if isinstance(raw, str):
        raw = raw.strip()
    if raw in (None, ""):
        if field.required or field.always_required:
            return None, "required, but empty"
        return "", ""
    text = str(raw).strip()
    if isinstance(raw, float) and raw.is_integer():
        text = str(int(raw))
    if field.kind == K.EMAIL:
        try:
            validate_email(text)
        except ValidationError:
            return None, f"\"{text}\" is not a valid email"
        return normalise_email(text), ""
    if field.kind == K.PHONE:
        digits = re.sub(r"\D", "", text)
        if not 10 <= len(digits) <= 15:
            return None, f"\"{text}\" is not a phone number (10 to 15 digits)"
        return text, ""
    if field.kind == K.NUMBER:
        try:
            number = Decimal(text)
        except InvalidOperation:
            number = Decimal("NaN")
        if not number.is_finite():
            return None, f"\"{text}\" is not a number"
        return float(number) if number != number.to_integral_value() else int(number), ""
    if field.kind == K.DATE:
        if isinstance(raw, (datetime.date, datetime.datetime)):
            return (raw.date() if isinstance(raw, datetime.datetime) else raw).isoformat(), ""
        for written in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"):
            try:
                return datetime.datetime.strptime(text, written).date().isoformat(), ""
            except ValueError:
                pass
        return None, f"\"{text}\" is not a date (use 2026-12-04 or 04/12/2026)"
    if field.kind == K.YES_NO:
        word = text.lower()
        if word in ("yes", "y", "true", "1"):
            return "yes", ""
        if word in ("no", "n", "false", "0"):
            return "no", ""
        return None, f"\"{text}\" is not yes or no"
    if field.kind == K.CHOICE:
        match = next((choice for choice in field.choices if choice.lower() == text.lower()), None)
        if match is None:
            return None, f"\"{text}\" is not one of: {', '.join(field.choices)}"
        return match, ""
    return text, ""
