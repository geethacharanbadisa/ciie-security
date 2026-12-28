"""Whether the marks of a round can be compared: which judges give more or fewer marks than the others for the same teams, and which
of them have no team in common. This is there to look at before someone decides, and changes no marks."""

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.utils.text import get_text_list

from access.models import EventJob

from .rubric import eligible_teams
from .selectors import Standing, groups_in

ENOUGH_TEAMS = 3  # with fewer teams in common, a difference says nothing
ALIKE, FAR = Decimal("0.05"), Decimal("0.1")  # of all the marks of a round: up to the one is as good as the same, from the other on stands out


@dataclass
class Compared:
    """One judge, next to the others who marked the same teams."""

    judge: EventJob
    teams: int  # how many teams the judge and someone else marked
    more: Decimal | None = None  # how many marks more the judge gives, on average, or fewer if it is below 0. None: too few teams to say
    is_alike: bool = False
    is_far: bool = False

    @property
    def difference(self) -> Decimal:
        return abs(self.more)


def compare_judges(round_, rows: list[Standing]) -> list[Compared]:
    """Everyone whose marks are in, whoever gives the most first. rows: selectors.standings of this round."""
    apart, compared = defaultdict(list), []
    for row in rows:
        given = {sheet.faculty: sheet.total() for sheet in row.sheets if sheet.is_submitted and sheet.scores.all()}
        for judge, marks in given.items():
            others = [other for one, other in given.items() if one != judge]
            apart[judge] += [marks - sum(others) / len(others)] if others else []
    for judge, differences in apart.items():
        one = Compared(judge, len(differences))
        if one.teams >= ENOUGH_TEAMS:
            one.more = sum(differences) / len(differences)
            one.is_alike, one.is_far = abs(one.more) <= ALIKE * round_.out_of, abs(one.more) >= FAR * round_.out_of
        compared.append(one)
    return sorted(compared, key=lambda one: (one.more is None, -(one.more or 0), str(one.judge)))


@dataclass
class Apart:
    """Judges who look at the same teams, or one who works alone. Nobody else marks these teams."""

    name: str  # "Group 2", or the judge's own name where they all work alone
    who: str  # the judges of a group
    teams: set[int] = field(default_factory=set)
    average: Decimal | None = None  # what these teams got; None before any of their marks are in


def groups_apart(round_, rows: list[Standing]) -> list[Apart]:
    """The judges of a round in groups that have no team in common: nobody can tell whether the marks of two of them mean the same. The
    group that gave the most comes first. None where all the judges are connected through their teams, or where someone marks a single team that no one else marks."""
    groups = [group for group in groups_in(round_, eligible_teams(round_)) if group.judges]
    if len(groups) < 2 or any(group.size < 2 for group in groups):
        return []
    marks, found = {row.team.pk: row.score["total"] for row in rows if row.score}, []
    alone = all(len(group.judges) == 1 for group in groups)
    for group in groups:
        who, teams = get_text_list([str(judge) for judge in group.judges], "and"), {team.pk for team in group.teams}
        given = [marks[team] for team in teams if team in marks]
        found.append(Apart(who if alone else f"Group {group.number}", "" if alone else who, teams, sum(given) / len(given) if given else None))
    return sorted(found, key=lambda group: (group.average is None, -(group.average or 0)))
