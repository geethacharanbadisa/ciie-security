"""Changes to many rows at once: taking the ticked faculty out, and clearing an event."""

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import ProtectedError

from access.services import remove_job
from attendance.models import Presence
from attendance.services import forget as forget_attendance
from certificates.services import forget as forget_certificates
from checkin.services import forget as forget_scans
from details.services import forget as forget_details
from events.models import Event
from judging.models import Assignment, RoundOutcome, Score
from registrations.models import Registration
from results.models import Result
from teams.models import Team

from .models import Attendance

# --- Ticked rows: faculty --------------------------------------------------------------------------


@transaction.atomic
def remove_faculty(roles) -> tuple[int, int]:
    """(removed, switched off): a faculty member with allocations is switched off instead, so their marks stay."""
    gone = [remove_job(role) for role in roles]
    return gone.count(True), gone.count(False)


# --- Clear everything --------------------------------------------------------------------------------


def _takes_part(event):
    """Everyone who has a place, or had one. A faculty member with a place at a hackathon keeps it."""
    places = Registration.objects.filter(event=event)
    return places.filter(person__kind="student") if event.is_hackathon else places


def clear_counts(event) -> dict:
    """What "Remove all students and teams" would delete, for the confirmation page."""
    regs = _takes_part(event)
    assignments = Assignment.objects.filter(team__event=event)
    return {
        "students": regs.count(),
        "teams": Team.objects.filter(event=event).count(),
        "marks": Score.objects.filter(assignment__in=assignments).count(),
        "allocations": assignments.count(),
        "attendance": Presence.objects.filter(registration__in=regs).count(),
        "results": Result.objects.filter(registration__in=regs).count(),
    }


@transaction.atomic
def clear_students_and_teams(event) -> dict:
    """Delete every team and everyone who takes part in this event, with their marks, judging allocations, attendance, results and
    certificates. Everyone with a job here, the rooms, the rounds and the rubric stay. A student's account is deleted only when
    nothing else uses it (no other event, no job anywhere, not an admin)."""
    counts = clear_counts(event)
    regs = _takes_part(event)
    person_ids = list(regs.values_list("person_id", flat=True))
    Assignment.objects.filter(team__event=event).delete()  # marks and the mark log go with them
    Attendance.objects.filter(team__event=event).delete()
    RoundOutcome.objects.filter(team__event=event).delete()
    forget_attendance(regs)
    forget_scans(regs)
    Result.objects.filter(registration__in=regs).delete()
    forget_certificates(event, person_ids)
    forget_details(event, person_ids)
    Team.objects.filter(event=event).delete()  # members go with them
    regs.delete()
    accounts = 0
    for person in get_user_model().objects.filter(pk__in=person_ids):
        if person.is_portal_admin or person.kind != "student" or person.registrations.exists() or person.jobs.exists():
            continue
        try:
            with transaction.atomic():
                person.delete()
        except ProtectedError:
            continue
        accounts += 1
    taken = Registration.objects.filter(event=event, status=Registration.Status.CONFIRMED, source__in=list(Registration.SEAT_SOURCES)).count()
    Event.objects.filter(pk=event.pk).update(seats_taken=taken)
    return {**counts, "accounts": accounts}
