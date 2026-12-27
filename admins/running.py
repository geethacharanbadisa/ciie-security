"""Is everything fine? What the website does by itself and how that goes, in a line each."""

from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from django.utils.text import get_text_list

from attendance.models import Presence
from checkin.models import ScanLog
from home.words import moment
from mailer.models import OutboxEmail
from mailer.selectors import failed_lately, stuck
from mailer.services import current_budget
from ops.selectors import backup_is_late, backups_are_on, last_good_backup, worker, worker_is_there
from ops.switches import not_as_usual
from people.models import Person
from registrations.models import Registration

FINE, NOTE, WRONG = "fine", "note", "wrong"  # a note is something that somebody chose to be so
ICONS = {FINE: "check-circle", NOTE: "info", WRONG: "warning"}


@dataclass(frozen=True)
class Check:
    title: str
    state: str
    says: str
    url: str  # the page that shows more, or where it can be put right

    @property
    def icon(self) -> str:
        return ICONS[self.state]

    @property
    def is_wrong(self) -> bool:
        return self.state == WRONG


def checks() -> list[Check]:
    return [Check("Emails", *_emails(), reverse("admin_emails")), Check("Background work", *_background_work(), reverse("admin_running")),
            Check("Backups", *_backups(), reverse("admin_running")), Check("Switches", *_switches(), reverse("admin_switches"))]


def _emails() -> tuple[str, str]:
    sent, a_day, failed, waiting = current_budget().sent_last_day, settings.MAIL_DAILY_CAP, failed_lately().count(), stuck().count()
    if sent >= a_day:
        return WRONG, f"All {a_day} emails of a day are used. Until some of them are a day old, nobody new can get a code."
    if failed or waiting:
        return WRONG, " and ".join(filter(None, [failed and f"{failed} didn't go out this week", waiting and f"{waiting} wait for too long"])) + "."
    if sent >= a_day - settings.MAIL_CODE_RESERVE:
        return WRONG, f"{sent} of {a_day} emails of a day are used. What is left is kept for codes."
    return FINE, f"{sent} of {a_day} went out in the last 24 hours."


def _background_work() -> tuple[str, str]:
    if worker_is_there():
        return FINE, "Emails and reminders go out by themselves."
    seen = worker()
    since = f"since {moment(seen.seen_at)}" if seen else "yet"
    return WRONG, f"No reminder has gone out by itself {since}: the worker on the server isn't running."


def _backups() -> tuple[str, str]:
    last = last_good_backup()
    says = f"The last good one is from {moment(last.started_at)}." if last else "There is none yet."
    if not backups_are_on():
        return NOTE, f"Switched off on the server. {says}"
    return WRONG if backup_is_late() else FINE, says


def _switches() -> tuple[str, str]:
    off = not_as_usual()
    return (NOTE, f"Not as usual: {get_text_list(off, 'and')}.") if off else (FINE, "Everything is as usual.")


def last_hour() -> list[tuple[str, int]]:
    """What went on in it: [(what, how many)]."""
    since = timezone.now() - timedelta(hours=1)
    return [
        ("New accounts", Person.objects.filter(date_joined__gte=since).count()),
        ("Codes asked for", OutboxEmail.objects.filter(kind=OutboxEmail.Kind.CODE, created_at__gte=since).count()),
        ("New places at events", Registration.objects.filter(created_at__gte=since).count()),
        ("People marked as here", Presence.objects.filter(is_here=True, at__gte=since).count()),
        ("Passes scanned or searched for", ScanLog.objects.filter(created_at__gte=since).count()),
    ]
