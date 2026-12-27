"""The emails that an event sends by itself: a reminder the evening before, one before the last moment for ideas, and how it was the
morning after. The worker asks once a minute what is due; where there is no worker, /ops/tick/ does (ops/)."""

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from events.models import Event

from .selectors import by_themselves
from .services import send_ready

log = logging.getLogger(__name__)
A_DAY = timedelta(days=1)
JUST_OVER = 2 * A_DAY  # after that nothing goes out by itself any more


def _due(event) -> int:
    """Put what is due at this event in the queue. Returns how many emails that are."""
    queued = 0
    for one in by_themselves(event):
        if one.is_on and not one.is_to_come:
            # Whoever came in after that moment, and less than a day ago, has just read what a reminder would say.
            new_since = max(one.at, timezone.now() - A_DAY)
            had = set(event.emails.filter(about=one.letter.key, created_at__gte=one.at).values_list("person", flat=True))
            queued += send_ready(one.letter, [
                to for to in one.letter.still_to_go() if to.person.pk not in had and (not to.since or to.since <= new_since)])
    return queued


def send_what_is_due() -> int:
    """At all the events on the website. A fault at one of them doesn't stop the others."""
    queued = 0
    for event in Event.objects.public().filter(ends_at__gt=timezone.now() - JUST_OVER).select_related("kind", "email_rules"):
        try:
            with transaction.atomic():
                queued += _due(event)
        except Exception:  # noqa: BLE001 - logged, and tried again a minute later
            log.exception("The emails of %s didn't go out", event)
    return queued
