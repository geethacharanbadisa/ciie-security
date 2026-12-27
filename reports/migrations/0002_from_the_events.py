"""What the report of an event says came with the event so far. Only the events where somebody wrote something get a report of their
own: the academic year and the time come from the event's days."""

from django.db import migrations
from django.db.models import Q

WRITTEN = {"unit": "unit", "faculty_in_charge_name": "faculty_name", "faculty_in_charge_id": "faculty_id",
           "student_lead_name": "student_name", "student_lead_id": "student_id"}  # {the column of an event: that of its report}
HANDED_IN = "published"


def from_the_events(apps, schema_editor):
    Event, Report = apps.get_model("events", "Event"), apps.get_model("reports", "Report")
    is_written = Q(report_status=HANDED_IN)
    for column in WRITTEN:
        is_written |= ~Q(**{column: ""})
    for event in Event.objects.filter(is_written, report=None).only(*WRITTEN, "report_status", "updated_at"):
        Report.objects.create(event_id=event.pk, handed_in_at=event.updated_at if event.report_status == HANDED_IN else None,
                              **{name: getattr(event, column) for column, name in WRITTEN.items()})


def back_to_the_events(apps, schema_editor):
    Event = apps.get_model("events", "Event")
    for report in apps.get_model("reports", "Report").objects.all():
        event = Event.objects.filter(pk=report.event_id)
        event.update(**{column: getattr(report, name) for column, name in WRITTEN.items()})
        if report.handed_in_at:
            event.update(report_status=HANDED_IN)


class Migration(migrations.Migration):

    dependencies = [
        ("reports", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(from_the_events, back_to_the_events),
    ]
