"""The boxes on the pages that make and change an event. Each page asks one thing. events/services.py saves the answers."""

from django import forms
from django.db.models import Q

from mailer.selectors import outlook
from people.fields import LinesField

from .blocks import BLOCKS
from .fields import MomentInput, with_a_line
from .models import Event, EventKind, Question


class KindField(forms.ModelChoiceField):
    """The kinds of event to pick from, each with its one line."""

    widget = forms.RadioSelect

    def label_from_instance(self, kind):
        return with_a_line(kind.name, kind.summary)


class WhatForm(forms.ModelForm):
    """What is it? The longer text, and the short link of a draft, come once the event is there."""

    class Meta:
        model = Event
        fields = ["title", "kind", "summary", "description", "slug"]
        field_classes = {"kind": KindField}
        widgets = {"kind": forms.RadioSelect, "description": forms.Textarea(attrs={"rows": 6})}
        labels = {"title": "Name of the event", "kind": "Kind of event", "summary": "One short line", "description": "More about it"}
        help_texts = {
            "kind": "", "summary": "It stands under the name in the list of events.",
            "description": "What people will do there, what to bring, and who to ask.",
            "slug": "The end of the event's own address. It can't change once the event is on the website.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        event = self.instance
        if event.pk is None:
            del self.fields["description"], self.fields["slug"]
        elif event.status != Event.Status.DRAFT:
            del self.fields["kind"], self.fields["slug"]
        if "kind" in self.fields:
            its_own = [event.kind.pk] if event.pk else []
            self.fields["kind"].queryset = EventKind.objects.filter(Q(is_offered=True) | Q(pk__in=its_own))


class WhenForm(forms.ModelForm):
    """When and where? The end fills in by itself for a kind of event that usually takes the same time."""

    class Meta:
        model = Event
        fields = ["starts_at", "ends_at", "venue"]
        labels = {"starts_at": "Starts", "ends_at": "Ends", "venue": "Place"}
        help_texts = {"venue": "Leave it empty if you don't know it yet."}
        widgets = {"starts_at": MomentInput, "ends_at": MomentInput}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if hours := self.instance.kind.hours:
            self.fields["ends_at"].widget.attrs.update({"data-hours-after": "id_starts_at", "data-hours": hours})

    def clean(self):
        starts, ends = self.cleaned_data.get("starts_at"), self.cleaned_data.get("ends_at")
        if starts and ends and ends <= starts:
            self.add_error("ends_at", "The event must end after it starts.")
        return self.cleaned_data


class AgainForm(WhenForm):
    """What is new about an event that is set up like another one (like). It ends by itself after as many hours as that one."""

    class Meta(WhenForm.Meta):
        fields = ["title", "starts_at", "ends_at", "venue"]
        labels = WhenForm.Meta.labels | {"title": "Name of the event"}

    def __init__(self, *args, like, **kwargs):
        super().__init__(*args, instance=Event(kind=like.kind, title=like.title, venue=like.venue), **kwargs)
        hours = (like.ends_at - like.starts_at).total_seconds() / 3600
        self.fields["ends_at"].widget.attrs.update({"data-hours-after": "id_starts_at", "data-hours": f"{hours:g}"})


class WhoForm(forms.ModelForm):
    """Who can come? An event that can have only one way in has no boxes here."""

    entry = forms.TypedChoiceField(label="Who gets a place?", widget=forms.RadioSelect, coerce=Event.Entry)

    class Meta:
        model = Event
        fields = ["entry", "registration_opens_at", "registration_closes_at"]
        widgets = {"registration_opens_at": MomentInput, "registration_closes_at": MomentInput}
        labels = {"registration_opens_at": "Sign-up opens", "registration_closes_at": "Sign-up closes"}
        help_texts = {"registration_opens_at": "Empty: as soon as the event is on the website.",
                      "registration_closes_at": "Empty: when the event is over."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        event = self.instance
        self.fields["entry"].choices = [(entry, with_a_line(*event.in_words(entry))) for entry in event.entries]
        self.initial["entry"] = event.entry
        if len(event.entries) == 1:
            self.fields.clear()
        elif not event.has("signup"):
            del self.fields["registration_opens_at"], self.fields["registration_closes_at"]

    def clean(self):
        answers = self.cleaned_data
        if answers.get("entry") != Event.Entry.SIGN_UP:
            return answers
        opens, closes = answers.get("registration_opens_at"), answers.get("registration_closes_at")
        if opens and closes and closes <= opens:
            self.add_error("registration_closes_at", "Sign-up must close after it opens.")
        if opens and opens >= self.instance.ends_at:
            self.add_error("registration_opens_at", "Sign-up must open before the event is over.")
        return answers


class SendBackForm(forms.Form):
    note = forms.CharField(label="What has to change first?", max_length=500, widget=forms.Textarea(attrs={"rows": 3}))


class TellForm(forms.Form):
    """Everyone at the event can hear about a change by email, with a line from the organisers. people: how many they are."""

    only_if = "Only when the day, the time or the place is another one."

    email = forms.BooleanField(required=False, initial=True)
    note = forms.CharField(label="Anything to add?", max_length=500, required=False, widget=forms.Textarea(attrs={"rows": 3}),
                           help_text="For example why. It stands in the email.")

    def __init__(self, *args, people: int, **kwargs):
        super().__init__(*args, **kwargs)
        switch = self.fields["email"]
        switch.label = f"Email the {people} people who have a place or help" if people > 1 else "Email the one person who has a place or helps"
        switch.help_text = f"{self.only_if} {outlook(people).says}".strip()
        if not people:
            self.fields.clear()


class CancelForm(TellForm):
    only_if = ""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "note" in self.fields:
            self.fields["note"].help_text = "For example why, or when it takes place instead."


class BlocksForm(forms.Form):
    """A switch for each thing that an event can have. on: the ones to show switched on."""

    kl_only = forms.BooleanField(label="KL students only", help_text="Off: people from other colleges can sign up too.", required=False)

    def __init__(self, *args, on, **kwargs):
        super().__init__(*args, **kwargs)
        for name, block in BLOCKS.items():
            help_text = block.help if block.ready else f"{block.help} Coming soon."
            self.fields[name] = forms.BooleanField(label=block.label, help_text=help_text, initial=name in on, required=False)

    def switches(self) -> list:
        return [self[name] for name in BLOCKS]

    @property
    def names(self) -> list[str]:
        return [name for name in BLOCKS if self.cleaned_data[name]]


class KindForm(BlocksForm, forms.ModelForm):
    """A kind of event: its name, and what a new event of this kind starts with."""

    hours = forms.IntegerField(
        label="How many hours does it usually take?", min_value=1, max_value=99, required=False,
        help_text="Then the end of a new event fills in by itself. Leave it empty when every event is different.")
    is_offered = forms.BooleanField(label="Offer it for new events", help_text="Off: nobody can pick it any more. Its events stay.", required=False)

    class Meta:
        model = EventKind
        fields = ["name", "summary", "hours", "kl_only", "is_offered"]
        labels = {"name": "Name", "summary": "One short line"}
        help_texts = {"summary": "It stands under the name when someone makes a new event."}


class QuestionForm(forms.ModelForm):
    options = LinesField(label="The answers to pick from", required=False, rows=5, help_text="One on each line.")

    class Meta:
        model = Question
        fields = ["label", "kind", "options", "help_text", "required", "is_hidden"]
        labels = {"label": "The question", "kind": "What kind of answer?", "help_text": "A hint under it", "required": "Everyone has to answer it",
                  "is_hidden": "Hide it"}
        help_texts = {"is_hidden": "Nobody is asked any more. The answers so far stay in the Excel files."}
        widgets = {"kind": forms.RadioSelect}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            del self.fields["is_hidden"]

    def clean_options(self) -> list[str]:
        return self.cleaned_data["options"] if self.cleaned_data.get("kind") in Question.CHOICE_KINDS else []
