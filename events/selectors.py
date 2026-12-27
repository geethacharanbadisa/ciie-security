"""Looking things up about events."""

from dataclasses import dataclass

from django.db.models import Count, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone
from django.utils.formats import date_format

from people.models import Person
from registrations.models import Registration
from teams.selectors import rules_of

from .models import Event


def _how_many(rows) -> Coalesce:
    """How many of these rows each event has. A small query of its own, because joining two lists to an event pairs up
    all their rows."""
    return Coalesce(Subquery(rows.filter(event=OuterRef("pk")).order_by().values("event").annotate(n=Count("pk")).values("n")), 0)


def with_counts(events):
    """These events, each with .registered (how many people have a place) and .came (how many of them were there)."""
    have_a_place = Registration.objects.with_a_place()
    return events.annotate(registered=_how_many(have_a_place), came=_how_many(have_a_place.who_came()))


def places(event):
    """Everyone who has a place at the event."""
    return event.registrations.with_a_place()


def everyone_to_tell(event, by=None):
    """Everyone who has a place or a job at the event and can get an email, except whoever does the telling."""
    here = Q(pk__in=places(event).values("person")) | Q(pk__in=event.jobs.active().values("person"))
    people = Person.objects.filter(here, is_active=True).exclude(email=None)
    return people.exclude(pk=by.pk) if by else people


@dataclass
class Answer:
    """What one page of a new event says, to look at once more before anyone else sees it."""

    title: str
    page: str  # the name of the page's address, to change it there
    lines: list[str]
    warning: str = ""


def answers_of(event) -> list[Answer]:
    now = timezone.now()
    return [
        Answer("What", "event_what", [event.title, event.kind.name, event.summary]),
        Answer("When and where", "event_when", [event.when, event.venue],
               "That is in the past." if event.starts_at < now else "" if event.venue else "No place yet. You can add it later too."),
        Answer("Who can come", "event_who", _who_can_come(event),
               "Sign-up is over by then, so nobody can sign up." if event.registration_enabled and event.registration_closes < now else ""),
    ]


def _who_can_come(event) -> list[str]:
    what, meaning = event.in_words(event.entry)
    lines = [what]
    if event.entry == Event.Entry.SIGN_UP:
        opens = _day_and_time(event.registration_opens_at) if event.registration_opens_at else "right away"
        closes = _day_and_time(event.registration_closes_at) if event.registration_closes_at else "when the event is over"
        lines += [f"Sign-up opens: {opens}", f"Sign-up closes: {closes}"]
    elif event.is_walk_in:
        lines.append(meaning)
    if event.has("teams"):
        lines.append(f"In teams of {rules_of(event).size}")
    return lines


def _day_and_time(moment) -> str:
    return date_format(timezone.localtime(moment), "D j M Y, g:i A")
