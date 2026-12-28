"""What only a hackathon does with its faculty: note whether they are here in a round, take many of them out at once, and hand out
an Excel file with passwords for them (and, when an admin asks, for its organisers and volunteers)."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from access.models import EventJob
from access.rules import is_admin
from access.selectors import own_password_only
from access.services import remove_job
from people.services import issue_temp_password

from .models import Attendance


@transaction.atomic
def remove_faculty(jobs) -> tuple[int, int]:
    """(removed, switched off): a faculty member with allocations is switched off instead, so their marks stay."""
    gone = [remove_job(job) for job in jobs]
    return gone.count(True), gone.count(False)


@transaction.atomic
def mark_attendance(round_, by, present, faculty) -> Attendance:
    """Note whether a faculty member is here in a round. A new mark replaces the live one, which is kept as undone, with the
    reason."""
    for old in Attendance.objects.select_for_update().filter(round=round_, undone_at__isnull=True, faculty=faculty):
        _undo(old, by, "Replaced by a new mark")
    return Attendance.objects.create(round=round_, present=present, marked_by=by, faculty=faculty)


@transaction.atomic
def undo_attendance(mark, by, reason) -> None:
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("Give a reason for undoing.")
    if mark.undone_at:
        raise ValidationError("That mark is already undone.")
    _undo(mark, by, reason)


def _undo(mark, by, reason) -> None:
    mark.undone_at, mark.undone_by, mark.undo_reason = timezone.now(), by, reason
    mark.save(update_fields=["undone_at", "undone_by", "undo_reason"])


def issue_credentials(event, expires_at, which="new", *, by):
    """Temporary passwords for this event's judges and mentors and, when an admin asks, its organisers and volunteers.

    Returns [(person, jobs, password)]. People whose password only they may change are left out.
    """
    names = {EventJob.Job.JUDGE: "Faculty", EventJob.Job.MENTOR: "Mentor"}
    if is_admin(by):
        names |= {EventJob.Job.ORGANISER: "Organiser", EventJob.Job.VOLUNTEER: "Volunteer"}
    jobs = list(event.jobs.active().filter(job__in=names).select_related("person"))
    left_out = own_password_only([row.person for row in jobs], by)
    people = {}
    for row in sorted(jobs, key=lambda row: list(names).index(row.job)):
        if row.person_id not in left_out:
            people.setdefault(row.person_id, (row.person, []))[1].append(names[row.job])
    issued = []
    with transaction.atomic():
        for person, roles in sorted(people.values(), key=lambda pr: pr[0].display_name):
            if which == "new" and person.has_usable_password():
                continue
            issued.append((person, ", ".join(roles), issue_temp_password(person, expires_at)))
    return issued
