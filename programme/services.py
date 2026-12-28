"""Writing the plan of the day, moving it, and telling news. Only this file writes to the tables of this module. Nobody gets an
email about any of it."""

from datetime import timedelta

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from events.models import Event

from .models import News, Point

TWICE = timedelta(minutes=2)  # the same news again within this time is a button that was pressed twice


@transaction.atomic
def write_plan(event, lines) -> None:
    """These lines (typed.Line) are the plan from now on. One that was in it already is kept, and changed if it is at another time or
    says something else now."""
    Event.objects.select_for_update(no_key=True).get(pk=event.pk)  # one at a time
    known, points = list(event.plan.all()), {}
    for alike in (lambda one, line: one.words == line.words, lambda one, line: one.starts_at == line.starts_at):
        for n, line in enumerate(lines):
            if n not in points and (point := next((one for one in known if alike(one, line)), None)):
                known.remove(point)
                points[n] = point
    for point in known:
        point.delete()
    for n, line in enumerate(lines):
        point = points.get(n) or Point(event=event)
        if (point.starts_at, point.ends_at, point.words) != (line.starts_at, line.ends_at, line.words):
            point.starts_at, point.ends_at, point.words = line.starts_at, line.ends_at, line.words
            point.save()


@transaction.atomic
def move_from(first, minutes) -> int:
    """This point of the plan and all that come after it are so many minutes later, or earlier when it is less than 0. Returns how
    many moved."""
    far, after_it = timedelta(minutes=minutes), Point.objects.filter(event=first.event_id, starts_at__gte=first.starts_at)
    return after_it.update(starts_at=F("starts_at") + far, ends_at=F("ends_at") + far)


@transaction.atomic
def move_plan(event, by) -> bool:
    """The plan moves along with an event that is at another time now (home/moving.py)."""
    moved = False
    for point in event.plan.all():
        if far := by(point.starts_at):
            point.starts_at += far
            point.ends_at = point.ends_at and point.ends_at + far
            point.save()
            moved = True
    return moved


def set_up_like(event, old, how_far) -> None:
    """A new event has the plan of another one, on its own days. News are only for the event that they were about."""
    for point in old.plan.all() if old.has("plan") else []:
        far = how_far(point.starts_at)
        Point.objects.create(event=event, words=point.words, starts_at=point.starts_at + far, ends_at=point.ends_at and point.ends_at + far)


def tell(event, by, words) -> News:
    """News for everyone. Pressed twice, it is there once."""
    same = event.news.filter(words=words, written_at__gt=timezone.now() - TWICE).first()
    return same or News.objects.create(event=event, words=words, written_by=by)


def take_down(news) -> None:
    news.delete()
