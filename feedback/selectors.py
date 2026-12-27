"""Who can say how an event was, and what they said."""

from collections import Counter
from dataclasses import dataclass
from datetime import timedelta

from django.utils import timezone

from events.models import Event
from registrations.models import Registration

from .models import Feedback

BLOCK = "feedback"
OPEN_FOR = timedelta(days=14)  # after the event


# --- Who can say it ---------------------------------------------------------------------------------


def opens_at(event):
    """From the middle of the event on: some end early, and some people have to go before the end."""
    return event.starts_at + (event.ends_at - event.starts_at) / 2


def closes_at(event):
    return event.ends_at + OPEN_FOR


def place_of(event, person) -> Registration | None:
    """The place of somebody who was there. Nobody else can say how it was."""
    return event.registrations.with_a_place().who_came().filter(person=person).select_related("feedback").first()


def still_to_say(person):
    """The places of this person at events that are over, and that they haven't said anything about yet."""
    now = timezone.now()
    over = Event.objects.with_block(BLOCK).filter(status=Event.Status.PUBLISHED, ends_at__lt=now, ends_at__gt=now - OPEN_FOR)
    return Registration.objects.with_a_place().who_came().filter(person=person, event__in=over, feedback=None)


# --- What they said ---------------------------------------------------------------------------------


@dataclass
class HowItWas:
    """What everyone who was there says about an event."""

    came: int
    said: list[Feedback]

    @property
    def average(self) -> str:
        """"4.6", or "" while nobody has said anything."""
        return f"{sum(one.stars for one in self.said) / len(self.said):.1f}" if self.said else ""

    @property
    def counts(self) -> list[tuple[int, str, int, int]]:
        """[(the number of stars, what it means, how many people gave it, that in percent)], the best first."""
        given = Counter(one.stars for one in self.said)
        return [(stars, words, given[stars], round(100 * given[stars] / len(self.said))) for stars, words in reversed(Feedback.Stars.choices)]

    @property
    def liked(self) -> list[Feedback]:
        """Those who wrote what they liked, the happiest first."""
        return sorted((one for one in self.said if one.liked), key=lambda one: -one.stars)

    @property
    def better(self) -> list[Feedback]:
        """Those who wrote what should be better, the least happy first."""
        return sorted((one for one in self.said if one.better), key=lambda one: one.stars)


def how_it_was(event) -> HowItWas:
    came = event.registrations.with_a_place().who_came()
    return HowItWas(came.count(), list(Feedback.objects.filter(registration__in=came).order_by("at")))
