"""The boxes on the hackathon's pages."""

from django import forms

from access.models import EventJob
from events.fields import MomentInput
from judging import rubric
from judging.forms import BaseCriterionFormSet
from judging.models import Criterion, Round
from people.fields import LinesField
from teams.forms import RoomForm, TeamForm
from teams.models import Room, Team

# --- People ------------------------------------------------------------------------------------------


class TeamChoiceForm(forms.Form):
    team = forms.ModelChoiceField(queryset=Team.objects.none(), required=False, empty_label="Not in a team")

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["team"].queryset = Team.objects.filter(event=event)


class FacultyActiveForm(forms.Form):
    is_active = forms.BooleanField(label="Can judge at this event", required=False, initial=True)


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


# --- Teams and rooms -----------------------------------------------------------------------------------


class HackathonTeamForm(TeamForm):
    """The same with what the team makes, on one page."""

    class Meta(TeamForm.Meta):
        fields = ["number", "name", "project_title", "project_description", "category", "room", "mentor", "mentor_name"]
        labels = {**TeamForm.Meta.labels, "number": "Team number"}
        widgets = {"project_description": forms.Textarea(attrs={"rows": 3})}


class HackathonRoomForm(RoomForm):
    class Meta(RoomForm.Meta):
        labels = help_texts = {}


class MoveTeamForm(forms.Form):
    room = forms.ModelChoiceField(queryset=Room.objects.none(), required=False, empty_label="No room")

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["room"].queryset = Room.objects.filter(event=event)


# --- Rounds and their rubric ----------------------------------------------------------------------------


class RoundForm(forms.ModelForm):
    # What says how teams are judged: only for whoever may change the rubric, and only until marks are given.
    RUBRIC = ["focus", "suggested_questions", "total_marks", "weight", "min_total", "key_criterion", "key_min_band", "allow_override",
              "prompts_text"]

    prompts_text = LinesField(label="Comment prompts (one per line)", required=False, rows=2)
    key_min_band = forms.ChoiceField(label="Key criterion at least", required=False)

    class Meta:
        model = Round
        fields = ["name", "position", "opens_at", "closes_at", "release_marks_at", "focus", "suggested_questions",
                  "total_marks", "weight", "min_total", "key_criterion", "key_min_band", "allow_override"]
        widgets = {
            "opens_at": MomentInput,
            "closes_at": MomentInput,
            "release_marks_at": MomentInput,
            "focus": forms.Textarea(attrs={"rows": 2}),
            "suggested_questions": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, event, for_rubric: bool, releases: bool, **kwargs):
        """for_rubric: whoever fills this in may change how teams are judged. releases: they may show teams their marks."""
        super().__init__(*args, **kwargs)
        self.instance.event = event
        self.fields["key_criterion"].queryset = self.instance.criteria.all() if self.instance.pk else Criterion.objects.none()
        self.fields["key_min_band"].choices = [("", "—")] + [(b["name"], b["name"]) for b in rubric.bands(event)]
        self.fields["prompts_text"].initial = rubric.prompts(self.instance)
        self.fields["total_marks"].required = False
        if not for_rubric:
            for name in self.RUBRIC:
                self.fields[name].disabled = True
        if not releases:
            self.fields["release_marks_at"].disabled = True
            self.fields["release_marks_at"].help_text = "Only people who can publish results set this."

    def clean_total_marks(self):
        return self.cleaned_data.get("total_marks") or 100

    def clean(self):
        cleaned = super().clean()
        opens, closes = cleaned.get("opens_at"), cleaned.get("closes_at")
        if opens and closes and closes <= opens:
            self.add_error("closes_at", "Must be after it opens.")
        position = cleaned.get("position")
        if position and Round.objects.filter(event=self.instance.event, position=position).exclude(pk=self.instance.pk).exists():
            self.add_error("position", "Another round already has this number.")
        if cleaned.get("key_criterion") and not cleaned.get("key_min_band"):
            self.add_error("key_min_band", "Choose the band the key criterion must reach.")
        return cleaned

    def save(self, commit=True):
        if not self.fields["prompts_text"].disabled:
            self.instance.comment_prompts = self.cleaned_data["prompts_text"]
        return super().save(commit)


class CriterionForm(forms.ModelForm):
    class Meta:
        model = Criterion
        fields = ["position", "label", "tag", "max_marks", "strong_text", "weak_text", "description"]
        widgets = {"strong_text": forms.Textarea(attrs={"rows": 2}), "weak_text": forms.Textarea(attrs={"rows": 2})}
        labels = {"description": "Guidance"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # An empty extra row must count as unchanged, so the order has no starting value.
        self.fields["position"].required = False
        self.fields["position"].initial = None if not self.instance.pk else self.instance.position

    def clean_position(self):
        return self.cleaned_data.get("position") or 0


CriterionFormSet = forms.inlineformset_factory(
    Round, Criterion, form=CriterionForm, formset=BaseCriterionFormSet, extra=2, can_delete=True,
)


# --- Who judges which team --------------------------------------------------------------------------------


class AllocateForm(forms.Form):
    round = forms.ModelChoiceField(queryset=Round.objects.none(), widget=forms.Select(attrs={"class": "form-select"}))
    faculty = forms.ModelChoiceField(queryset=EventJob.objects.none(), widget=forms.Select(attrs={"class": "form-select"}))
    room = forms.ModelChoiceField(queryset=Room.objects.none(), widget=forms.Select(attrs={"class": "form-select"}))

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["round"].queryset = Round.objects.filter(event=event)
        self.fields["faculty"].queryset = event.jobs.judges().active().select_related("person")
        self.fields["room"].queryset = Room.objects.filter(event=event)


class RandomForm(forms.Form):
    round = forms.ModelChoiceField(queryset=Round.objects.none(), widget=forms.Select(attrs={"class": "form-select"}))
    per_team = forms.IntegerField(label="Faculty per jury", min_value=1, max_value=10, initial=1,
                                  help_text="How many faculty judge each team together.",
                                  widget=forms.NumberInput(attrs={"class": "form-control", "style": "max-width:6rem"}))
    teams_per_jury = forms.IntegerField(label="Teams per jury", min_value=1, max_value=100, required=False,
                                        help_text="Empty: share all teams evenly.",
                                        widget=forms.NumberInput(attrs={"class": "form-control", "style": "max-width:6rem"}))
    every_round = forms.BooleanField(label="Same juries and teams in every round", required=False)
    copy_from = forms.ModelChoiceField(label="Or copy from round", queryset=Round.objects.none(), required=False,
                                       empty_label="No, allocate randomly", widget=forms.Select(attrs={"class": "form-select"}))
    only_unallocated = forms.BooleanField(label="Only teams with no faculty yet in this round", required=False, initial=True)

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["round"].queryset = self.fields["copy_from"].queryset = Round.objects.filter(event=event)
