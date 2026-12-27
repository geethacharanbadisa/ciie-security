from django import forms
from django.conf import settings

from .models import SiteSettings
from .switches import switches


class SwitchesForm(forms.ModelForm):
    """The switches of the website, a line for the top of every page, and the name on the emails."""

    class Meta:
        model = SiteSettings
        fields = ["banner_text", "sender_name"]
        labels = {"banner_text": "A line at the top of every page", "sender_name": "The name on our emails"}
        widgets = {"banner_text": forms.Textarea(attrs={"rows": 2})}  # a phone shows only half a sentence in one line
        help_texts = {"banner_text": "Everyone sees it, also people who aren't signed in. Empty: no line.",
                      "sender_name": f"What people see as the sender. Empty: {settings.CLUB_NAME}."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for switch in switches():
            self.fields[switch.field] = forms.BooleanField(
                label=switch.name, help_text=switch.line, required=False, initial=switch.is_on(self.instance))
        self.order_fields([switch.field for switch in switches()])

    def clean_banner_text(self):
        return " ".join(self.cleaned_data["banner_text"].split())

    def save(self, commit=True):
        for switch in switches():
            switch.turn(self.instance, on=self.cleaned_data[switch.field])
        return super().save(commit)
