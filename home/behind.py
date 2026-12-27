"""The events behind someone, on My events: what waits for them right after one, and what is left of it later."""

from dataclasses import dataclass, field
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from certificates.selectors import events_with_one_for, is_to_come
from events.models import Event
from feedback.selectors import closes_at, still_to_say
from registrations.models import Registration

from .cards import Card
from .words import moment

NEW_FOR = timedelta(days=14)  # a certificate has a card of its own for so long; after that its button is on the line of the event


@dataclass
class Behind:
    """The line of an event that is over or was cancelled. Somebody can have come to it, done something there, or both."""

    event: Event
    place: Registration | None = None
    cards: list[Card] = field(default_factory=list)  # what they did there, to look back at
    has_certificate: bool = False

    @property
    def certificate_is_to_come(self) -> bool:
        return self.place is not None and is_to_come(self.place)


def certificates_of(person) -> list[Event]:
    """The events with a certificate for this person."""
    return list(events_with_one_for(person).select_related("certificate_rules").order_by("-starts_at"))


def after_the_event(person, with_certificate) -> list[Card]:
    """First to say how it was, then the certificate."""
    places, new = still_to_say(person).select_related("event").order_by("-event__starts_at"), timezone.now() - NEW_FOR
    return [
        *(Card("How was it?", place.event, "star", reverse("say_how_it_was", args=[place.event.slug]), "Say how it was",
               f"Until {moment(closes_at(place.event))}", note="The organisers read it without your name.") for place in places),
        *(Card("Your certificate", event, "certificate", reverse("own_certificate", args=[event.slug]), "Open it", moment(event.starts_at),
               note="Ready to download.") for event in with_certificate if max(event.ends_at, event.certificate_rules.given_at) > new),
    ]


def behind(cards, places, with_certificate) -> list[Behind]:
    """One line for each event, the last one first: with what somebody did there, their place, and their certificate."""
    lines = {}
    for card in cards:
        lines.setdefault(card.event, Behind(card.event)).cards.append(card)
    for place in places:
        lines.setdefault(place.event, Behind(place.event)).place = place
    for event in with_certificate:
        lines.setdefault(event, Behind(event)).has_certificate = True
    return sorted(lines.values(), key=lambda line: line.event.starts_at, reverse=True)
