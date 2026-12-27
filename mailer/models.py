from django.conf import settings
from django.db import models
from django.utils import timezone

TOO_LATE = "Not sent in time"  # how last_error begins for one that came too late


class OutboxEmail(models.Model):
    """Every email that the website sends goes through this queue.

    Codes go first, then what one person waits for and what everyone at an event has to know, and messages and reminders at
    last. The limits of a day always keep room for codes, and some for one person's emails (mailer/services.py).
    """

    class Kind(models.TextChoices):
        CODE = "code", "Sign-in or verification code"
        LOGIN = "login", "Login details (temporary password)"
        CONFIRMATION = "confirmation", "Registration confirmation"
        DOOR_LIST = "door_list", "Door list"
        CHANGE = "change", "Something changed at an event"
        MESSAGE = "message", "Message from the organisers"
        REMINDER = "reminder", "Reminder"
        RESULT = "result", "Results"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        SENDING = "sending", "Sending"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    to_email = models.EmailField()
    subject = models.CharField(max_length=255)
    text_body = models.TextField()
    html_body = models.TextField(blank=True)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.OTHER)
    priority = models.PositiveSmallIntegerField(default=3)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED)
    dedupe_key = models.CharField(max_length=120, null=True, blank=True, unique=True)
    person = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="emails",
    )
    event = models.ForeignKey("events.Event", null=True, blank=True, on_delete=models.SET_NULL, related_name="emails")
    about = models.CharField(
        max_length=40, blank=True, db_default="",
        help_text='In one word, such as "added" or "message-12". The emails of an event with the same word are one letter to many people.',
    )
    no_use_after = models.DateTimeField(null=True, blank=True, help_text="It isn't sent any more after this, such as a reminder of an event that is over.")
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    claimed_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True, db_index=True)
    left_at = models.DateTimeField(null=True, blank=True, help_text="When an admin saw that it didn't go out, and left it so.")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "email"
        verbose_name_plural = "email outbox"
        indexes = [
            models.Index(fields=["status", "priority", "next_attempt_at"], name="outbox_due_idx"),
        ]

    def __str__(self):
        return f"{self.get_kind_display()} to {self.to_email} ({self.status})"

    @property
    def title(self) -> str:
        """Its subject, without the name of the club in front."""
        return self.subject.removeprefix(f"[{settings.CLUB_NAME}] ")

    @property
    def came_too_late(self) -> bool:
        return self.status == self.Status.FAILED and self.last_error.startswith(TOO_LATE)
