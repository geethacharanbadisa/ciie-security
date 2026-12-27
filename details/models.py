"""What an event wants to know about the people in it: the fields it asks for, and what was filled in at this event alone. What
stands on somebody's account (their name, email, KL ID and so on) stays there, and only the field for it is here."""

from django.conf import settings
from django.db import models


class FieldDefinition(models.Model):
    """One thing to know about everyone who takes part, or about every faculty member. Built-in fields are on the account."""

    class AppliesTo(models.TextChoices):
        STUDENT = "student", "Students"
        FACULTY = "faculty", "Faculty"

    class Kind(models.TextChoices):
        TEXT = "text", "Short text"
        LONG_TEXT = "long_text", "Long text"
        NUMBER = "number", "Number"
        EMAIL = "email", "Email"
        PHONE = "phone", "Phone"
        DATE = "date", "Date"
        YES_NO = "yes_no", "Yes or no"
        CHOICE = "choice", "One choice"

    event = models.ForeignKey("events.Event", on_delete=models.CASCADE, related_name="detail_fields")
    applies_to = models.CharField(max_length=20, choices=AppliesTo.choices)
    key = models.SlugField(max_length=50, help_text="Permanent ID, used in exports.")
    label = models.CharField(max_length=150)
    kind = models.CharField("type", max_length=20, choices=Kind.choices, default=Kind.TEXT)
    required = models.BooleanField(default=False)
    position = models.PositiveSmallIntegerField("order", default=0)
    choices = models.JSONField(default=list, blank=True, help_text="For one-choice fields.")
    builtin = models.CharField(
        max_length=30, blank=True, help_text="Set for the built-in fields stored on the person (name, email, ...)."
    )

    class Meta:
        db_table = "hackathon_fielddefinition"
        ordering = ["applies_to", "position", "id"]
        constraints = [models.UniqueConstraint(fields=["event", "applies_to", "key"], name="detail_field_key_unique")]

    def __str__(self):
        return self.label

    @property
    def always_required(self) -> bool:
        return self.builtin in ("name", "email")


class PersonDetails(models.Model):
    """What was filled in about one person, in the fields that an event added."""

    event = models.ForeignKey("events.Event", on_delete=models.CASCADE, related_name="person_details")
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="event_details")
    values = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "hackathon_persondetails"
        verbose_name_plural = "person details"
        constraints = [models.UniqueConstraint(fields=["event", "person"], name="person_details_unique")]

    def __str__(self):
        return f"{self.person} at {self.event}"
