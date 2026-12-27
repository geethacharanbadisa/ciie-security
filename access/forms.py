"""Forms of the page Who does what."""

from django import forms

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
        if self.parts or row.job == Job.JUDGE:
            self.fields["is_active"] = forms.BooleanField(
                label="Active", help_text="Off: they keep the job but can't do anything with it.", initial=row.is_active, required=False)

    @property
    def switches(self) -> dict[str, bool]:
        return {name: self.cleaned_data[name] for name in self.parts}

    def groups(self) -> list[tuple]:
        """[(title, switches)]: an organiser's many switches by subject, a volunteer's few together."""
        groups = [("What they can do", list(self.parts))] if self.row.job == Job.VOLUNTEER else GROUPS
        groups = [(title, [self[name] for name in names if name in self.parts]) for title, names in groups]
        return [(title, fields) for title, fields in groups if fields]
