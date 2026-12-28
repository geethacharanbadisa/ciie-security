"""What everyone at an event can read: its plan with the rounds of the judges in it, what is on now, what comes next, and news."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from hashlib import md5

from django.utils import timezone

from events.models import Event
from ops.moments import nearby

from .models import News

NEW_FOR = timedelta(days=14)  # so long My events names the newest


@dataclass
class Line:
    """A line of the plan as people read it."""

    starts_at: datetime
    ends_at: datetime | None
    words: str
    is_round: bool = False  # one of the judges' rounds, whose times are on another page
    is_on: bool = False

    @property
    def when(self) -> str:
        return nearby(self.starts_at)

    @property
    def until(self) -> str:
        return nearby(self.ends_at) if self.ends_at else ""


@dataclass
class Plan:
    lines: list[Line]

    @property
    def days(self) -> list[tuple[date, list[Line]]]:
        found = {}
        for line in self.lines:
            found.setdefault(timezone.localdate(line.starts_at), []).append(line)
        return list(found.items())

    @property
    def on_now(self) -> list[Line]:
        """What began last comes first."""
        return [line for line in reversed(self.lines) if line.is_on]

    @property
    def next_up(self) -> list[Line]:
        """What begins next, all that begin at the same time."""
        ahead = [line for line in self.lines if line.starts_at > timezone.now()]
        return [line for line in ahead if line.starts_at == ahead[0].starts_at]


def plan_of(event) -> Plan:
    """The points of its plan and, among them, the rounds that have a time."""
    if not event.has("plan"):
        return Plan([])
    lines = [Line(point.starts_at, point.ends_at, point.words) for point in event.plan.all()]
    rounds = event.rounds.exclude(opens_at=None) if event.has("judges") else []
    lines += [Line(round_.opens_at, round_.closes_at, round_.name, is_round=True) for round_ in rounds]
    lines.sort(key=lambda line: line.starts_at)
    if event.is_on and event.status == Event.Status.PUBLISHED:
        _say_what_is_on(lines)
    return Plan(lines)


def _say_what_is_on(lines) -> None:
    """A line with an end is on until then. One without goes on until the next one of its sort begins, but it stands back while
    something with an end is on that began after it: "Hacking" does while there is lunch from 1 to 2, and shows again after that."""
    now = timezone.now()
    begun = [line for line in lines if line.starts_at <= now]
    with_an_end = [line for line in begun if line.ends_at and line.ends_at > now]
    without = [line for line in begun if not line.ends_at]
    if without and all(line.starts_at <= without[-1].starts_at for line in with_an_end):
        with_an_end += [line for line in without if line.starts_at == without[-1].starts_at]
    for line in with_an_end:
        line.is_on = True


def news_of(event) -> list[News]:
    """The newest first. What was written until the end of the event is gone after it."""
    if not event.has("news"):
        return []
    return list(event.news.filter(written_at__gt=event.ends_at) if event.is_over else event.news.all())


def newest_news(events) -> dict[int, News]:
    """{an event: the newest news there}, for those of these events that have any."""
    with_news = {event.pk: event for event in events if event.has("news")}
    if not with_news:
        return {}
    lines = News.objects.filter(event__in=with_news, written_at__gte=timezone.now() - NEW_FOR)
    newest = lines.order_by("event_id", "-written_at", "-id").distinct("event_id")
    return {line.event_id: line for line in newest if not with_news[line.event_id].is_over or line.written_at > with_news[line.event_id].ends_at}


@dataclass
class Today:
    """What stands at the top of an event's pages, for everyone: news and, on the day, what is on now and what comes next."""

    event: Event
    news: list[News]
    only_news: bool = False
    on_now: list[Line] = field(default_factory=list)
    next_up: list[Line] = field(default_factory=list)

    @property
    def seen(self) -> str:
        """Something short that is another one as soon as anything here is."""
        says = [line.pk for line in self.news], self.on_now, self.next_up
        return md5(repr(says).encode(), usedforsecurity=False).hexdigest()[:10]


def today_at(event, only_news=False) -> Today | None:
    """Nothing for an event that has neither a plan nor news, or that isn't on the website yet. only_news: for the page of somebody who
    has work to do there, which comes first."""
    if event.is_draft or not (event.has("plan") or event.has("news")):
        return None
    today = Today(event, news_of(event), only_news)
    if event.is_on and event.status == Event.Status.PUBLISHED and not only_news:
        plan = plan_of(event)
        today.on_now, today.next_up = plan.on_now, plan.next_up
    return today
