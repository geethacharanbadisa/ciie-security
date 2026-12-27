"""The boxes for a message to the people of an event, and for a line in a ready-made letter."""

from django import forms

from .groups import groups_of
from .models import Notice


class NoticeForm(forms.ModelForm):
    to_group = forms.ChoiceField(label="To whom?")

    class Meta:
        model = Notice
        fields = ["to_group", "subject", "text", "by_email"]
        labels = {"text": "Message", "by_email": "Email it to them too"}
        help_texts = {"text": "Web addresses can be opened from it.", "by_email": "Off: it only stands on the event's page, for them alone."}
        widgets = {"text": forms.Textarea(attrs={"rows": 8})}

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        counted = [(group, group.people.count()) for group in groups_of(event)]
        kept = {"everyone", self.instance.to_group}  # they stay in the list while nobody is in them yet
        self.fields["to_group"].choices = [(group.key, f"{group} ({n})") for group, n in counted if n or group.key in kept]


class LineForm(forms.Form):
    note = forms.CharField(label="A line from you", max_length=500, required=False, widget=forms.Textarea(attrs={"rows": 3}),
                           help_text="It stands in the email, apart from the rest.")
