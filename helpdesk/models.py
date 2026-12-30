"""When a team needs help: what is wrong, who is on the way, and who gets the calls."""

import pghistory
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from ops.moments import ago


class CallQuerySet(models.QuerySet):
    def open(self):
        """Those that nobody has solved yet: first the ones that nobody is on the way to, the longest wait at the top."""
        return self.filter(solved_at=None).order_by(models.F("taken_at").asc(nulls_first=True), "asked_at", "pk")


class Call(models.Model):
    """A team calls for help, until what is wrong is solved. It has one open call at most."""

    team = models.ForeignKey("teams.Team", on_delete=models.CASCADE, related_name="calls")
    asked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    words = models.CharField("what is wrong", max_length=300)
    asked_at = models.DateTimeField(default=timezone.now)
    taken_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+", verbose_name="who is on the way")
    taken_at = models.DateTimeField(null=True, blank=True)
    solved_at = models.DateTimeField(null=True, blank=True)

    objects = CallQuerySet.as_manager()

    class Meta:
        verbose_name = "call for help"
        verbose_name_plural = "calls for help"
        ordering = ["asked_at", "pk"]
        constraints = [models.UniqueConstraint(fields=["team"], condition=Q(solved_at=None), name="one_open_call_for_each_team")]

    def __str__(self):
        return f"{self.team}: {self.words}"

    @property
    def how_long_ago(self) -> str:
        return ago(self.asked_at)


@pghistory.track()
class HelpRules(models.Model):
    """Who gets the calls of an event, besides its organisers and whoever was picked for them (access/parts.py). An event without a row goes
    by the defaults (selectors.rules_of)."""

    event = models.OneToOneField("events.Event", on_delete=models.CASCADE, related_name="help_rules")
    mentors_too = models.BooleanField("each mentor gets the calls of their own teams", default=True)

    class Meta:
        verbose_name = verbose_name_plural = "rules for calls for help"

    def __str__(self):
        return f"Calls for help at {self.event}"
