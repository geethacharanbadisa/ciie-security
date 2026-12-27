"""What an event asks about people besides what is on their account: what fits into a field, new fields, and what somebody has in them."""

import datetime

import pytest

from details.fields import added_columns, clean_value, details_of, fields_of, values_at
from details.models import FieldDefinition, PersonDetails
from details.services import add_field, save_from_sheet, save_values

pytestmark = pytest.mark.django_db
Kind = FieldDefinition.Kind


@pytest.mark.parametrize("kind, given, kept", [
    (Kind.TEXT, "  Asha ", "Asha"), (Kind.TEXT, 2300012345.0, "2300012345"),
    (Kind.EMAIL, "Asha@Example.com ", "asha@example.com"), (Kind.PHONE, "+91 98765 43210", "+91 98765 43210"),
    (Kind.NUMBER, "2", 2), (Kind.NUMBER, "2.50", 2.5), (Kind.DATE, "15/06/2005", "2005-06-15"), (Kind.DATE, datetime.date(2005, 6, 15), "2005-06-15"),
    (Kind.YES_NO, "Y", "yes"), (Kind.YES_NO, "false", "no"), (Kind.CHOICE, "m", "M"), (Kind.CHOICE, "", ""),
])
def test_what_fits_is_kept_in_one_way_of_writing(kind, given, kept):
    assert clean_value(FieldDefinition(kind=kind, choices=["S", "M"]), given) == (kept, "")


@pytest.mark.parametrize("kind, given, why", [
    (Kind.EMAIL, "asha", "not a valid email"), (Kind.PHONE, "12", "not a phone number"), (Kind.NUMBER, "two", "not a number"),
    (Kind.NUMBER, "NaN", "not a number"), (Kind.NUMBER, "Infinity", "not a number"), (Kind.DATE, "31/02/2005", "not a date"),
    (Kind.YES_NO, "maybe", "not yes or no"), (Kind.CHOICE, "XL", "not one of: S, M"),
])
def test_what_does_not_fit_says_why(kind, given, why):
    value, problem = clean_value(FieldDefinition(kind=kind, choices=["S", "M"]), given)
    assert value is None and why in problem


def test_only_a_field_that_must_be_filled_in_can_not_be_empty():
    assert clean_value(FieldDefinition(required=True), " ") == clean_value(FieldDefinition(builtin="name"), None) == (None, "required, but empty")


def test_a_new_field_gets_a_name_of_its_own_for_the_downloads(make_event):
    event = make_event(kind="ideathon")
    fields_of(event, "student")
    size = add_field(event, "student", " T-shirt  size ")
    assert (size.label, size.key, size.kind) == ("T-shirt size", "t-shirt-size", Kind.TEXT)
    assert add_field(event, "student", "T-SHIRT SIZE") == size  # the one that is there
    assert add_field(event, "student", "T shirt size").key == "t-shirt-size-2" and add_field(event, "faculty", "T-shirt size").key == "t-shirt-size"
    assert add_field(event, "student", "Größe 👕").key and len(add_field(event, "student", "x" * 400).label) == 150
    assert [field.label for field in fields_of(event, "student")][-1] == "x" * 150  # after the others


def test_what_somebody_has_in_the_fields(make_event, make_person):
    event, asha = make_event(kind="ideathon"), make_person(full_name="Asha Rao", email="asha@example.com", student_id="2300012345", phone="")
    size, bus = add_field(event, "student", "Size"), add_field(event, "student", "Comes by bus")
    FieldDefinition.objects.filter(pk=bus.pk).update(kind=Kind.YES_NO)
    assert values_at(event, None) == values_at(event, asha) == {} and details_of(event, asha, added_only=True) == []
    save_from_sheet(event, asha, "student", {"size": "", "comes-by-bus": "perhaps", "gone": "x"})
    assert not PersonDetails.objects.exists()  # an empty cell, one that doesn't fit, and a column for no field
    save_from_sheet(event, asha, "student", {"size": "M", "comes-by-bus": "y"})
    save_values(event, asha, {"size": "L"})
    assert details_of(event, asha, added_only=True) == [("Size", "L"), ("Comes by bus", "Yes")]
    everything = details_of(event, asha)
    assert ("Email", "asha@example.com") in everything and ("KL ID", "2300012345") in everything and not dict(everything).get("Phone") and "Name" not in dict(everything)
    headings, cells = added_columns(event, "student")
    assert headings == ["Size", "Comes by bus"] and cells(asha.pk) == ["L", "Yes"] and cells(0) == ["", ""]
