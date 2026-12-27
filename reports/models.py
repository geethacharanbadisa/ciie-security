"""The report about an event for the college: what its organisers write. Everything else in it is known to the website."""

import pghistory
from django.conf import settings
from django.db import models


@pghistory.track()
class Report(models.Model):
    """What organisers write in the report of one event. Before they do, selectors.report_of fills in what it can."""

    event = models.OneToOneField("events.Event", on_delete=models.CASCADE, related_name="report")
    unit = models.CharField("club or department", max_length=120, blank=True)
    faculty_name = models.CharField("faculty in charge", max_length=150, blank=True)
    faculty_id = models.CharField("employee ID", max_length=50, blank=True)
    student_name = models.CharField("student lead", max_length=150, blank=True)
    student_id = models.CharField("KL ID", max_length=50, blank=True)
    guests = models.CharField("speakers and guests", max_length=300, blank=True)
    objective = models.TextField("what was it for?", max_length=2000, blank=True)
    happened = models.TextField("what happened?", max_length=5000, blank=True)
    outcome = models.TextField("what did people take away?", max_length=2000, blank=True)
    handed_in_at = models.DateTimeField(null=True, blank=True)
    handed_in_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    def __str__(self):
        return f"Report of {self.event}"
