"""Looking up who won what at an event, and who can win something there."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import timedelta

from django.db.models import Count
from django.utils import timezone
from django.utils.text import get_text_list

from events.models import Event
from events.selectors import places

from .models import Result

NEW_FOR = timedelta(days=14)  # so long My events says that the winners are there


@dataclass
class Prize:
    """One prize and who gets it. The prize of a team is kept as one result for each of its people."""

    name: str
    winner: str  # the name of the team, or of the one person
    is_team: bool
    results: list[Result] = field(default_factory=list)

    @property
    def people(self) -> list:
        return [result.registration.person for result in self.results]

    @property
    def is_shown(self) -> bool:
        """It is on the event's page."""
        return all(result.status == Result.Status.PUBLISHED for result in self.results)


def prizes(event, only_shown=False) -> list[Prize]:
    """The prizes of an event, the first one first."""
    results = event.results.select_related("registration__person", "registration__team_membership__team", "drafted_by")
    if only_shown:
        results = results.filter(status=Result.Status.PUBLISHED)
    results = list(results.annotate(in_team=Count("registration__team_membership__team__members"))
                   .order_by("rank", "position", "registration__person__full_name"))
    winning = Counter((result.rank, result.position, result.registration.team) for result in results)
    found = {}
    for result in results:
        team, person = result.registration.team, result.registration.person
        everyone = team is not None and winning[result.rank, result.position, team] == result.in_team
        key = (result.rank, result.position, team if everyone else person)
        found.setdefault(key, Prize(result.position, team.name if everyone else person.display_name, is_team=everyone)).results.append(result)
    return list(found.values())


@dataclass
class Ending:
    """How an event ended for someone, once everyone can see the winners."""

    won: list[str] = field(default_factory=list)  # the names of the prizes they got

    @property
    def says(self) -> str:
        return f"You won: {get_text_list(self.won, 'and')}" if self.won else "The winners are chosen"


def endings_for(person, events) -> dict[int, Ending]:
    """{the number of an event: how it ended for this person}, for those of these events whose winners are new on the website."""
    shown = Result.objects.filter(event__in={event.pk for event in events}, status=Result.Status.PUBLISHED, published_at__gte=timezone.now() - NEW_FOR)
    endings = {}
    for event, name, winner in shown.order_by("rank").values_list("event_id", "position", "registration__person_id"):
        ending = endings.setdefault(event, Ending())
        if winner == person.pk:
            ending.won.append(name)
    return endings


def won_by_teams(event) -> dict[int, list[str]]:
    """{the number of a team: the names of its prizes}, as everyone can see them."""
    won = defaultdict(list)
    for prize in prizes(event, only_shown=True):
        if prize.is_team:
            won[prize.results[0].registration.team.pk].append(prize.name)
    return won


def waiting_to_be_shown(person):
    """The events whose winners somebody else chose, so that this person can look at them and put them on the website."""
    chosen = Result.objects.filter(status=Result.Status.DRAFT)
    return (Event.objects.with_block("winners").exclude(status=Event.Status.CANCELLED).filter(pk__in=chosen.values("event"))
            .exclude(pk__in=chosen.filter(drafted_by=person).values("event")).order_by("starts_at"))


def entrants(event) -> dict[str, tuple[str, list]]:
    """Who can win something: {a key: (the name, the registrations)}. That is a team where people come in teams, and else
    everyone who has a place."""
    if not event.has("teams"):
        people = places(event).select_related("person").order_by("person__full_name")
        return {f"person-{one.pk}": (f"{one.person.display_name} {one.person.student_id or ''}".strip(), [one]) for one in people}
    teams = event.teams.prefetch_related("members__registration").order_by("name")
    return {f"team-{team.pk}": (team.name, [member.registration for member in team.members.all()]) for team in teams if team.members.all()}
