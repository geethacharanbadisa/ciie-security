"""The prizes as the marks give them: the three best teams, and the best one of each category, or of each problem that the teams could
pick. Whoever chooses the winners can change all of it, and decides between teams with the same marks."""

from dataclasses import dataclass

from teams.models import Team, shorter
from teams.selectors import categories_of, picked_by

from .selectors import ranking

PLACES = ["1st place", "2nd place", "3rd place"]
LONGEST = 100  # letters in the name of a prize (results.models.Result.position)
CATEGORY, PROBLEM = "category", "problem"
NAMES = {CATEGORY: "Best in {}", PROBLEM: "Best solution for {}"}


@dataclass(frozen=True)
class Suggestion:
    """A prize, and who should get it: one team, all those with the same marks, or none."""

    name: str
    teams: list[Team]

    @property
    def winner(self) -> Team | None:
        return self.teams[0] if len(self.teams) == 1 else None


def parts_of(event) -> dict[str, dict[str, list[Team]]]:
    """How the teams of an event are sorted, where each part can have a winner of its own: {CATEGORY: {a category: its teams}, PROBLEM:
    {a problem: the teams that picked it}}, without the ways that make fewer than two parts."""
    ways = {CATEGORY: categories_of(event), PROBLEM: picked_by(event) if event.has("problems") else {}}
    return {way: parts for way, parts in ways.items() if sum(map(bool, parts.values())) > 1}


def best_in_each(rows, parts) -> dict[str, list[Team]]:
    """{a part: its best team, or several with the same marks}, without the parts where nobody has marks. rows: the teams of a round or
    of the event, the best first, each with its .place."""
    best = {}
    for name, teams in parts.items():
        theirs = [row for row in rows if row.place and row.team in teams]
        if theirs:
            best[name] = [row.team for row in theirs if row.place == theirs[0].place]
    return best


def say_who_is_best(event, rows) -> None:
    """Every row knows then in which categories its team is the best one."""
    for name, teams in best_in_each(rows, parts_of(event).get(CATEGORY, {})).items():
        for row in rows:
            if row.team in teams:
                row.best_in.append(name)


def suggestions(event, way="", once=False) -> list[Suggestion]:
    """The three best teams, then the best one of each part. way: how the teams are sorted (parts_of), or nothing for no such prizes.
    once: a team on one of the three first places gets no other prize, so the next one of its part does."""
    rows = [row for row in ranking(event) if row.place]
    first = [Suggestion(name, [row.team for row in rows if row.place == place]) for place, name in enumerate(PLACES, start=1)]
    if once:
        rows = [row for row in rows if row.place > len(PLACES)]
    best = best_in_each(rows, parts_of(event).get(way, {}))
    return first + [Suggestion(shorter(NAMES[way].format(name), LONGEST), teams) for name, teams in best.items()]
