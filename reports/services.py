"""Writing the report of an event, and noting that it is handed in. Only this file writes to the table of this module."""

from django.db import transaction
from django.utils import timezone

from .models import Report
from .selectors import FILLED_IN, report_of


@transaction.atomic
def change(event, **values) -> Report:
    """Change any of the values of Report."""
    report, _ = Report.objects.select_for_update().get_or_create(event=event)
    for name, value in values.items():
        setattr(report, name, value)
    report.save()
    event.report = report
    return report


def hand_in(event, by) -> Report:
    """What the website filled in is kept with it, so that it still says the same when somebody else runs the event."""
    as_it_stands = report_of(event)
    return change(event, handed_in_at=timezone.now(), handed_in_by=by, **{name: getattr(as_it_stands, name) for name in FILLED_IN})


def take_back(event) -> Report:
    """It isn't handed in after all."""
    return change(event, handed_in_at=None, handed_in_by=None)
