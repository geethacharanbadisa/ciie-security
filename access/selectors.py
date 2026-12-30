"""Which events someone has work at, which parts of the site that opens for them, whose password is theirs alone, and who asked to be
faculty."""

from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404

from events.models import Event
from people.finder import listed_with, owners_of, taken_by
from people.models import Person

from .models import EventJob, FacultyRequest
from .parts import FOLLOWS, PARTS, RUN_EVENT
from .rules import check_known, is_admin, may_start_events, must


def events_where(person, action: str = RUN_EVENT):
    """The events at which can(person, action, event) is true."""
    check_known(action)
    if not person.is_authenticated:
        return Event.objects.none()
    if is_admin(person):
        return Event.objects.all()
    organisers, needed = Q(job=EventJob.Job.ORGANISER), FOLLOWS.get(action, action)
    allowed = organisers if needed == RUN_EVENT else organisers & Q(parts__contains=[needed])
    helpers = [job for job, parts in PARTS.items() if job != EventJob.Job.ORGANISER and action in parts]
    if helpers:
        allowed |= Q(job__in=helpers, parts__contains=[action])
    return Event.objects.filter(pk__in=person.jobs.current().filter(allowed).values("event"))


def event_for(person, slug: str, action: str = RUN_EVENT, block: str = "") -> Event:
    """The event at this address, for a page that needs this right there, and maybe one of an event's blocks. Refuses the
    page when they don't have it."""
    event = get_object_or_404(Event, slug=slug)
    if block and not event.has(block):
        raise Http404
    must(person, action, event)
    return event


def volunteer_rooms(rights) -> list[int] | None:
    """None for organisers (every room), or the ids of the rooms this volunteer looks after (maybe none)."""
    if rights.can(RUN_EVENT):
        return None
    volunteer = rights.jobs.get(EventJob.Job.VOLUNTEER)
    return list(volunteer.rooms.values_list("pk", flat=True)) if volunteer else []


def own_password_only(people, by) -> dict[int, str]:
    """{person id: why} for those of these people who don't get a new password from this person.

    A new password is a way into everything its owner may do. So nobody makes one for an admin or for themselves, and only
    an admin makes one for someone who runs or helps at an event.
    """
    ids = [person.pk for person in people]
    kept = {}
    if not is_admin(by):
        helps = EventJob.objects.filter(job__in=(EventJob.Job.ORGANISER, EventJob.Job.VOLUNTEER), person__in=ids)
        kept.update(dict.fromkeys(helps.values_list("person", flat=True), "has a bigger role, so only an admin can reset their login"))
    admins = Person.objects.admins().filter(pk__in=ids)
    kept.update(dict.fromkeys(admins.values_list("pk", flat=True), "is an admin, who changes their own password"))
    kept[by.pk] = "that's you; change your own password from your profile"
    return kept


def requests_to_answer(person):
    """The requests to be faculty that this person says yes or no to: an admin to all of them, and an organiser with the switch to
    those of people who want to judge at their event."""
    if is_admin(person):
        return FacultyRequest.objects.all()
    return FacultyRequest.objects.filter(event__in=events_where(person, "approve_requests"))


def accounts_like(request) -> list[Person]:
    """The other accounts with the email or the employee ID of somebody who asks to be faculty. One of them can be theirs too."""
    others = [taken_by("employee_id", request.employee_id, besides=request.person)]
    for email in dict.fromkeys((request.person.email, request.person.kl_email)):  # often the same one
        others += owners_of(email) + listed_with(email)
    return list({person.pk: person for person in others if person and person != request.person}.values())


class Work:
    """The parts of the site that someone's jobs open now, for the menus."""

    def __init__(self, person):
        self.is_admin = is_admin(person)
        self.starts_events = self.is_admin or may_start_events(person)
        self.runs_events = self.starts_events or (person.is_authenticated and person.jobs.current().organisers().exists())
