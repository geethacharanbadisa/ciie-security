"""The people of an event that its organisers can write to: all of them, or some, such as the judges or the teams that go on."""

from dataclasses import dataclass
from functools import reduce
from operator import or_

from django.db.models import Q, QuerySet
from django.utils.text import capfirst

from access.models import EventJob
from access.parts import jobs_at
from people.models import Person
from teams.selectors import who_speaks_for


@dataclass(frozen=True)
class Group:
    key: str
    name: str  # it can stand after "To": "the judges"
    people: QuerySet  # of people.models.Person

    def __str__(self):
        return capfirst(self.name)


def _people(*ids) -> QuerySet:
    """Everyone whose number one of these queries finds."""
    return Person.objects.filter(reduce(or_, (Q(pk__in=some) for some in ids)), is_active=True).order_by("full_name", "pk")


def groups_of(event) -> list[Group]:
    """All the groups that this event can have, also those with nobody in them."""
    places, jobs = event.registrations.with_a_place(), event.jobs.active()
    here, helping = places.values("person"), jobs.values("person")
    groups = [Group("everyone", "everyone who has a place", _people(here)),
              Group("all", "everyone who has a place or helps", _people(here, helping))]
    if event.has("names"):
        groups.append(Group("came", "everyone who came", _people(places.who_came().values("person"))))
    if event.has("teams"):
        speakers = who_speaks_for(event.teams.all())
        groups += [Group("leaders", "the leader of each team", _people(speakers.values("registration__person"))),
                   Group("no-team", "everyone without a team", _people(places.filter(team_membership=None).values("person")))]
    for round_ in event.rounds.exclude(outcomes=None).distinct() if event.has("rounds") else []:
        for key, advanced, what in (("in", True, "go on"), ("out", False, "stop")):
            theirs = places.filter(team_membership__team__outcomes__round=round_, team_membership__team__outcomes__advanced=advanced)
            groups.append(Group(f"{key}-{round_.pk}", f"the teams that {what} after {round_}", _people(theirs.values("person"))))
    groups.append(Group("helpers", "everyone who helps", _people(helping)))
    for job in jobs_at(event):
        label = EventJob.Job(job).label.lower()
        groups.append(Group(f"{job}s", f"the {label}s", _people(jobs.filter(job=job).values("person"))))
    return groups


def group_at(event, key) -> Group | None:
    """The group with this key. A round that is gone took its groups with it."""
    return next((group for group in groups_of(event) if group.key == key), None)
