from django import forms

from access.models import EventJob
from events.fields import MomentInput
from judging.models import Round
from teams.models import Room


class UploadForm(forms.Form):
    file = forms.FileField(
        label="Excel file (.xlsx)",
        widget=forms.ClearableFileInput(attrs={"class": "form-control", "accept": ".xlsx"}),
    )

    def clean_file(self):
        f = self.cleaned_data["file"]
        if not f.name.lower().endswith(".xlsx"):
            raise forms.ValidationError("Upload an .xlsx file (Excel). Save older .xls or .csv files as .xlsx first.")
        if f.size > 5 * 1024 * 1024:
            raise forms.ValidationError("The file is over 5 MB.")
        return f


class CredentialsForm(forms.Form):
    which = forms.ChoiceField(
        choices=[("new", "Only people who have no password yet"), ("all", "Everyone (old passwords stop working)")],
        widget=forms.RadioSelect,
        initial="new",
    )
    expires_at = forms.DateTimeField(
        label="Temporary passwords stop working at",
        widget=MomentInput(attrs={"class": "form-control"}),
    )


class AllocateForm(forms.Form):
    round = forms.ModelChoiceField(queryset=Round.objects.none(), widget=forms.Select(attrs={"class": "form-select"}))
    faculty = forms.ModelChoiceField(queryset=EventJob.objects.none(), widget=forms.Select(attrs={"class": "form-select"}))
    room = forms.ModelChoiceField(queryset=Room.objects.none(), widget=forms.Select(attrs={"class": "form-select"}))

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["round"].queryset = Round.objects.filter(event=event)
        self.fields["faculty"].queryset = event.jobs.judges().active().select_related("person")
        self.fields["room"].queryset = Room.objects.filter(event=event)


class MoveTeamForm(forms.Form):
    room = forms.ModelChoiceField(queryset=Room.objects.none(), required=False, empty_label="No room")

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["room"].queryset = Room.objects.filter(event=event)
