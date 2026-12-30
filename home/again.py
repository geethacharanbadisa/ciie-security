"""One more event like one from before: a new draft that is set up in the same way, on another day. Nothing of what people did there
comes along: nobody who took part, no team, no mark, no list of who came, and nobody's job. Nor do the problems that the teams picked
from, because every event has its own."""

from django.db import transaction

from access.selectors import events_where
from certificates import services as certificates
from details import services as details
from events import services as events
from events.models import Event
from helpdesk import services as helpdesk
from judging import services as judging
from notices import services as notices
from ops.words import counted
from programme import services as programme
from teams import services as teams
from teams.selectors import category_names, rules_of
from uploads import services as uploads

from .moving import how_far


@transaction.atomic
def once_more(old, by, **values) -> Event:
    """A new draft with everything that was set up for the old event. values: its name, when it is and where."""
    event = events.make_event(by, kind=old.kind, summary=old.summary, description=old.description, **values)
    for module in (events, details, teams, judging, programme, helpdesk, certificates, notices, uploads):
        module.set_up_like(event, old, how_far(old, event))
    return event


def set_up_at(event) -> list[str]:
    """What is set up at this event and comes along to one like it: ["24 rooms", "3 rounds with their mark sheets"]."""
    many = [
        (event.rooms.count(), "room", ""),
        (event.rounds.count() if event.has("judges") else 0, "round with its mark sheet", "rounds with their mark sheets"),
        (event.plan.count() if event.has("plan") else 0, "line in the plan of the day", "lines in the plan of the day"),
        (len(category_names(event)) if event.has("teams") else 0, "category", "categories"),
        (event.questions.filter(is_hidden=False).count(), "question at sign-up", "questions at sign-up"),
        (event.detail_fields.filter(builtin="").count(), "more thing to note about people", "more things to note about people"),
        (event.signers.count() if event.has("certificates") else 0, "name under the certificates", "names under the certificates"),
    ]
    says = [counted(number, one, several) for number, one, several in many if number]
    return says + ([f"teams of {rules_of(event).size}"] if event.has("teams") else [])


def to_use_again(person) -> list[Event]:
    """The newest event of each kind that this person may change, and that was on the website: the newest of all comes first."""
    newest = events_where(person, "edit_event").filter(status=Event.Status.PUBLISHED, is_practice=False)
    newest = newest.order_by("kind_id", "-starts_at", "-pk").distinct("kind_id").select_related("kind")
    return sorted(newest, key=lambda event: event.starts_at, reverse=True)
