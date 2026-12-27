"""How an event was, in the words of the people who were there."""

from django.db import models
from django.db.models import Q
from django.utils import timezone


class Feedback(models.Model):
    """What somebody says about an event where they were. Its organisers read it without the name."""

    class Stars(models.IntegerChoices):
        ONE = 1, "Not good"
        TWO = 2, "So-so"
        THREE = 3, "Okay"
        FOUR = 4, "Good"
        FIVE = 5, "Very good"

    registration = models.OneToOneField("registrations.Registration", on_delete=models.CASCADE, related_name="feedback")
    stars = models.PositiveSmallIntegerField("how was it?", choices=Stars.choices)
    liked = models.TextField("what did you like?", max_length=500, blank=True)
    better = models.TextField("what should be better next time?", max_length=500, blank=True)
    at = models.DateTimeField(default=timezone.now, help_text="When they said it, or changed it last.")

    class Meta:
        verbose_name_plural = "feedback"
        constraints = [models.CheckConstraint(condition=Q(stars__range=(1, 5)), name="one_to_five_stars")]

    def __str__(self):
        return f"{self.registration.event}: {self.get_stars_display()}"
