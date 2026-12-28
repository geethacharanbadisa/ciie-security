"""An event that is on, was on or will be on, whatever the clock says while the tests run."""

from datetime import timedelta

from django.utils import timezone

from events.models import Event


def at_hours(event, start, end) -> Event:
    """The same event, from this many hours after now until that many. Less than 0 is before now."""
    now = timezone.now()
    Event.objects.filter(pk=event.pk).update(starts_at=now + timedelta(hours=start), ends_at=now + timedelta(hours=end))
    return Event.objects.get(pk=event.pk)
