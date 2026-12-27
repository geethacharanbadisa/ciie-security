"""Emails about an event itself: to the admins when it waits for a yes, to the organiser with the answer, and to everyone who has
a place or a job there when it is at another time or place, when it is cancelled, and when it takes place after all."""

from django.urls import reverse
from django.utils import timezone
from django.utils.text import get_text_list

from mailer.letters import Button, Facts, Words, send_letter, send_letters
from mailer.models import OutboxEmail
from mailer.services import take_back
from people.models import Person

from .selectors import everyone_to_tell

Kind, Status = OutboxEmail.Kind, OutboxEmail.Status


def when_and_where(event) -> list[tuple[str, str]]:
    return [("When", event.when), *([("Where", event.venue)] if event.venue else [])]


def _about(event) -> Facts:
    return Facts([("Event", f"{event.title} ({event.kind.name})"), *when_and_where(event)])


def _page(label, name, event) -> Button:
    return Button(label, reverse(name, args=[event.slug]))


def asked(event) -> None:
    for admin in Person.objects.admins().filter(is_active=True):
        send_letter(admin, f"Yes or no? {event.title}",
                    f"{event.asked_by.display_name} wants to put this event on the website, and it needs an admin's yes first.",
                    _about(event), _page("Say yes, or send it back", "event_check", event))


def said_yes(event, organiser) -> None:
    send_letter(organiser, f"Yes! {event.title} is on the website", "An admin said yes. Everyone can see your event now.",
                _about(event), _page("Run your event", "event_home", event), _page("See it on the website", "event_detail", event))


def sent_back(event, organiser) -> None:
    send_letter(organiser, f"Please change something first: {event.title}",
                "An admin looked at your event. Before it goes on the website, they want this changed:", event.sent_back_note,
                _page("Change it, then ask again", "event_check", event))


def _tell(people, event, about, subject, *parts) -> int:
    """The same letter to each of these people. Returns how many get one. What says something else and still waits is taken back
    first, so nobody hears of an old time after the new one."""
    take_back(event.emails.filter(kind__in=[Kind.CHANGE, Kind.REMINDER]))
    options = {"kind": Kind.CHANGE, "event": event, "about": about, "no_use_after": event.ends_at}
    return send_letters((person, f"{subject}: {event.title}", parts, options) for person in people)


def changed(was, event, by, note="", moved=()) -> int:
    """It takes place at another time or place than it did. was: the event as it was before; moved: what else is at another time
    now (home/moving.py). Returns how many people get an email."""
    new = {}
    if timezone.localdate(event.starts_at) != timezone.localdate(was.starts_at):
        new["day"] = "a new day"
    elif event.when != was.when:
        new["time"] = "a new time"
    if event.venue != was.venue:
        new["place"] = "a new place" if was.venue else "a place now"
    if not new or event.is_over:
        return 0
    can_give_back = "" if event.is_hackathon else "give your place back on the website, or "
    return _tell(
        everyone_to_tell(event, by), event, f"changed-{timezone.localtime():%y%m%d%H%M%S}", f"New {get_text_list(list(new), 'and')}",
        f"{event.title} has {get_text_list(list(new.values()), 'and')}.",
        Facts([("When", event.when), ("Where", event.venue or "We tell you later")]),
        f"Before, it was: {was.when}{f', {was.venue}' if was.venue else ''}.",
        "The times of the teams moved along with it." if "the times of the teams" in moved else "",
        Words(note), _page("See the event", "event_detail", event), f"Can't come any more? Then {can_give_back}tell the organisers.",
    )


def cancelled(event, by, note="") -> int:
    """Returns how many people get an email."""
    take_back(event.emails.exclude(kind=Kind.LOGIN))
    return _tell(everyone_to_tell(event, by), event, "cancelled", "Cancelled", "This event doesn't take place.", _about(event), Words(note))


def takes_place_after_all(event, by) -> int:
    """To whoever heard that it was cancelled. Returns how many people get an email."""
    heard = event.emails.filter(about="cancelled", status__in=[Status.SENDING, Status.SENT]).values("person")
    return _tell(everyone_to_tell(event, by).filter(pk__in=heard), event, f"back-{timezone.localtime():%y%m%d%H%M%S}", "It takes place after all",
                 f"{event.title} was cancelled, but now it takes place after all.", _about(event), _page("See the event", "event_detail", event))
