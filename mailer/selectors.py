"""Looking at the queue: what fits into today, which emails didn't go out, and what they are for."""

from dataclasses import dataclass
from datetime import timedelta
from math import ceil

from django.conf import settings
from django.db.models import Case, Count, F, Q, Value, When
from django.utils import timezone

from ops.models import SiteSettings
from ops.once import once

from .models import OutboxEmail
from .services import FOR_MANY, STUCK_AFTER, Budget, current_budget

Kind, Status = OutboxEmail.Kind, OutboxEmail.Status


@dataclass(frozen=True)
class Outlook:
    """What becomes of letters that are put in the queue now, one for each of many people."""

    count: int
    today: int  # how many of them still go out today
    minutes: int  # how long that takes
    days: int  # how many more days the rest needs
    is_paused: bool  # an admin holds all emails but the codes

    @property
    def says(self) -> str:
        """For whoever is about to send them."""
        if self.is_paused:
            return "An admin has paused emails. They go out once that is over."
        rest = "tomorrow" if self.days == 1 else f"in the next {self.days} days"
        if not self.today:
            return f"The website has sent as many emails as it can today, so they go out {rest}."
        if self.days:
            return f"The website can only send so many a day: {self.today} of them go out today, the rest {rest}."
        return "The emails go out in the next minutes." if self.minutes < 10 else f"The emails go out one after another, for about {self.minutes} minutes."


@once
def budget() -> Budget:
    """For what a page shows about it. Whatever sends an email asks current_budget, which counts anew."""
    return current_budget()


def in_a_day(kind) -> int:
    """How many emails of this kind can go out in a day. All leave some for sign-in codes, and letters to many people leave a few more
    for whoever needs an email now."""
    left_for_one = settings.MAIL_SINGLE_RESERVE if kind in FOR_MANY else 0
    return max(1, settings.MAIL_DAILY_CAP - settings.MAIL_CODE_RESERVE - left_for_one)


def for_many_a_day() -> int:
    """How many letters to many people can go out in a day."""
    return in_a_day(Kind.MESSAGE)


def outlook(count: int, kind=Kind.MESSAGE) -> Outlook:
    """For this many letters of one kind. The ones that wait already go first."""
    waiting, a_day = OutboxEmail.objects.filter(status=Status.QUEUED).exclude(kind=Kind.CODE).count(), in_a_day(kind)
    today = max(0, min(count, a_day - budget().sent_last_day - waiting))
    return Outlook(count, today, minutes=ceil((waiting + today) / settings.MAIL_RATE_PER_MINUTE), days=ceil((count - today) / a_day),
                   is_paused=SiteSettings.load().email_paused)


def emails_to(person, addresses):
    """Every email to them, the newest first. An email with a code only knows the address that it went to."""
    return OutboxEmail.objects.filter(Q(person=person) | Q(to_email__in=addresses)).select_related("event")


def failed_lately():
    """The emails of the last week that didn't go out, as long as no admin left them so. Nobody can do anything about older ones."""
    return OutboxEmail.objects.filter(status=Status.FAILED, left_at=None, created_at__gte=timezone.now() - timedelta(days=7))


def look_up(text):
    """The emails with these words in the address, the subject, the name of the person or the event, each word somewhere."""
    emails = OutboxEmail.objects.all()
    for word in text.split():
        emails = emails.filter(Q(to_email__icontains=word) | Q(subject__icontains=word) | Q(person__full_name__icontains=word)
                               | Q(event__title__icontains=word))
    return emails.select_related("person", "event")


def stuck():
    """The emails that wait longer than they should. Those to many people can take long: they count only when there is room for them
    and still nothing goes out."""
    since = timezone.now() - STUCK_AFTER
    waiting = OutboxEmail.objects.filter(status=Status.QUEUED, created_at__lt=since)
    may_wait = not budget().many or OutboxEmail.objects.filter(status=Status.SENT, sent_at__gte=since).exists()
    return waiting.exclude(kind__in=FOR_MANY) if may_wait else waiting


def used_for() -> list[tuple[str, int]]:
    """What the emails of the last 24 hours were for, and how many each: the sign-in codes, each event, and the rest."""
    what = Case(When(kind=Kind.CODE, then=Value("Sign-in codes")), When(event__isnull=False, then=F("event__title")), default=Value("Everything else"))
    sent = OutboxEmail.objects.filter(status=Status.SENT, sent_at__gte=timezone.now() - timedelta(days=1)).annotate(what=what)
    return list(sent.order_by().values("what").annotate(n=Count("pk")).order_by("-n", "what").values_list("what", "n"))
