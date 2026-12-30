"""Giving someone a job at an event, changing it and taking it away, letting someone start events, and making somebody faculty who
asked for it. Nothing else writes to the tables of this module."""

from django.conf import settings
from django.db import transaction
from django.db.models import ProtectedError
from django.urls import reverse
from django.utils import timezone
from django.utils.text import get_text_list

from mailer.letters import Button, send_letter
from people.models import Person
from people.services import make_faculty

from .models import EventJob, EventStarter, FacultyRequest
from .parts import PARTS
from .selectors import accounts_like

Job, Status = EventJob.Job, FacultyRequest.Status


def starting_parts(job: str, person) -> list[str]:
    """What is switched on for someone who has just been given this job. A student who organises doesn't see marks
    unless an admin switches it on for them."""
    hidden = {"see_marks"} if person.kind != person.Kind.FACULTY else set()
    return [name for name, part in PARTS.get(job, {}).items() if part.on and name not in hidden]


def _switched(job: str, parts, switches) -> list[str]:
    """These parts after switching some on or off: {"edit_teams": True}. A part that isn't named stays as it was."""
    return [name for name in PARTS.get(job, {}) if (switches or {}).get(name, name in parts)]


@transaction.atomic
def give_job(event, person, job: str, *, switches=None, extra=None, by=None) -> tuple[EventJob, bool]:
    """Give someone a job at this event: (the job, whether it is new). Nobody gets the same job twice there: someone who
    has it already keeps it, with these switches and columns changed.

    An organiser or a volunteer who was switched off is switched on again. A judge stays off: they were taken off the
    list on purpose while their marks stayed, and an uploaded list must not bring them back.
    """
    if job in EventJob.FOR_FACULTY:
        make_faculty(person)
    row, created = EventJob.objects.get_or_create(
        event=event, person=person, job=job,
        defaults={"parts": _switched(job, starting_parts(job, person), switches), "extra": extra or {}, "given_by": by},
    )
    if not created:
        row.parts = _switched(job, row.parts, switches)
        row.extra = {**row.extra, **(extra or {})}
        row.is_active = row.is_active or job != Job.JUDGE
        row.save()
    return row, created


def change_job(row: EventJob, *, switches=None, is_active=None) -> EventJob:
    row.parts = _switched(row.job, row.parts, switches)
    if is_active is not None:
        row.is_active = is_active
    row.save()
    return row


@transaction.atomic
def pick_for(part: str, event, people) -> None:
    """These people have this part, whatever they do at the event, and nobody else has it."""
    picked = {person.pk for person in people}
    for row in event.jobs.filter(job__in=[job for job, parts in PARTS.items() if part in parts]):
        if (row.person_id in picked) != (part in row.parts):
            change_job(row, switches={part: row.person_id in picked})


def remove_job(row: EventJob) -> bool:
    """Take the job away: whether it is gone. A judge who still has mark sheets is switched off instead, so that these stay. The teams
    of a mentor must have another one first."""
    try:
        row.delete()
    except ProtectedError:
        change_job(row, is_active=False)
        return False
    return True


def let_start_events(person, by=None) -> None:
    EventStarter.objects.get_or_create(person=person, defaults={"given_by": by})


def stop_starting_events(person) -> None:
    """The events they started stay, and so does their job there."""
    EventStarter.objects.filter(person=person).delete()


# --- Asking to be faculty -------------------------------------------------------------------------


class RequestError(Exception):
    """Why it can't be done, in words for whoever asks or answers."""


@transaction.atomic
def ask_to_be_faculty(person, **details) -> FacultyRequest:
    """Nothing changes for them before the yes. For someone new, these are their details too. details: the columns of a request."""
    person = Person.objects.select_for_update().get(pk=person.pk)
    if person.is_faculty:
        raise RequestError("You are faculty already.")
    if person.faculty_pending:
        raise RequestError("Your request is waiting for an admin already.")
    if not person.profile_complete:
        person.full_name, person.phone = details["full_name"], details["phone"]
        person.branch, person.designation = details["department"], details["designation"]
        person.profile_completed_at = timezone.now()
        person.save()
    return FacultyRequest.objects.create(person=person, **details)


@transaction.atomic
def approve_request(request, *, by, note="", is_somebody_else=False) -> None:
    """Make them faculty, and a judge at the event they chose. is_somebody_else: the account with the same email or employee ID isn't
    theirs, so both stay, and this one goes without the employee ID."""
    request = _still_waiting(request)
    person, alike = request.person, accounts_like(request)
    if alike and not is_somebody_else:
        raise RequestError(f"{get_text_list([other.display_name for other in alike], 'and')} already {'have' if len(alike) > 1 else 'has'} an account "
                           "with this email or employee ID. If that is them, say no. If it is somebody else, tick that.")
    person.full_name, person.phone = person.full_name or request.full_name, person.phone or request.phone
    person.branch, person.designation = person.branch or request.department, person.designation or request.designation
    person.employee_id = person.employee_id or ("" if alike else request.employee_id)
    person.save()
    make_faculty(person)
    if request.event:
        give_job(request.event, person, Job.JUDGE, by=by)
    _answer(request, Status.APPROVED, by, note)
    judge = f" You are a judge at {request.event.title}." if request.event else ""
    send_letter(person, "You're registered as faculty", f"Your account on the {settings.CLUB_NAME} portal is a faculty account now.{judge}", request.note,
                "The teams that you are given to mark stand on My events.", Button("Open My events", reverse("my_events")))


@transaction.atomic
def reject_request(request, *, by, note="") -> None:
    request = _still_waiting(request)
    _answer(request, Status.REJECTED, by, note)
    send_letter(request.person, "Your faculty registration",
                f"Your request to be faculty on the {settings.CLUB_NAME} portal was not approved. Your account stays as it was.", request.note)


def _still_waiting(request) -> FacultyRequest:
    request = FacultyRequest.objects.select_for_update(of=["self"]).select_related("person", "event").get(pk=request.pk)
    if not request.is_waiting:
        raise RequestError("Somebody has answered this request already.")
    return request


def _answer(request, status, by, note) -> None:
    request.status, request.note, request.decided_by, request.decided_at = status, note, by, timezone.now()
    request.save()
