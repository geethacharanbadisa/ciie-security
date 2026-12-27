"""Looking at the queue: what fits into today, which emails didn't go out, and what they are for."""

from dataclasses import dataclass
from datetime import timedelta
from math import ceil

from django.conf import settings
from django.db.models import Case, Count, F, Value, When
from django.utils import timezone

from ops.models import SiteSettings

from .models import OutboxEmail
from .services import FOR_MANY, STUCK_AFTER, current_budget

Kind, Status = OutboxEmail.Kind, OutboxEmail.Status


@dataclass(frozen=True)
class Outlook:
    """What becomes of letters to many people that are put in the queue now."""

    today: int  # how many of them still go out today
    minutes: int  # how long that takes
    is_paused: bool  # an admin holds all emails but the codes


def outlook(count: int) -> Outlook:
    """For this many letters. The ones that wait already go first."""
    waiting = OutboxEmail.objects.filter(status=Status.QUEUED).exclude(kind=Kind.CODE).count()
    room = settings.MAIL_DAILY_CAP - settings.MAIL_CODE_RESERVE - settings.MAIL_SINGLE_RESERVE - current_budget().sent_last_day - waiting
    today = max(0, min(count, room))
    return Outlook(today, ceil((waiting + today) / settings.MAIL_RATE_PER_MINUTE), SiteSettings.load().email_paused)


def failed_lately():
    """The emails of the last week that didn't go out. Nobody can do anything about older ones."""
    return OutboxEmail.objects.filter(status=Status.FAILED, created_at__gte=timezone.now() - timedelta(days=7))


def stuck():
    """The emails that wait longer than they should. Those to many people can take long: they count only when there is room for them
    and still nothing goes out."""
    since = timezone.now() - STUCK_AFTER
    waiting = OutboxEmail.objects.filter(status=Status.QUEUED, created_at__lt=since)
    may_wait = not current_budget().many or OutboxEmail.objects.filter(status=Status.SENT, sent_at__gte=since).exists()
    return waiting.exclude(kind__in=FOR_MANY) if may_wait else waiting


def used_for() -> list[tuple[str, int]]:
    """What the emails of the last 24 hours were for, and how many each: the sign-in codes, each event, and the rest."""
    what = Case(When(kind=Kind.CODE, then=Value("Sign-in codes")), When(event__isnull=False, then=F("event__title")), default=Value("Everything else"))
    sent = OutboxEmail.objects.filter(status=Status.SENT, sent_at__gte=timezone.now() - timedelta(days=1)).annotate(what=what)
    return list(sent.order_by().values("what").annotate(n=Count("pk")).order_by("-n", "what").values_list("what", "n"))
