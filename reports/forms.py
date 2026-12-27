"""The boxes for what the organisers write in the report: who is in charge, and what the event was about. Each of them can be sent
empty, because a report is written bit by bit."""

from django import forms

from .models import Report


class NamesForm(forms.ModelForm):
    """Whoever was in charge the last time stands there already, for an event where the website doesn't know."""

    class Meta:
        model = Report
        fields = ["unit", "faculty_name", "faculty_id", "student_name", "student_id"]
        labels = {"unit": "Club or department", "faculty_name": "Faculty in charge", "faculty_id": "Their employee ID",
                  "student_name": "Student lead", "student_id": "Their KL ID"}

    def __init__(self, *args, before: Report | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.is_needed = True
        if before and not self.instance.faculty_name:
            self.initial.update(faculty_name=before.faculty_name, faculty_id=before.faculty_id)


class WordsForm(forms.ModelForm):
    class Meta:
        model = Report
        fields = ["objective", "guests", "happened", "outcome"]
        labels = {"objective": "What was it for?", "guests": "Who spoke, or came as a guest?", "happened": "What happened?",
                  "outcome": "What did people take away?"}
        help_texts = {"objective": "One or two sentences.", "guests": "With what they do, such as Rohit Varma, engineer at a bank.",
                      "happened": "From the start to the end, in your own words.", "outcome": "What they can do now, or what came out of it."}
        widgets = {"objective": forms.Textarea(attrs={"rows": 3}), "happened": forms.Textarea(attrs={"rows": 8}),
                   "outcome": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("objective", "happened", "outcome"):  # there isn't always a guest
            self.fields[name].is_needed = True
