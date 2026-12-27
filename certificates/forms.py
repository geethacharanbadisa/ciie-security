"""The boxes about who signs, and about who gets a certificate."""

from django import forms

from .ink import NoSignature, ink_only

LARGEST_FILE = 15 * 1024 * 1024  # a phone's photo has 3 to 12 MB


class WhoGetsOneForm(forms.Form):
    helpers_too = forms.BooleanField(
        label="Whoever helps gets one too", required=False,
        help_text="Organisers, volunteers, judges and mentors. Theirs says thank you.")


class SignerForm(forms.Form):
    """Someone who signs. signature gives the ink alone, as a PNG."""

    name = forms.CharField(label="Name", max_length=80, required=False)
    role = forms.CharField(label="What they are", max_length=80, required=False, help_text="For example Director, KL-CIIE.")
    signature = forms.FileField(
        label="Their signature", required=False, widget=forms.FileInput(attrs={"accept": "image/png,image/jpeg,image/webp"}),
        help_text="A photo of it on white paper will do. Without one there is a line to sign on. Ask them first.")

    def clean_signature(self) -> bytes | None:
        file = self.cleaned_data["signature"]
        if not file:
            return None
        if file.size > LARGEST_FILE:
            raise forms.ValidationError("This file is too big. Take a new photo, or make it smaller.")
        try:
            return ink_only(file)
        except NoSignature as why:
            raise forms.ValidationError(str(why)) from why

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("name") and (cleaned.get("role") or cleaned.get("signature")):
            self.add_error("name", "Whose is it?")
        return cleaned


Signers = forms.formset_factory(SignerForm, extra=0, min_num=2, max_num=2)
