"""Certificates: what an organiser chooses about them for an event, who signs, and the code of each one.

What stands on a certificate is looked up whenever somebody opens it. So a name that is corrected is right from then on, and a
certificate that somebody shouldn't have stops being real.
"""

import pghistory
from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

from registrations.models import PASS_LENGTH, format_pass_code, new_pass_code


@pghistory.track()
class CertificateRules(models.Model):
    """How certificates work at one event. An event without a row goes by the defaults (selectors.rules_of)."""

    event = models.OneToOneField("events.Event", on_delete=models.CASCADE, related_name="certificate_rules")
    helpers_too = models.BooleanField(
        "whoever helps gets one too", default=False, help_text="Organisers, volunteers, judges and mentors. It thanks them for what they did."
    )
    given_at = models.DateTimeField(null=True, blank=True, help_text="Set: people can open theirs once the event is over.")
    given_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        verbose_name = verbose_name_plural = "certificate rules"

    def __str__(self):
        return f"Certificates of {self.event}"


@pghistory.track(exclude=["signature"])
class Signer(models.Model):
    """Someone whose name stands at the bottom of an event's certificates."""

    event = models.ForeignKey("events.Event", on_delete=models.CASCADE, related_name="signers")
    position = models.PositiveSmallIntegerField(default=1)
    name = models.CharField(max_length=80)
    role = models.CharField("what they are", max_length=80, blank=True, help_text="For example Director, KL-CIIE.")
    signature = models.BinaryField(null=True, blank=True, help_text="A small PNG of how they sign, without the paper around it.")

    class Meta:
        ordering = ["event", "position"]
        constraints = [models.UniqueConstraint(fields=["event", "position"], name="one_signer_per_position")]

    def __str__(self):
        return self.name


class Certificate(models.Model):
    """The code of one certificate. It is made when somebody opens the certificate for the first time, and stays the same."""

    class Reason(models.TextChoices):
        CAME = "came", "Took part"
        WON = "won", "Won a prize"
        HELPED = "helped", "Helped"

    event = models.ForeignKey("events.Event", on_delete=models.CASCADE, related_name="certificates")
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="certificates")
    reason = models.CharField(max_length=10, choices=Reason.choices)
    prize = models.CharField(max_length=100, blank=True, help_text="Which one, for someone who won.")
    code = models.CharField(max_length=PASS_LENGTH, unique=True, default=new_pass_code, editable=False)
    made_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["event", "made_at"]
        constraints = [models.UniqueConstraint(fields=["event", "person", "reason", "prize"], name="one_certificate_for_each_thing")]

    def __str__(self):
        return f"{self.person}, {self.event}: {self.prize or self.get_reason_display()}"

    @property
    def code_in_words(self) -> str:
        return format_pass_code(self.code)

    def get_absolute_url(self):
        """The page that says whether it is real."""
        return reverse("certificate_check", args=[self.code_in_words])
