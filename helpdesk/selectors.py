"""Which teams of an event need help, who can call for it, and who gets the calls. Once the event is over, nobody waits any more."""

from collections import defaultdict
from dataclasses import dataclass

from django.utils import timezone
from django.utils.text import capfirst, get_text_list

from access.models import EventJob
from events.models import Event
from people.models import Person

from .models import Call, HelpRules

ANSWERS = "answer_calls"  # the part in access/parts.py: organisers always have it, and anyone else who helps can be picked for it


def can_call(event) -> bool:
    """Whether teams can call for help now: at an event with that button, from two hours before its start until its end."""
    return event.has("help") and event.status == Event.Status.PUBLISHED and event.is_on


def rules_of(event) -> HelpRules:
    return getattr(event, "help_rules", None) or HelpRules(event=event)


def _calls(event):
    return Call.objects.filter(team__event=event).select_related("team__room", "team__mentor", "taken_by")


def open_calls(event) -> list[Call]:
    return [] if event.is_over or not event.has("help") else list(_calls(event).open())


def open_calls_for(mentor_job) -> list[Call]:
    """The open calls of the teams that this mentor guides, if the mentors get them."""
    event = mentor_job.event
    if event.is_over or not event.has("help") or not rules_of(event).mentors_too:
        return []
    return list(_calls(event).open().filter(team__mentor=mentor_job.person_id))


def nobody_is_coming(events) -> dict[Event, list[Call]]:
    """{an event: the calls that nobody is on the way to, the longest wait first}, for those of these events that aren't over."""
    waiting, events = defaultdict(list), events.with_block("help").filter(ends_at__gte=timezone.now()).exclude(status=Event.Status.CANCELLED)
    for call in Call.objects.open().filter(taken_at=None, team__event__in=events).select_related("team__event", "team__room"):
        waiting[call.team.event].append(call)
    return dict(waiting)


def in_short(calls, most=3) -> str:
    """"Rockets in L502 · Comets": which teams called."""
    named = [f"{call.team.name}{f' in {call.team.room.name}' if call.team.room else ''}" for call in calls[:most]]
    return " · ".join(named + ([f"{len(calls) - most} more"] if len(calls) > most else []))


def open_call_of(team) -> Call | None:
    event = team.event
    return None if event.is_over or not event.has("help") else team.calls.open().select_related("taken_by").first()


def who_sees_calls_of(team) -> str:
    """In words for the team, for the start of a sentence."""
    if team.mentor and rules_of(team.event).mentors_too:
        return f"{team.mentor.display_name}, your mentor, and the others who help here"
    return "The people who help here"


def earlier_calls(event) -> list[Call]:
    """Those that nobody waits for any more, the newest first."""
    calls = _calls(event) if event.is_over else _calls(event).exclude(solved_at=None)
    return list(calls.order_by("-asked_at"))


# --- Who gets the calls -----------------------------------------------------------------------------------


@dataclass
class Helper:
    """Someone who helps at the event, and can be picked to see every call."""

    person: Person
    does: str  # "Volunteer in L502 and L503", "Judge and mentor"
    picked: bool


def helpers_of(event) -> list[Helper]:
    """The volunteers, the judges and the mentors, the picked ones first. The organisers see every call anyway, so they aren't here."""
    jobs, organisers = defaultdict(list), set(event.jobs.active().organisers().values_list("person", flat=True))
    for job in event.jobs.active().exclude(job=EventJob.Job.ORGANISER).select_related("person").prefetch_related("rooms"):
        if job.person_id not in organisers:
            jobs[job.person].append(job)
    helpers = [Helper(person, capfirst(get_text_list([_does(job) for job in theirs], "and")), any(job.allows(ANSWERS) for job in theirs))
               for person, theirs in jobs.items()]
    return sorted(helpers, key=lambda helper: (not helper.picked, helper.person.is_faculty, helper.person.display_name.lower()))


def _does(job) -> str:
    rooms = get_text_list([room.name for room in job.rooms.all()], "and")
    return job.get_job_display().lower() + (f" in {rooms}" if rooms else "")
