"""When an event gets another day or time, everything that is planned for it moves along."""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from attendance.services import move_lists
from events import services
from events.models import Event
from judging.services import move_rounds
from teams.services import move_moments
from times.services import move_times

MOVES = [  # (what an organiser calls it, what moves it and says whether there was anything to move)
    ("the sign-up times", services.move_signup),
    ("the times for problems and ideas", move_moments),
    ("the times of the teams", move_times),
    ("the rounds", move_rounds),
    ("the lists of who came", move_lists),
]


@transaction.atomic
def change_and_move(event, **values) -> tuple[Event, list[str]]:
    """Save new values of an event. Says what moved along, if that gave it another time."""
    old, event = event, services.change(event, **values)
    if event.starts_at == old.starts_at:
        return event, []
    return event, [name for name, move in MOVES if move(event, _by(old, event))]


def _by(old, event):
    """A function that says how far something moves, by the moment when it begins. The event as a whole can be at another time: then
    all of it moves as far. Or it only begins earlier or later, on the same day or on another one: then the rest keeps its time
    of the day, except for what begins together with the event."""
    whole = event.starts_at - old.starts_at
    all_of_it = event.ends_at - old.ends_at == whole
    days = timezone.localdate(event.starts_at) - timezone.localdate(old.starts_at)

    def by(begins) -> timedelta:
        return whole if all_of_it or begins == old.starts_at else days

    return by
