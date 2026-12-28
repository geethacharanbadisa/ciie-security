from django import forms


class CallForm(forms.Form):
    words = forms.CharField(
        label="What is wrong?", max_length=300, widget=forms.Textarea(attrs={"rows": 3}), help_text="For example: our plug has no power.")
