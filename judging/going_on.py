"""Which teams of a round go on to the next one: the teams that an admin chooses from, and what they can be sorted by."""

from dataclasses import dataclass

from . import rubric
from .fairness import Apart, groups_apart
from .models import Round
from .prizes import CATEGORY, PROBLEM, parts_of
from .selectors import Standing, standings

GROUP = "group"


@dataclass(frozen=True)
class Way:
    """A way to sort the teams. Each of them is in one part, or in none."""

    key: str  # what the part of a team is called on its row: .category, .problem or .group
    word: str  # "category"
    parts: list[str]
    some_in_none: bool

    @property
    def can_be_shown(self) -> bool:
        """Whether the page can show one part alone. The groups of judges are only there to take as many teams from each."""
        return self.key != GROUP


@dataclass(frozen=True)
class Choice:
    """The teams of a round, the best first. Each row says whether the team is ticked (.ticked), what keeps it below the rule of the round
    (.why), and in which part of each way it is."""

    round: Round
    rows: list[Standing]
    ways: list[Way]
    apart: list[Apart]  # the groups of judges that have no team in common
    decided: bool  # it was saved before

    @property
    def ticked(self) -> set[int]:
        """The ids of the teams that are ticked."""
        return {row.team.pk for row in self.rows if row.ticked}


def choice_of(round_) -> Choice:
    """As it was decided, or else as the rule of the round has it. Without a rule nobody is ticked yet."""
    rows, decided = standings(round_), dict(round_.outcomes.values_list("team", "advanced"))
    apart, has_rule = groups_apart(round_, rows), round_.min_total is not None or round_.key_criterion_id
    part_of = {way: {team.pk: name for name, teams in parts.items() for team in teams} for way, parts in parts_of(round_.event).items()}
    part_of[GROUP] = {team: group.name for group in apart for team in group.teams}
    words, ways = {CATEGORY: "category", PROBLEM: "problem statement", GROUP: "group of judges" if apart and apart[0].who else "judge"}, []
    for row in rows:
        fits, row.why = rubric.meets_rule(round_, row.score)
        row.ticked = decided.get(row.team.pk, bool(has_rule and fits))
        for way in words:
            setattr(row, way, part_of.get(way, {}).get(row.team.pk, ""))
    for way, word in words.items():
        there = {getattr(row, way) for row in rows}
        parts = [name for name in dict.fromkeys(part_of.get(way, {}).values()) if name in there]
        if len(parts) > 1:
            ways.append(Way(way, word, parts, "" in there))
    return Choice(round_, rows, ways, apart, bool(decided))
