"""When an event starts again from nothing: everyone who takes part goes, and every team, with all that was noted about them."""

from django.db import transaction

from access.models import EventStarter
from attendance.models import Presence
from attendance.services import forget as forget_attendance
from certificates.services import forget as forget_certificates
from checkin.services import forget as forget_scans
from details.services import forget as forget_details
from feedback.models import Feedback
from judging.allocation import take_away
from judging.models import Assignment, Score
from people.models import Person
from people.services import delete_if_unused
from registrations.services import delete_places
from results.models import Result
from results.services import forget as forget_results
from teams.services import delete_all_teams


def _who_goes(event):
    """Everyone who has a place, or had one. A faculty member with a place at a hackathon keeps it."""
    return event.registrations.filter(person__kind=Person.Kind.STUDENT) if event.is_hackathon else event.registrations.all()


def _sheets(event):
    return Assignment.objects.filter(round__event=event)


def what_goes(event) -> dict[str, int]:
    """How much of everything goes, for the page that asks first."""
    places, sheets = _who_goes(event), _sheets(event)
    return {
        "people": places.count(), "teams": event.teams.count(), "marks": Score.objects.filter(assignment__in=sheets).count(),
        "allocations": sheets.count(), "attendance": Presence.objects.filter(registration__in=places).count(),
        "results": Result.objects.filter(registration__in=places).count(), "feedback": Feedback.objects.filter(registration__in=places).count(),
    }


@transaction.atomic
def remove_everyone(event) -> dict[str, int]:
    """Take out everyone who takes part, and every team. Whoever has a job at the event keeps it, and the rooms, the rounds and
    the mark sheets stay. A student who is nowhere else on the website goes completely. Returns how much of everything went."""
    gone, places = what_goes(event), _who_goes(event)
    people = list(places.values_list("person", flat=True))
    take_away(_sheets(event), with_marks=True)
    forget_attendance(places)
    forget_scans(places)
    forget_results(places)
    forget_certificates(event, people)
    forget_details(event, people)
    delete_all_teams(event)
    delete_places(event, places)
    starters = EventStarter.objects.values("person")
    for person in Person.objects.filter(pk__in=people, kind=Person.Kind.STUDENT).exclude(pk__in=starters):
        delete_if_unused(person)
    return gone
