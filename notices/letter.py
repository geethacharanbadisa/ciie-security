"""What every ready-made letter can do. before.py and after.py say who gets each one and what stands in it, letters.py lists them all.

Each one is about something that the website knows, such as a question that somebody hasn't answered yet. An organiser presses a button
and can add a line of their own, and three of them go out by themselves (clock.py). What a letter tells somebody is a part of its key
in the queue, so nobody gets the same one twice: a reminder once a day at most, and the time of their team again only when it changed.
"""

from dataclasses import dataclass
from datetime import datetime
from zlib import crc32

from django.utils import timezone
from django.utils.formats import date_format
from django.utils.text import get_text_list

from events.models import Event
from mailer.letters import Words, as_it_arrives, send_letters
from mailer.models import OutboxEmail
from people.models import Person
from registrations.models import Registration
from teams.models import team_number_order

TEAMS_NAMED = 8


@dataclass
class Addressee:
    """Somebody whom a letter is for."""

    person: Person
    place: Registration | None = None  # theirs at the event, if the letter needs it
    about: object = None  # what else it tells them about, such as their team or its time
    version: str = "once"  # what tells one letter of this kind to them from the next one
    since: datetime | None = None  # from when on they have a place or a job there, for a letter that goes out by itself


class Letter:
    """One ready-made letter at one event."""

    key = ""  # what its emails are about, in the queue, and the address of its page
    kind = OutboxEmail.Kind.REMINDER
    name = ""  # for the organisers
    button = "Remind them"
    rule = ""  # its switch in EmailRules, for one that goes out by itself
    to_whom = ""  # for one with a rule, after "to"

    def __init__(self, event):
        self.event = event

    # --- What each kind says ------------------------------------------------------------------------

    def is_for_now(self) -> bool:
        """Whether it makes sense at this event, at this moment."""
        raise NotImplementedError

    def everyone(self) -> list[Addressee]:
        """Everybody whom it is for, also those who have had it."""
        raise NotImplementedError

    def says(self, n) -> str:
        """Why the organisers may want to send it, to n people."""
        raise NotImplementedError

    def subject(self, to) -> str:
        raise NotImplementedError

    def parts(self, to) -> list:
        """What stands in it, as mailer/letters.py takes it. A line from the organisers comes after the first of them."""
        raise NotImplementedError

    def no_use_after(self, to) -> datetime | None:
        return self.event.ends_at

    # Only for one with a rule

    def fits(self) -> bool:
        """Whether it can go out by itself at this event at all."""
        raise NotImplementedError

    def goes_out(self) -> tuple[datetime, datetime]:
        """From when on, and until when."""
        raise NotImplementedError

    def example(self, organiser) -> Addressee | None:
        """Somebody to show it for while nobody waits for it, if there is something to show."""
        return next(iter(self.everyone()), None)

    # --- The same for all ---------------------------------------------------------------------------

    def key_for(self, to) -> str:
        return f"{self.key}-{self.event.pk}-{to.person.pk}-{to.version}"

    def still_to_go(self) -> list[Addressee]:
        """Those who haven't had it."""
        if self.event.status != Event.Status.PUBLISHED or not self.is_for_now():
            return []
        had = set(self.event.emails.filter(about=self.key).exclude(dedupe_key=None).values_list("dedupe_key", flat=True))
        return [to for to in self.everyone() if to.person.is_active and to.person.email and self.key_for(to) not in had]

    def _with_a_line(self, to, note) -> list:
        first, *rest = self.parts(to)
        return [first, Words(note), *rest]

    def as_it_arrives(self, to, note="") -> dict:
        """What this person reads, for templates/email/_letter.html."""
        return as_it_arrives(to.person, self.subject(to), *self._with_a_line(to, note))

    def send(self, people, note="") -> int:
        """To these Addressees. Returns how many get an email."""
        return send_letters((to.person, self.subject(to), self._with_a_line(to, note), {
            "kind": self.kind, "event": self.event, "about": self.key, "dedupe_key": self.key_for(to),
            "no_use_after": self.no_use_after(to)}) for to in people)


# --- Words that several of them need ----------------------------------------------------------------


def today() -> str:
    """As the version of a reminder: it can go out again on another day."""
    return f"{timezone.localdate():%Y%m%d}"


def in_short(*what) -> str:
    """As the version of a letter that can go out again once something in it is new."""
    return f"{crc32('|'.join(map(str, what)).encode()):x}"


def day(moment) -> str:
    return date_format(timezone.localtime(moment), "l j F")


def day_and_time(moment) -> str:
    return date_format(timezone.localtime(moment), "D j M, g:i A")


def at(on, hour) -> datetime:
    """This hour on this day."""
    return timezone.make_aware(datetime.combine(on, hour))


def count(n, one, many) -> str:
    return f"1 {one}" if n == 1 else f"{n} {many}"


def named(teams) -> str:
    names = [team.name for team in sorted(teams, key=team_number_order)]
    return get_text_list(names if len(names) <= TEAMS_NAMED else [*names[:TEAMS_NAMED], f"{len(names) - TEAMS_NAMED} more"], "and")
