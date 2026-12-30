"""Who does what at each event: one row for each job that a person has at an event. Also who may start new events, and who asked
to be faculty."""

from datetime import timedelta

import pghistory
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from .parts import FOLLOWS, PARTS, RUN_EVENT, parts_of

VOLUNTEER_GRACE = timedelta(hours=6)  # how long after the end a volunteer can still correct the attendance


class EventJobQuerySet(models.QuerySet):
    def organisers(self):
        return self.filter(job=EventJob.Job.ORGANISER)

    def volunteers(self):
        return self.filter(job=EventJob.Job.VOLUNTEER)

    def judges(self):
        return self.filter(job=EventJob.Job.JUDGE)

    def mentors(self):
        return self.filter(job=EventJob.Job.MENTOR)

    def faculty(self):
        """The judges and the mentors."""
        return self.filter(job__in=EventJob.FOR_FACULTY)

    def active(self):
        return self.filter(is_active=True)

    def current(self):
        """The jobs that let someone do something now. A volunteer's ends a few hours after the event does, except where
        volunteers have rooms, which they can look at afterwards too."""
        over = Q(job=EventJob.Job.VOLUNTEER, event__ends_at__lt=timezone.now() - VOLUNTEER_GRACE)
        return self.active().exclude(over & ~Q(event__blocks__contains=["rooms"]))


@pghistory.track(pghistory.InsertEvent(), pghistory.UpdateEvent(), pghistory.DeleteEvent())
class EventJob(models.Model):
    """One job of one person at one event. The same person can have other jobs there, and different ones elsewhere.

    access/services.py is the only place that makes, changes or removes these; access/rules.py says what they allow.
    """

    class Job(models.TextChoices):
        ORGANISER = "organiser", "Organiser"
        VOLUNTEER = "volunteer", "Volunteer"
        JUDGE = "judge", "Judge"
        MENTOR = "mentor", "Mentor"

    FOR_FACULTY = (Job.JUDGE, Job.MENTOR)  # jobs that only faculty members have

    event = models.ForeignKey("events.Event", on_delete=models.CASCADE, related_name="jobs")
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="jobs")
    job = models.CharField(max_length=20, choices=Job.choices)
    parts = models.JSONField("switched on", default=list, blank=True, help_text="Names from access/parts.py.")
    is_active = models.BooleanField(default=True, help_text="Off: the row and its history stay, but it allows nothing.")
    extra = models.JSONField(
        "other columns from the upload", default=dict, blank=True, help_text="Columns in the Excel that the portal does not use yet."
    )
    given_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    objects = EventJobQuerySet.as_manager()

    class Meta:
        ordering = ["event", "person__full_name", "job"]
        verbose_name = "job at an event"
        verbose_name_plural = "jobs at events"
        constraints = [models.UniqueConstraint(fields=["event", "person", "job"], name="event_job_unique")]

    def __str__(self):
        return self.person.display_name

    @property
    def parts_on(self) -> list[str]:
        """What is switched on, of the parts this job can have at all."""
        return [name for name in PARTS.get(self.job, {}) if name in self.parts]

    @property
    def labels(self) -> list[str]:
        """What they can do at this event, in words."""
        return [part.label for name, part in parts_of(self.job, self.event).items() if name in self.parts]

    def allows(self, action: str) -> bool:
        if self.job == self.Job.ORGANISER:
            action = FOLLOWS.get(action, action)
            return action == RUN_EVENT or action in self.parts_on
        return action in self.parts_on


@pghistory.track(pghistory.InsertEvent(), pghistory.DeleteEvent())
class EventStarter(models.Model):
    """Someone who may start new events, besides the admins. They become the organiser of each one they start."""

    person = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="starts_events")
    given_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["person__full_name"]
        verbose_name = "person who may start events"
        verbose_name_plural = "people who may start events"

    def __str__(self):
        return self.person.display_name


class FacultyRequestQuerySet(models.QuerySet):
    def waiting(self):
        return self.filter(status=FacultyRequest.Status.PENDING)


@pghistory.track(meta={"db_table": "hackathon_facultyrequestevent"})
class FacultyRequest(models.Model):
    """Somebody who signed up asks to be faculty. They get nothing before an admin says yes, or an organiser of the event that they
    want to judge who has the switch for it."""

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for an admin"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Not approved"

    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="faculty_requests")
    full_name = models.CharField("name", max_length=150)
    employee_id = models.CharField("employee ID", max_length=50)
    department = models.CharField(max_length=150)
    designation = models.CharField(max_length=100)
    phone = models.CharField(max_length=20)
    event = models.ForeignKey("events.Event", null=True, blank=True, on_delete=models.SET_NULL, related_name="faculty_requests",
                              verbose_name="event to judge", help_text="They become a judge there with the yes.")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    note = models.CharField("line to them", max_length=500, blank=True, help_text="It stands in the email with the answer.")
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = FacultyRequestQuerySet.as_manager()

    class Meta:
        db_table = "hackathon_facultyrequest"
        ordering = ["-created_at"]
        verbose_name = "faculty request"
        constraints = [models.UniqueConstraint(fields=["person"], condition=Q(status="pending"), name="one_pending_faculty_request_per_person")]

    def __str__(self):
        return f"{self.full_name} ({self.get_status_display()})"

    @property
    def is_waiting(self) -> bool:
        return self.status == self.Status.PENDING
