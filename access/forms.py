"""Forms of the page Who does what."""

from django import forms

from events.models import Event
from people.fields import NameField, PhoneField
from people.forms import NewPersonForm

from .models import EventJob
from .parts import GROUPS, parts_of

Job = EventJob.Job


class NewHelperForm(NewPersonForm):
    """Someone who has no account yet, and their job here."""

    def __init__(self, *args, jobs, **kwargs):
        """jobs: the ones they may be given by whoever fills this in."""
        super().__init__(*args, **kwargs)
        self.jobs = jobs
        if len(jobs) > 1:
            self.fields["job"] = forms.ChoiceField(label="Job", choices=[(job.value, job.label) for job in jobs], widget=forms.RadioSelect)
            self.order_fields(["job"])

    @property
    def job(self) -> str:
        return self.cleaned_data.get("job") or self.jobs[0]

    def clean(self):
        super().clean()
        if self.job in EventJob.FOR_FACULTY and self.cleaned_data.get("kind") == "student":
            self.add_error("kind", f"A {self.job} is a faculty member.")
        return self.cleaned_data


class JobForm(forms.Form):
    """One person's job at an event: a volunteer's rooms, where the event has rooms, whether a judge is still one, and for
    admins a switch for each part."""

    def __init__(self, *args, row, switches: bool, parts=None, **kwargs):
        """parts: the ones to show switched on, when it isn't the ones they have."""
        super().__init__(*args, **kwargs)
        self.row = row
        if row.job == Job.VOLUNTEER and row.event.has("rooms"):
            self.fields["rooms"] = forms.ModelMultipleChoiceField(
                label="Rooms they look after", queryset=row.event.rooms.all(), initial=row.rooms.all(), required=False,
                widget=forms.CheckboxSelectMultiple, help_text="They see only these rooms, and take attendance only there.")
        self.parts = parts_of(row.job, row.event) if switches else {}
        shown = row.parts if parts is None else parts
        for name, part in self.parts.items():
            self.fields[name] = forms.BooleanField(label=part.label, help_text=part.help, initial=name in shown, required=False)
        if row.job == Job.JUDGE or self.parts and row.job != Job.MENTOR:  # a mentor who stops is removed, and their teams get another one
            self.fields["is_active"] = forms.BooleanField(
                label="Active", help_text="Off: they keep the job but can't do anything with it.", initial=row.is_active, required=False)

    @property
    def switches(self) -> dict[str, bool]:
        return {name: self.cleaned_data[name] for name in self.parts}

    def groups(self) -> list[tuple]:
        """[(title, switches)]: an organiser's many switches by subject, the few of anyone else together."""
        groups = GROUPS if self.row.job == Job.ORGANISER else [("What they can do", list(self.parts))]
        groups = [(title, [self[name] for name in names if name in self.parts]) for title, names in groups]
        return [(title, fields) for title, fields in groups if fields]


class FacultyRequestForm(forms.Form):
    """What somebody says who asks to be faculty."""

    full_name = NameField()
    employee_id = forms.CharField(label="Employee ID", max_length=50)
    department = forms.CharField(max_length=150)
    designation = forms.CharField(max_length=100, help_text="For example Assistant Professor.")
    phone = PhoneField()
    event = forms.ModelChoiceField(label="Event you'd like to judge", queryset=Event.objects.none(), required=False, empty_label="Not yet")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["event"].queryset = Event.objects.with_block("judges").upcoming().filter(status=Event.Status.PUBLISHED)


class AnswerForm(forms.Form):
    """Yes or no to one of them."""

    answer = forms.ChoiceField(choices=[("yes", "Yes"), ("no", "No")])
    note = forms.CharField(max_length=500, required=False)
    is_somebody_else = forms.BooleanField(required=False)
