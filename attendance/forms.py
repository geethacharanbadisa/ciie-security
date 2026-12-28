"""The boxes on the pages about who came. attendance/services.py saves what is typed."""

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from events.fields import MomentInput
from teams.models import Room

from .models import ChangeRequest, Presence
from .selectors import usual_name

How = Presence.How
MOST_TAKERS = 100  # accounts made at a time


class AddSomeoneForm(forms.Form):
    """Someone who came and isn't on the list. Whoever is on the website already needs no name here."""

    kind = forms.ChoiceField(
        label="Who is this?", widget=forms.RadioSelect, initial=How.WALK_IN,
        choices=[(How.WALK_IN, "Never registered (walk-in)"),
                 (How.MANUAL_ADD, "Says they registered, but their pass won't scan or can't be found")],
    )
    kl_id_or_email = forms.CharField(label="KL ID or email", max_length=200, widget=forms.TextInput(attrs={"autocapitalize": "off", "autocomplete": "off"}))
    name = forms.CharField(label="Full name", max_length=150, required=False, help_text="Only if they are new on this website.")
    phone = forms.CharField(label="Phone", max_length=20, required=False)

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        if not event.has("pass"):
            del self.fields["kind"]  # it tells a pass that won't scan from someone new

    def clean_kl_id_or_email(self):
        typed = self.cleaned_data["kl_id_or_email"]
        if "@" in typed:
            try:
                validate_email(typed)
            except ValidationError:
                raise ValidationError("Enter a KL ID or a valid email address.") from None
        return typed

    def who(self) -> dict:
        """What was typed, as services.add_someone() takes it."""
        data = self.cleaned_data
        return {"email" if "@" in data["kl_id_or_email"] else "kl_id": data["kl_id_or_email"], "name": data["name"], "phone": data["phone"],
                "how": data.get("kind", How.WALK_IN)}


class ListForm(forms.Form):
    """One more list for the whole event."""

    name = forms.CharField(label="What is it for?", max_length=100, widget=forms.TextInput(attrs={"placeholder": "After lunch"}),
                           error_messages={"required": "Give the list a name, such as After lunch."})
    starts_at = forms.DateTimeField(label="From when", required=False, widget=MomentInput(),
                                    help_text="The page opens this list by itself around then. Leave it empty if you don't know yet.")


def _name_and_id(person) -> str:
    return f"{person.full_name} ({person.student_id})" if person.full_name and person.student_id else person.display_name


def _rooms(**kwargs) -> forms.ModelMultipleChoiceField:
    return forms.ModelMultipleChoiceField(queryset=Room.objects.none(), widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}), **kwargs)


class LinksForm(forms.Form):
    """Attendance in the classrooms of an event: what this time is called, how long it can be taken, and where."""

    name = forms.CharField(label="What is it for?", max_length=100, help_text="The class teachers read this name in their Excel file.",
                           error_messages={"required": "Give it a name, such as Morning."})
    minutes = forms.IntegerField(label="For how many minutes?", min_value=1, max_value=24 * 60, initial=60, help_text="After that it is final.")
    opens_at = forms.DateTimeField(label="From when", required=False, widget=MomentInput(), help_text="Empty: from now on.")
    rooms = _rooms(label="In these rooms", error_messages={"required": "Tick at least one room."})

    def __init__(self, *args, event, with_teams, **kwargs):
        """with_teams: the rooms with teams, which are ticked at the start."""
        super().__init__(*args, **kwargs)
        self.fields["name"].initial = usual_name(event)
        self.fields["rooms"].queryset = event.rooms.all()
        self.fields["rooms"].initial = [room.pk for room in with_teams]

    @property
    def is_unusual(self) -> bool:
        """Whether something is wrong in the boxes that stay closed otherwise."""
        return bool(self.errors.keys() & {"opens_at", "rooms"})


class AskForm(forms.Form):
    """Whoever took attendance in a classroom asks an admin to put something right."""

    registration = forms.ChoiceField(label="Who is it about?")
    kind = forms.ChoiceField(label="What happened?", choices=ChangeRequest.Kind.choices)
    want_here = forms.ChoiceField(label="What is right?", choices=[("1", "They were here"), ("0", "They were not here")], initial="1", widget=forms.RadioSelect)
    note = forms.CharField(label="A few words", max_length=500, required=False, help_text="For example: came at 10:20.")

    def __init__(self, *args, people, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["registration"].choices = [("", "Pick a name"), *((place.pk, _name_and_id(place.person)) for place in people)]


class TakersForm(forms.Form):
    """New accounts for the people who take attendance."""

    names = forms.CharField(label="Their names, one on each line", widget=forms.Textarea(attrs={"rows": 4}),
                            error_messages={"required": "Type at least one name."})
    rooms = _rooms(label="Their rooms", required=False, help_text="They see only these rooms. You can change them later on the event's People page.")
    days = forms.IntegerField(label="How many days does the password work?", min_value=1, max_value=60, initial=7)

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["rooms"].queryset = event.rooms.all()

    def clean_names(self):
        names = [" ".join(line.split()) for line in self.cleaned_data["names"].splitlines() if line.strip()]
        if len(names) > MOST_TAKERS:
            raise ValidationError(f"At most {MOST_TAKERS} at a time.")
        if any(len(name) > 150 for name in names):
            raise ValidationError("A name is longer than 150 characters.")
        return names
