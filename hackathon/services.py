"""Whether the judges of a hackathon are here in a round."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import Attendance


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
