"""The boxes for the plan of the day and for news."""

from django import forms

from ops.moments import CLOCK, DAY_AND_TIME, in_words

from .models import News, Point
from .typed import PlanError, as_typed, days_of, read

LONGEST = 240  # minutes that things can be later at once
EXAMPLE = "9:00 AM Registration at the gate\n10:00 AM to 11:00 AM Opening, main hall"


class PlanForm(forms.Form):
    """The whole plan in one box. known: the plan as it was when the page was opened, because somebody else can change it meanwhile."""

    plan = forms.CharField(label="One line for each thing, with its time first", required=False, strip=False, widget=forms.Textarea(attrs={
        "rows": 16, "spellcheck": "false", "autocapitalize": "sentences", "placeholder": EXAMPLE}))
    known = forms.CharField(required=False, strip=False, widget=forms.HiddenInput)

    def __init__(self, data=None, *, event):
        self.days = days_of(event)
        self.now = as_typed(event.plan.all(), self.days)
        super().__init__(data, initial={"plan": self.now, "known": self.now})
        self.fields["plan"].is_needed = True
        if len(self.days) > 1:
            self.fields["plan"].help_text = "A time that is earlier than the one above it is on the next day."

    def clean_plan(self):
        try:
            return read(self.cleaned_data["plan"], self.days, longest=Point._meta.get_field("words").max_length)
        except PlanError as why:
            raise forms.ValidationError(why.sentences) from None

    def clean(self):
        given = super().clean()
        if self._as_lines(given.get("known", "")) != self._as_lines(self.now):
            self.data = self.data.copy()
            self.data["known"] = self.now  # whoever saves once more has seen this
            self.add_error(None, "Somebody else changed the plan while you typed. Look at it in another tab before you save yours over it.")
        return given

    @staticmethod
    def _as_lines(text) -> list[str]:
        """Browsers end the lines of a box in their own way."""
        return text.splitlines()


class LaterForm(forms.Form):
    """Things take longer: from one line of the plan on, everything is later."""

    first = forms.ChoiceField(label="From which one on?")
    minutes = forms.IntegerField(label="How many minutes?", min_value=1, max_value=LONGEST, initial=15)

    def __init__(self, data=None, *, points, several_days):
        super().__init__(data)
        self.points = {str(point.pk): point for point in points}
        form = DAY_AND_TIME if several_days else CLOCK
        self.fields["first"].choices = [(pk, f"{in_words(point.starts_at, form)}: {point.words}") for pk, point in self.points.items()]

    @property
    def first_chosen(self) -> Point:
        return self.points[self.cleaned_data["first"]]


class NewsForm(forms.ModelForm):
    class Meta:
        model = News
        fields = ["words"]
        labels = {"words": "One line for everyone"}
        help_texts = {"words": "For example: Lunch is ready in the canteen. Web addresses can be opened from it."}
        widgets = {"words": forms.TextInput(attrs={"autocomplete": "off"})}

    def clean_words(self):
        return " ".join(self.cleaned_data["words"].split())
