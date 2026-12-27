"""Whether the faculty of a hackathon are here.

Who organises, helps, judges and mentors is in access.EventJob. The teams are in teams/models.py, and the judging in
judging/models.py.
"""

import pghistory
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


@pghistory.track()
class Attendance(models.Model):
    """One attendance mark for a team or a faculty member in a round. Undone marks stay, with who and why."""

    round = models.ForeignKey("judging.Round", on_delete=models.CASCADE, related_name="attendance")
    team = models.ForeignKey("teams.Team", null=True, blank=True, on_delete=models.CASCADE, related_name="attendance")
    faculty = models.ForeignKey("access.EventJob", null=True, blank=True, on_delete=models.CASCADE, related_name="attendance")
    present = models.BooleanField()
    members_present = models.JSONField(default=list, blank=True, help_text="Registration IDs of members ticked present.")
    marked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    marked_at = models.DateTimeField(default=timezone.now)
    undone_at = models.DateTimeField(null=True, blank=True)
    undone_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    undo_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-marked_at"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(team__isnull=False) & Q(faculty__isnull=True)) | (Q(team__isnull=True) & Q(faculty__isnull=False)),
                name="attendance_team_or_faculty",
            ),
            models.UniqueConstraint(fields=["round", "team"], condition=Q(undone_at__isnull=True, team__isnull=False), name="one_live_team_attendance"),
            models.UniqueConstraint(fields=["round", "faculty"], condition=Q(undone_at__isnull=True, faculty__isnull=False), name="one_live_faculty_attendance"),
        ]
