"""Looking things up about the people at an event."""

from django.db.models import Q

from people.models import Person


def places(event):
    """Everyone who has a place at the event."""
    return event.registrations.with_a_place()


def everyone_to_tell(event, by=None):
    """Everyone who has a place or a job at the event and can get an email, except whoever does the telling."""
    here = Q(pk__in=places(event).values("person")) | Q(pk__in=event.jobs.active().values("person"))
    people = Person.objects.with_an_email().filter(here)
    return people.exclude(pk=by.pk) if by else people
