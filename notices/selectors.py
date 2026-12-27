"""Looking things up about the emails of an event: which letters somebody still waits for, what went out, and who reads which message."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db.models import Count, Max, Q
from django.utils import timezone

from events.models import Event
from mailer.models import OutboxEmail
from mailer.services import FOR_MANY, SECRET_KINDS

from .groups import groups_of
from .letter import Letter
from .letters import BY_THEMSELVES, LETTERS
from .models import EmailRules, Notice

Status = OutboxEmail.Status
NEW_FOR = timedelta(days=14)  # so long My events names the newest message
# What the emails that other modules send are about, for the organisers. The part before the first dash counts.
OTHERS = {"signed": "You're registered", "invite": "How to sign in", "login": "Login details", "changed": "Another day, time or place",
          "cancelled": "The event is cancelled", "back": "It takes place after all"}


def rules_of(event) -> EmailRules:
    """Which emails the event sends by itself. A hackathon sends none until its organisers want them: it has too many people for
    the emails of a day."""
    is_on = not event.is_hackathon
    return getattr(event, "email_rules", None) or EmailRules(event=event, day_before=is_on, last_moment=is_on, morning_after=is_on)


# --- Ready-made letters -----------------------------------------------------------------------------


@dataclass
class Waiting:
    """A ready-made letter that somebody still has to get."""

    letter: Letter
    n: int  # how many people

    @property
    def says(self) -> str:
        return self.letter.says(self.n)


def who_waits(event, key) -> Waiting | None:
    letter = LETTERS[key](event)
    n = len(letter.still_to_go())
    return Waiting(letter, n) if n else None


def to_send(event) -> list[Waiting]:
    """The one for the day before isn't among them: it is a reminder for everyone, and goes out by itself."""
    return [waiting for key in LETTERS if key != "before" and (waiting := who_waits(event, key))]


@dataclass
class ByItself:
    """One of the letters that go out by themselves."""

    letter: Letter
    is_on: bool
    at: datetime  # when it goes out

    @property
    def is_to_come(self) -> bool:
        return timezone.now() < self.at


def by_themselves(event) -> list[ByItself]:
    """The ones that this event still sends, or is sending now, if they are switched on."""
    rules, found = rules_of(event), []
    for letter in [kind(event) for kind in BY_THEMSELVES] if event.status != Event.Status.CANCELLED else []:
        if letter.fits():
            starts, ends = letter.goes_out()
            if timezone.now() < ends:
                found.append(ByItself(letter, getattr(rules, letter.rule), starts))
    return found


# --- What went out ----------------------------------------------------------------------------------


@dataclass
class WentOut:
    """One letter, to one person or to many, and what became of its emails."""

    about: str  # as in the queue
    name: str
    at: datetime  # when the last of them was written
    message: Notice | None = None  # if it is one: without any emails it only stands on the event's page
    sent: int = 0
    waiting: int = 0
    failed: int = 0
    taken_back: int = 0
    can_stop: int = 0  # so many of those that wait can be taken back
    can_try_again: int = 0  # and so many of those that failed can go out after all


def _name_of(about) -> str:
    """What the emails about this are called on a page, when it isn't a message."""
    word = about.split("-")[0]
    return LETTERS[about].name if about in LETTERS else OTHERS.get(word, "A message that was deleted" if word == "message" else "Other emails")


def went_out(event) -> list[WentOut]:
    """The letters and the messages of an event, the newest first."""
    now, is_waiting, has_failed = timezone.now(), Q(status=Status.QUEUED), Q(status=Status.FAILED)
    counted = event.emails.exclude(about="").order_by().values("about").annotate(
        at=Max("created_at"), sent=Count("pk", filter=Q(status=Status.SENT)), waiting=Count("pk", filter=is_waiting | Q(status=Status.SENDING)),
        failed=Count("pk", filter=has_failed), taken_back=Count("pk", filter=Q(status=Status.CANCELLED)),
        can_stop=Count("pk", filter=is_waiting & Q(kind__in=FOR_MANY)),
        can_try_again=Count("pk", filter=has_failed & ~Q(kind__in=SECRET_KINDS) & (Q(no_use_after=None) | Q(no_use_after__gte=now))))
    found = {row["about"]: WentOut(name=_name_of(row["about"]), **row) for row in counted}
    for message in event.notices.sent():
        letter = found.setdefault(message.about, WentOut(message.about, "", message.sent_at))
        letter.name, letter.message = message.subject, message
    return sorted(found.values(), key=lambda letter: letter.at, reverse=True)


def one_that_went_out(event, about) -> WentOut | None:
    return next((letter for letter in went_out(event) if letter.about == about), None)


# --- Messages, as the people of the event read them -------------------------------------------------


def messages_for(event, person) -> list[Notice]:
    """The messages of the organisers that this person finds on the event's page, the newest first."""
    sent = list(event.notices.sent().select_related("written_by")) if person.is_authenticated and event.status != Event.Status.DRAFT else []
    if not sent:
        return []
    asked = {notice.to_group for notice in sent}
    theirs = {group.key for group in groups_of(event) if group.key in asked and group.people.filter(pk=person.pk).exists()}
    return [notice for notice in sent if notice.to_group in theirs]


def newest_for(person, events) -> dict[int, Notice]:
    """{an event: the newest message there for this person}, for those of these events that have a new one."""
    by_number, since, found = {event.pk: event for event in events}, timezone.now() - NEW_FOR, {}
    for pk in Notice.objects.filter(event__in=by_number, sent_at__gte=since).values_list("event", flat=True).distinct():
        messages = messages_for(by_number[pk], person)
        if messages and messages[0].sent_at >= since:
            found[pk] = messages[0]
    return found
