"""The form for somebody's details, made of the fields of an event, and the form for such a field."""

from django import forms
from django.core.exceptions import ValidationError
from django.utils.text import capfirst

from people.accounts import may_change, save_details
from people.finder import Found, find_or_create, taken_by

from .fields import ATTR, K, clean_value, fields_of, value_of, values_at
from .models import FieldDefinition
from .services import key_for, save_values

CLASH = "Not saved: someone else already uses that email, KL ID or employee ID (or this was just saved twice). Check and try again."


def form_field(field) -> forms.Field:
    """The box for a field of an event."""
    common = {"label": field.label, "required": field.required or field.always_required}
    if field.kind == K.LONG_TEXT:
        return forms.CharField(widget=forms.Textarea(attrs={"rows": 3, "class": "form-control"}), **common)
    if field.kind == K.NUMBER:
        return forms.DecimalField(widget=forms.NumberInput(attrs={"class": "form-control"}), **common)
    if field.kind == K.EMAIL:
        return forms.EmailField(widget=forms.EmailInput(attrs={"class": "form-control"}), **common)
    if field.kind == K.DATE:
        return forms.DateField(widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}), **common)
    if field.kind in (K.YES_NO, K.CHOICE):
        choices = [("yes", "Yes"), ("no", "No")] if field.kind == K.YES_NO else [(choice, choice) for choice in field.choices]
        return forms.ChoiceField(choices=[("", "—"), *choices], widget=forms.Select(attrs={"class": "form-select"}), **common)
    return forms.CharField(max_length=300, widget=forms.TextInput(attrs={"class": "form-control"}), **common)


def _locked(person, by) -> dict[str, str]:
    """{built-in field: why this person can't change it for them}. The email and the IDs decide who can sign in as someone."""
    if not may_change(person, by):
        return dict.fromkeys(("email", "student_id", "employee_id"), "They are an admin, so only a main admin can change this.")
    if by.is_portal_admin:
        return {}
    locked = {"email": "Only admins can change an email."}
    if person.is_kl_verified:
        locked["student_id"] = "They proved this KL ID with a code, so only admins can change it."
    elif person.is_faculty or person.jobs.exists():
        locked["student_id"] = "They help at events, so only admins can change their KL ID."
    return locked


class DetailsForm(forms.Form):
    """One person's details for one event, in its fields: change them (save_to), or, with no person given, add someone
    (find_or_add). by: who fills it in."""

    def __init__(self, *args, event, applies_to, person=None, by=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.event, self.applies_to, self.person = event, applies_to, person
        self.definitions = fields_of(event, applies_to)
        values = values_at(event, person)
        locked = _locked(person, by) if person else {}
        for field in self.definitions:
            box = form_field(field)
            if field.builtin in locked:
                box.disabled, box.help_text = True, locked[field.builtin]
            if person is not None:
                box.initial = value_of(field, person, values)
            if applies_to == "student" and field.builtin in ("email", "student_id") and person is None:
                box.required, box.is_needed = False, True
                if field.builtin == "email":
                    box.help_text = "Not needed with a KL ID: they then sign in with ID@kluniversity.in."
            self.fields[f"f_{field.key}"] = box

    def clean(self):
        cleaned = super().clean()
        adding = self.person is None
        # A student added by KL ID signs in with their KL email, so no email is needed.
        by_kl_id = adding and self.applies_to == "student" and bool(cleaned.get("f_student_id"))
        for field in self.definitions:
            name = f"f_{field.key}"
            if name in self.errors or self.fields[name].disabled:
                continue
            given = cleaned.get(name)
            if field.builtin == "email" and adding and self.applies_to == "student" and not given:
                if not by_kl_id:
                    self.add_error(name, "Give their email or their KL ID.")
                continue
            value, problem = clean_value(field, given)
            if problem:
                self.add_error(name, f"{capfirst(problem)}.")
                continue
            cleaned[name] = value
            if field.builtin in ("email", "student_id", "employee_id") and not adding and name in self.changed_data:
                other = taken_by(field.builtin, value, besides=self.person)
                if other:
                    self.add_error(name, f"Someone already uses this {field.label}: {other.display_name} ({other.get_kind_display()}).")
        return cleaned

    def who(self) -> dict:
        """What was typed about the person themselves, as find_or_create() takes it."""
        given = {ATTR[self.applies_to][field.builtin]: self.cleaned_data.get(f"f_{field.key}") or "" for field in self.definitions if field.builtin}
        return {"name": given.pop("full_name", ""), **given}

    def save_extra(self, person) -> None:
        """Keep what only this event asks for."""
        save_values(self.event, person, {field.key: self.cleaned_data.get(f"f_{field.key}", "") for field in self.definitions if not field.builtin})

    def find_or_add(self) -> Found:
        """The person these details belong to, or a new one. Someone already on the portal keeps the details they have:
        only blank ones are filled in. The details of this event alone are saved either way."""
        found = find_or_create(**self.who())
        if found.problem:
            raise ValidationError(f"{capfirst(found.problem)}.")
        self.save_extra(found.person)
        return found

    def save_to(self, person):
        for field in self.definitions:
            if field.builtin and not self.fields[f"f_{field.key}"].disabled:
                attr, value = ATTR[self.applies_to][field.builtin], self.cleaned_data.get(f"f_{field.key}") or ""
                setattr(person, attr, value or None if attr == "email" else value)
        person.full_clean(exclude=["password", "kl_email"])
        save_details(person)
        self.save_extra(person)
        return person


class FieldForm(forms.ModelForm):
    """A field of an event. What a built-in one is about and holds stays as it is."""

    choices_text = forms.CharField(label="Choices (one per line)", required=False, widget=forms.Textarea(attrs={"rows": 3}))

    class Meta:
        model = FieldDefinition
        fields = ["applies_to", "label", "kind", "required", "position"]

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.event = event
        self.fields["choices_text"].initial = "\n".join(self.instance.choices or [])
        if self.instance.builtin:
            for name in ("applies_to", "kind", "choices_text"):
                self.fields[name].disabled = True
        if self.instance.always_required:
            self.fields["required"].disabled = True
            self.fields["required"].help_text = "Name and email are always required."

    def clean(self):
        cleaned = super().clean()
        cleaned["choices"] = list(filter(None, map(str.strip, (cleaned.get("choices_text") or "").splitlines())))
        if cleaned.get("kind") == K.CHOICE and not self.instance.builtin and len(cleaned["choices"]) < 2:
            self.add_error("choices_text", "Give at least two choices.")
        return cleaned

    def save(self, commit=True):
        field = self.instance
        if not field.builtin:
            field.choices = self.cleaned_data["choices"]
            field.key = field.key or key_for(field.event, field.applies_to, field.label)
        field.required = field.required or field.always_required
        return super().save(commit)
