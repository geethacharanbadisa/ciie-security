"""What the organisers of an event write to its people, and which emails it sends by itself.

The emails themselves are in the queue of the mailer app, each with its event and what it is about.
"""

import pghistory
from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

WITH_DELETED = (pghistory.InsertEvent(), pghistory.UpdateEvent(), pghistory.DeleteEvent())


class NoticeQuerySet(models.QuerySet):
    def drafts(self):
        return self.filter(sent_at=None).order_by("-written_at")

    def sent(self):
        """The newest first."""
        return self.filter(sent_at__isnull=False).order_by("-sent_at")


@pghistory.track(*WITH_DELETED)
class Notice(models.Model):
    """A message to some of the people of an event. Until it is sent only the organisers see it. From then on it stands on the
    event's page for these people, and it doesn't change any more: they may have it in an email too."""

    event = models.ForeignKey("events.Event", on_delete=models.CASCADE, related_name="notices")
    to_group = models.CharField("to whom", max_length=40, help_text="The key of one of the event's groups (groups.py).")
    subject = models.CharField(max_length=100)
    text = models.TextField("message", max_length=2000)
    by_email = models.BooleanField("email it to them too", default=True)
    written_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    written_at = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True, blank=True)

    objects = NoticeQuerySet.as_manager()

    class Meta:
        verbose_name = "message"

    def __str__(self):
        return self.subject

    @property
    def about(self) -> str:
        """What its emails are about, in the queue."""
        return f"message-{self.pk}"

    def get_absolute_url(self):
        """Its page for the organisers."""
        return reverse("event_message", args=[self.event.slug, self.pk])


@pghistory.track()
class EmailRules(models.Model):
    """Which emails an event sends by itself (clock.py). An event without a row goes by the defaults (selectors.rules_of)."""

    event = models.OneToOneField("events.Event", on_delete=models.CASCADE, related_name="email_rules")
    day_before = models.BooleanField("a reminder the day before", default=True)
    last_moment = models.BooleanField("a reminder before the last moment for ideas", default=True)
    morning_after = models.BooleanField("how it was, the morning after", default=True)

    class Meta:
        verbose_name = verbose_name_plural = "email rules"

    def __str__(self):
        return f"Emails of {self.event}"
