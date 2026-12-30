"""What waits for an admin, wherever on the website it came from: a line for each, with the page that deals with it. What people wait
for on the day of an event comes first."""

from dataclasses import dataclass

from django.db.models import Count, Max
from django.urls import reverse
from django.utils.text import get_text_list

from access.models import FacultyRequest
from attendance.models import ChangeRequest
from events.models import Event
from helpdesk.selectors import in_short, nobody_is_coming
from home.words import moment
from judging.selectors import rounds_to_decide, without_a_mark_sheet
from ops.once import once
from ops.words import counted
from results.selectors import waiting_to_be_shown

NAMED = 2  # of the people who ask to be faculty


@dataclass(frozen=True)
class Waiting:
    title: str
    icon: str
    says: str
    url: str
    button: str


@once
def waiting_for(admin) -> list[Waiting]:
    return [*_calls_for_help(), *_who_goes_on(), *_attendance_changes(), *_events(), *_mark_sheets(), *_winners(admin), *_faculty()]


def _calls_for_help():
    for event, calls in nobody_is_coming(Event.objects.all()).items():
        yield Waiting(event.title, "lifebuoy", f"{counted(len(calls), 'team needs', 'teams need')} help, and nobody is on the way: {in_short(calls)}.",
                      reverse("event_help", args=[event.slug]), "See who needs help")


def _who_goes_on():
    for over, next_up in rounds_to_decide():
        yield Waiting(over.event.title, "star-four", f"{over.name} is over. Which teams go on to {next_up.name}?",
                      reverse("event_who_goes_on", args=[over.event.slug, over.pk]), "Choose who goes on")


def _attendance_changes():
    asked = ChangeRequest.objects.filter(status=ChangeRequest.Status.PENDING).order_by()
    for slug, title, n, last in asked.values_list("list__event__slug", "list__event__title").annotate(n=Count("pk"), last=Max("requested_at")):
        yield Waiting(title, "clipboard", f"{counted(n, 'change')} in who came, asked for {moment(last)}.",
                      reverse("classroom_lists", args=[slug]), "Look at them")


def _events():
    for event in Event.objects.waiting().select_related("asked_by"):
        asker = event.asked_by.display_name if event.asked_by else "An organiser"
        yield Waiting(event.title, "calendar", f"{asker} asks for your yes. It starts {moment(event.starts_at)}.",
                      reverse("event_check", args=[event.slug]), "Yes or no?")


def _mark_sheets():
    for event, rounds in without_a_mark_sheet().items():
        names = get_text_list([round_.name for round_ in rounds], "and")
        yield Waiting(event.title, "star-four", f"{names} {'has' if len(rounds) == 1 else 'have'} no mark sheet yet, so the judges can't give marks.",
                      reverse("event_round", args=[event.slug, rounds[0].pk]), "Make the mark sheet")


def _winners(admin):
    for event in waiting_to_be_shown(admin):
        yield Waiting(event.title, "trophy", "The winners are chosen. Look at them once more, then put them on the website.",
                      reverse("event_winners", args=[event.slug]), "See the winners")


def _faculty():
    names = list(FacultyRequest.objects.waiting().order_by("created_at").values_list("full_name", flat=True))
    if names:
        shown = names if len(names) <= NAMED + 1 else [*names[:NAMED], f"{len(names) - NAMED} more"]
        yield Waiting("Faculty requests", "gavel", f"{get_text_list(shown, 'and')} ask{'s' if len(names) == 1 else ''} to be faculty.",
                      reverse("faculty_requests"), "Answer")
