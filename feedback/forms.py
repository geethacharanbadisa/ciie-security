"""The three questions for everyone who was there. Only the first one needs an answer."""

from django import forms

from .models import Feedback


class FeedbackForm(forms.ModelForm):
    stars = forms.TypedChoiceField(label="How many stars?", choices=Feedback.Stars.choices, coerce=int, widget=forms.RadioSelect,
                                   error_messages={"required": "Tap one to five stars."})

    class Meta:
        model = Feedback
        fields = ["stars", "liked", "better"]
        labels = {"liked": "What did you like?", "better": "What should be better next time?"}
        widgets = {name: forms.Textarea(attrs={"rows": 3}) for name in ("liked", "better")}
