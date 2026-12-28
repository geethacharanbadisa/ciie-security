"""Which teams of an event need help, and who can call for it. Once the event is over, nobody waits any more."""

from events.models import Event

from .models import Call


def can_call(event) -> bool:
    """Whether teams can call for help now: at an event with that button, from two hours before its start until its end."""
    return event.has("help") and event.status == Event.Status.PUBLISHED and event.is_on


def _calls(event):
    return Call.objects.filter(team__event=event).select_related("team__room", "team__mentor", "taken_by")


def open_calls(event) -> list[Call]:
    return [] if event.is_over or not event.has("help") else list(_calls(event).open())


def open_calls_for(mentor_job) -> list[Call]:
    """The open calls of the teams that this mentor guides."""
    event = mentor_job.event
    return [] if event.is_over or not event.has("help") else list(_calls(event).open().filter(team__mentor=mentor_job.person_id))


def open_call_of(team) -> Call | None:
    event = team.event
    return None if event.is_over or not event.has("help") else team.calls.open().select_related("taken_by").first()


def earlier_calls(event) -> list[Call]:
    """Those that nobody waits for any more, the newest first."""
    calls = _calls(event) if event.is_over else _calls(event).exclude(solved_at=None)
    return list(calls.order_by("-asked_at"))
