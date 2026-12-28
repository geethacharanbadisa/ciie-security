"""Writing to the people of an event. Only this file writes to the tables of this module. The emails go through the queue of the
mailer app, so the limits of a day hold and sign-in codes always go first."""

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from events.models import Event
from mailer.letters import Button, Words, as_it_arrives, send_letter, send_letters
from mailer.models import OutboxEmail
from mailer.services import FOR_MANY, take_back
from people.models import Person

from .groups import group_at
from .models import EmailRules, Notice
from .selectors import rules_of


class NoticeError(Exception):
    """Why a message can't go out, for the organisers."""


# --- Messages ---------------------------------------------------------------------------------------


def write(event, by, **values) -> Notice:
    """A new message, as a draft."""
    return Notice.objects.create(event=event, written_by=by, **values)


@transaction.atomic
def change(notice, **values) -> Notice:
    """Another text for a draft. One that is out stays as people have read it."""
    notice = Notice.objects.select_for_update().get(pk=notice.pk)
    if notice.sent_at is None:
        for name, value in values.items():
            setattr(notice, name, value)
        notice.save()
    return notice


def letter_of(notice) -> tuple[str, list]:
    """(the subject, the parts) of its email."""
    event = notice.event
    return f"{notice.subject}: {event.title}", [f"The organisers of {event.title} write:", Words(notice.text), Button("See the event", event.get_absolute_url())]


def as_an_email(notice, person) -> dict:
    """What its email looks like for this person, for templates/email/_letter.html."""
    subject, parts = letter_of(notice)
    return as_it_arrives(person, subject, *parts)


def readers(notice) -> list[Person]:
    """Everyone it is for."""
    group = group_at(notice.event, notice.to_group)
    return list(group.people) if group else []


@transaction.atomic
def send(notice) -> tuple[int, int]:
    """Put it on the event's page for everyone it is for and, if the organisers want that, email it to them. (how many people read it,
    how many of them get an email). Sent once more, by a second press, it does nothing."""
    notice = Notice.objects.select_for_update(of=["self"]).select_related("event").get(pk=notice.pk)
    if notice.event.status == Event.Status.DRAFT:
        raise NoticeError("The event isn't on the website yet, so nobody hears of it.")
    people = readers(notice)
    if notice.sent_at:
        return len(people), 0
    if not people:
        raise NoticeError("Nobody is in this group.")
    notice.sent_at = timezone.now()
    notice.save(update_fields=["sent_at"])
    subject, parts = letter_of(notice)
    # A word before the event is no use after it. One that is written after it can take its time.
    until = None if notice.event.is_over else notice.event.ends_at
    options = {"kind": OutboxEmail.Kind.MESSAGE, "event": notice.event, "about": notice.about, "no_use_after": until}
    letters = [(person, subject, parts, {**options, "dedupe_key": f"{notice.about}-{person.pk}"}) for person in people]
    return len(people), send_letters(letters) if notice.by_email else 0


def try_out(notice, person) -> bool:
    """Its email to one organiser only, to see how it arrives."""
    subject, parts = letter_of(notice)
    return send_letter(person, subject, *parts, kind=OutboxEmail.Kind.OTHER)


@transaction.atomic
def delete(notice) -> None:
    """It goes from the event's page, and its emails that still wait are not sent."""
    take_back(notice.event.emails.filter(about=notice.about))
    notice.delete()


def to_share(notice) -> str:
    """The same words for a chat, such as WhatsApp, which shows what stands between two stars in bold."""
    return f"*{notice.event.title}: {notice.subject}*\n\n{notice.text}\n\n{settings.SITE_URL}{notice.event.get_absolute_url()}"


# --- Ready-made letters, and what becomes of all of them ---------------------------------------------


def stop(event, about) -> int:
    """Don't send those emails of a letter to many people that still wait. Returns how many they were."""
    return take_back(event.emails.filter(about=about, kind__in=FOR_MANY))


@transaction.atomic
def send_ready(letter, to, note="") -> int:
    """This ready-made letter to these Addressees. One of its kind that still waits for them says something older, so it is taken
    back. Returns how many get one."""
    take_back(letter.event.emails.filter(about=letter.key, person__in=[one.person for one in to]))
    return letter.send(to, note)


@transaction.atomic
def switch(event, **values) -> EmailRules:
    """Which emails go out by themselves: any of the switches of EmailRules."""
    rules = rules_of(Event.objects.select_for_update().get(pk=event.pk))
    for name, value in values.items():
        setattr(rules, name, value)
    rules.save()
    return rules


def set_up_like(event, old, how_far) -> None:
    """A new event sends the same emails by itself as another one, if somebody chose them there."""
    if chosen := EmailRules.objects.filter(event=old).first():
        switch(event, day_before=chosen.day_before, last_moment=chosen.last_moment, morning_after=chosen.morning_after)
