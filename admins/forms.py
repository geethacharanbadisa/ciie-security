"""What admins fill in: about somebody's account, and to say which changes they look for."""

from django import forms
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.text import capfirst

from events.fields import with_a_line
from events.models import Event
from people.accounts import Level, save_details
from people.fields import NameField, PhoneField
from people.finder import clean_id, taken_by
from people.models import Person, is_kl_email, is_kl_id, normalise_email

from .changes import BY_ITSELF, TEAM, kinds

LEVELS = {
    Level.JOBS: "Most people. They do something only where they have a job.",
    Level.ADMIN: "Sees and changes everything: every event, everyone's account, the emails and the switches of the website.",
    Level.MAIN: "An admin who also says who else is one, changes data with SQL, and opens the repairs.",
}


class PersonForm(forms.ModelForm):
    """Everything about somebody that can be corrected. The boxes that only students or only faculty have go away with the other
    answer to the first question (static/css/ui.css); what they hold stays."""

    full_name = NameField(label="Name", help_text="For students, it goes on certificates.")
    phone = PhoneField(required=False)
    more = ("kl_email", "contact_email")  # hardly ever needed, so they stand folded away

    class Meta:
        model = Person
        fields = ("kind", "full_name", "email", "student_id", "employee_id", "phone", "institution", "branch", "year_of_study",
                  "designation", "kl_email", "contact_email")
        labels = {"kind": "They are", "email": "Email", "student_id": "KL ID", "institution": "College", "branch": "Branch or department",
                  "year_of_study": "Year of study", "kl_email": "KL email", "contact_email": "Another email"}
        help_texts = {
            "email": "They sign in with it, and get every email of ours there.",
            "student_id": "A KL email with the old ID in it changes along.",
            "employee_id": "Excel sheets find them by it.",
            "designation": "For example Professor.",
            "kl_email": "Only when it isn't the one above. They count as KL with it, and can sign in with it too.",
            "contact_email": "From an Excel sheet. Nobody can sign in with it.",
        }
        widgets = {"kind": forms.RadioSelect}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].choices = Person.Kind.choices
        self.fields["full_name"].required = bool(self.instance.full_name)  # somebody added by their ID can have none yet
        self.fields["contact_email"].required = False
        for field in self.fields.values():
            field.widget.attrs["autocomplete"] = "off"

    @property
    def more_is_open(self) -> bool:
        return any(self[name].errors or (self[name].value() and self[name].value() != self["email"].value()) for name in self.more)

    def _new(self, name, value):
        """The value, unless it is somebody else's. One that isn't being changed is left alone."""
        if name in self.changed_data and (other := taken_by(name, value, besides=self.instance)):
            raise ValidationError(format_html(
                'Someone already uses this {}: {} ({}). <a href="{}">Open their page</a>.', "email" if "email" in name else self.fields[name].label,
                other.display_name, other.get_kind_display(), reverse("admin_person", args=[other.pk])))
        return value

    def clean_email(self):
        return self._new("email", normalise_email(self.cleaned_data["email"]))

    def clean_kl_email(self):
        email = self._new("kl_email", normalise_email(self.cleaned_data["kl_email"]))
        if email and "kl_email" in self.changed_data and not is_kl_email(email):
            raise ValidationError("This isn't an email of KL University.")
        return email

    def clean_student_id(self):
        student_id = clean_id(self.cleaned_data["student_id"])
        if student_id and "student_id" in self.changed_data and not is_kl_id(student_id):
            raise ValidationError("A KL ID is a number of 8 to 12 digits, such as 2300012345.")
        return self._new("student_id", student_id)

    def clean_employee_id(self):
        employee_id = self._new("employee_id", clean_id(" ".join(self.cleaned_data["employee_id"].split())))
        if not employee_id and self.cleaned_data.get("kind") == Person.Kind.FACULTY:
            raise ValidationError("Faculty need an employee ID.")
        return employee_id

    def save(self):
        if "kl_email" in self.changed_data:
            self.instance.kl_verified_at = timezone.now() if self.instance.kl_email else None
        save_details(self.instance)
        return self.instance


class LevelForm(forms.Form):
    level = forms.ChoiceField(label="What they may do", widget=forms.RadioSelect,
                              choices=[(level.value, with_a_line(level.label, line)) for level, line in LEVELS.items()])


class ChangesForm(forms.Form):
    """Which changes to show."""

    kind = forms.ChoiceField(label="What", required=False)
    event = forms.ChoiceField(label="At which event", required=False)
    who = forms.ChoiceField(label="Who did it", required=False)
    day = forms.DateField(label="On which day", required=False, widget=forms.DateInput(attrs={"type": "date"}))

    def __init__(self, data):
        super().__init__(data)
        self.fields["kind"].choices = [("", "Everything"), *sorted(((kind.key, capfirst(kind.many)) for kind in kinds().values()), key=lambda pair: pair[1])]
        self.fields["event"].choices = [("", "Everywhere"), *Event.objects.order_by("-starts_at").values_list("slug", "title")]
        self.fields["who"].choices = [("", "Everyone"), (TEAM, "Admins and people with a job"), (BY_ITSELF, "The website, by itself")]
        who = data.get("who", "")
        if who.isdecimal() and (person := Person.objects.filter(pk=who).first()):  # from their page
            self.fields["who"].choices.append((who, person.display_name))
