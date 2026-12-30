"""When an event gets another day or time, everything that is planned for it moves along, and everyone there can hear about it."""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from attendance.services import move_lists
from events import notify, services
from events.models import Event
from judging.services import move_rounds
from programme.services import move_plan
from teams.services import move_moments
from times.services import move_times

MOVES = [  # (what an organiser calls it, what moves it and says whether there was anything to move)
    ("the sign-up times", services.move_signup),
    ("the times for problem statements and ideas", move_moments),
    ("the times of the teams", move_times),
    ("the rounds", move_rounds),
    ("the plan of the day", move_plan),
    ("the lists of who came", move_lists),
]


@transaction.atomic
def change_and_move(event, *, by=None, email=False, note="", **values) -> tuple[Event, list[str], int]:
    """Save new values of an event. Says what moved along, if that gave it another time. With email, everyone there but the one
    who did it (by) hears of another time or place, with a note from the organisers. Says how many people that are."""
    old = Event.objects.select_for_update().get(pk=event.pk)  # as it is now: Save, pressed twice, changes it only once
    event, moved = services.change(old, **values), []
    if event.starts_at != old.starts_at:
        moved = [name for name, move in MOVES if move(event, how_far(old, event))]
    return event, moved, notify.changed(old, event, by, note, moved) if email else 0


def how_far(old, event):
    """A function that says how far something moves, by the moment when it begins. The event as a whole can be at another time: then
    all of it moves as far. Or it only begins earlier or later, on the same day or on another one: then the rest keeps its time
    of the day, except for what begins together with the event."""
    whole = event.starts_at - old.starts_at
    all_of_it = event.ends_at - old.ends_at == whole
    days = timezone.localdate(event.starts_at) - timezone.localdate(old.starts_at)

    def by(begins) -> timedelta:
        return whole if all_of_it or begins == old.starts_at else days

    return by
