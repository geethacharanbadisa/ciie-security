"""What everyone can read about the day of an event: its plan, and news."""

import pghistory
from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from ops.moments import in_words, nearby


@pghistory.track(pghistory.InsertEvent(), pghistory.UpdateEvent(), pghistory.DeleteEvent())
class Point(models.Model):
    """One line of the plan: what happens, and when. Without an end it goes on until the next one begins (selectors.py)."""

    event = models.ForeignKey("events.Event", on_delete=models.CASCADE, related_name="plan")
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(null=True, blank=True)
    words = models.CharField("what", max_length=150)

    class Meta:
        verbose_name = "line of the plan"
        verbose_name_plural = "plan of the day"
        ordering = ["starts_at", "id"]
        constraints = [models.CheckConstraint(condition=Q(ends_at=None) | Q(ends_at__gt=F("starts_at")), name="point_ends_after_it_starts")]

    def __str__(self):
        return f"{self.words}, {in_words(self.starts_at)}"


@pghistory.track(pghistory.InsertEvent(), pghistory.UpdateEvent(), pghistory.DeleteEvent())
class News(models.Model):
    """A line for everyone, at the top of the event's page as soon as it is written. Nobody gets an email about it."""

    event = models.ForeignKey("events.Event", on_delete=models.CASCADE, related_name="news")
    words = models.CharField(max_length=200)
    written_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    written_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = verbose_name_plural = "news"
        ordering = ["-written_at", "-id"]

    def __str__(self):
        return self.words

    @property
    def when(self) -> str:
        return nearby(self.written_at)
