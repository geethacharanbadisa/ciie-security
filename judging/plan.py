"""Who goes where: the room of every team, who mentors it, and who marks it in each round. A Plan says how that is now, or how it could
be once planner.py has filled it in; what is right about it and what isn't; and it can be saved."""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from hashlib import sha256

from django.db import transaction
from django.utils.text import capfirst, get_text_list

from access.models import EventJob
from events.models import Event
from ops.words import counted
from teams.models import Room, Team, room_order, team_number_order
from teams.selectors import by_floor, floor_name
from teams.services import move_to_room, save_room, set_mentor_of_many

from .allocation import SHARED_OUT, Rules, give, give_only
from .models import Assignment, Round
from .rubric import settings_for
from .selectors import rounds_ahead
from .services import change_settings

ROOMS, MENTORS, JUDGES = "rooms", "mentors", "judges"  # what a plan gives out, by the names of the event's blocks for them
ABOUT_AS_MANY = 2  # a judge with two teams more than another one is nothing to speak of


@dataclass
class Check:
    """One thing that should be right about a plan, in words. about: the teams, people or rooms for which it isn't."""

    says: str
    about: list[str] = field(default_factory=list)
    for_nobody: bool = False  # it is right for no team at all, so there is no need to name them

    @property
    def is_fine(self) -> bool:
        return not self.about and not self.for_nobody


@dataclass
class RoomInPlan:
    room: Room
    teams: list[Team]
    mentors: list[tuple[str, list[Team]]]  # [(who, which of these teams)]
    judges: list[tuple[str, list[tuple[str, list[Team]]]]]  # [(a round, the same for it)], or one without a name where they stay the same


class Plan:
    """It begins as it is now."""

    def __init__(self, event):
        settings, ahead = settings_for(event), set(rounds_ahead(event))
        self.event, self.rules = event, Rules(event)
        self.per_team, self.judges_change = settings.judges_per_team, settings.judges_change
        self.rooms = sorted(event.rooms.all(), key=room_order)
        self.teams = sorted(event.teams.select_related("room", "mentor"), key=team_number_order)
        self.rounds = list(event.rounds.all())
        self.ahead = [round_ for round_ in self.rounds if round_ in ahead]  # nobody has begun, so they can be dealt out anew
        self.still_on = [round_ for round_ in self.rounds if round_ in ahead or round_.state != "closed"]  # a judge can still get a team
        self.judges: dict[Round, dict[Team, list[EventJob]]] = {round_: {team: [] for team in self.teams} for round_ in self.rounds}
        rounds, teams = ({row.pk: row for row in rows} for rows in (self.rounds, self.teams))
        people = {job.pk: job for job in event.jobs.judges().select_related("person")}
        for round_, judge, team in Assignment.objects.filter(round__event=event).order_by("pk").values_list("round", "faculty", "team"):
            self.judges[rounds[round_]][teams[team]].append(people[judge])

    @property
    def given_out(self) -> dict[str, int]:
        """How many teams have a room, a mentor, and judges in a round that nobody has begun with."""
        with_judges = {team for round_ in self.ahead for team, judges in self.judges[round_].items() if judges}
        return {ROOMS: sum(bool(team.room) for team in self.teams), MENTORS: sum(bool(team.mentor_display) for team in self.teams),
                JUDGES: len(with_judges)}

    @property
    def too_many(self) -> list[Team]:
        """The teams that should go to another room, because there are more in theirs than fit: the last ones of each room, and only as many
        as find a place in the other rooms."""
        there, fit, found = Counter(), {room: room.capacity for room in self.rooms}, []
        for team in self.teams:
            if team.room and fit[team.room] is not None:
                there[team.room] += 1
                found += [team] if there[team.room] > fit[team.room] else []
        if None in fit.values():
            return found
        free = sum(max(most - there[room], 0) for room, most in fit.items()) - sum(not team.room for team in self.teams)
        return found[:max(free, 0)]

    @property
    def late_teams(self) -> list[Team]:
        """The teams that came when the others had a room, a mentor and judges already, and still lack one of these, and those that are too many
        in their room. None while no team has a room or judges yet, because that takes a whole plan."""
        given, people = self.given_out, set(self.event.jobs.active().values_list("job", flat=True))
        if not given[ROOMS] or (self.ahead and not given[JUDGES] and EventJob.Job.JUDGE in people):
            return []
        with_mentors, too_many = given[MENTORS] and not people.isdisjoint((EventJob.Job.MENTOR, EventJob.Job.JUDGE)), self.too_many

        def lacks_something(team) -> bool:
            if not team.room or team in too_many or (with_mentors and not team.mentor_display):
                return True
            return bool(given[JUDGES]) and any(not self.judges[round_][team] and self.rules.is_in(team, round_) for round_ in self.ahead)

        return [team for team in self.teams if lacks_something(team)]

    @property
    def after_a_choice(self) -> Round | None:
        """The next round, if some of the teams don't go on to it."""
        return next((round_ for round_ in self.ahead if round_ in self.still_on and not all(self.rules.is_in(team, round_) for team in self.teams)), None)

    def loads(self, round_) -> list[int]:
        """How many teams each judge has in this round, the fewest first. Those who can't come don't count."""
        many = dict.fromkeys(self.event.jobs.judges().active(), 0)
        for team, judges in self.judges[round_].items():
            for judge in judges:
                if judge in many and self.rules.is_in(team, round_):
                    many[judge] += 1
        return sorted(many.values())

    @property
    def mark(self) -> str:
        """A short text that is the same only for the same plan."""
        teams = [[team.pk, team.room_id, team.mentor_id, team.mentor_name] for team in self.teams]
        judges = [[round_.pk, team.pk, sorted(judge.pk for judge in some)] for round_ in self.still_on for team, some in self.judges[round_].items()]
        return sha256(json.dumps([teams, judges, self.per_team, self.judges_change]).encode()).hexdigest()[:16]

    @transaction.atomic
    def carry_out(self, *, by) -> None:
        """Make it so. In a round that somebody has begun with, judges only get more teams."""
        Event.objects.select_for_update(no_key=True).get(pk=self.event.pk)  # two people who save at once do it one after the other
        before, rooms, mentors = {team.pk: team for team in self.event.teams.all()}, defaultdict(list), defaultdict(list)
        no_limit = set(self.event.rooms.filter(capacity=None).values_list("pk", flat=True))
        for room in self.rooms:
            if room.pk in no_limit and room.capacity is not None:
                save_room(room)
        for team in self.teams:
            if team.room_id != before[team.pk].room_id:
                rooms[team.room].append(team)
            if (team.mentor_id, team.mentor_name) != (before[team.pk].mentor_id, before[team.pk].mentor_name):
                mentors[team.mentor].append(team)
        for room, teams in rooms.items():
            move_to_room(teams, room)
        for person, teams in mentors.items():
            set_mentor_of_many(teams, person, by=by)
        for round_ in self.still_on:
            pairs = [(judge, team) for team, judges in self.judges[round_].items() for judge in judges]
            (give_only if round_ in self.ahead else give)(round_, pairs, SHARED_OUT, self.rules)
        change_settings(self.event, judges_per_team=self.per_team, judges_change=self.judges_change)

    # --- To look at -----------------------------------------------------------------------------------

    def floors(self) -> list[tuple[str, list[RoomInPlan]]]:
        """[(a floor, its rooms that have teams)]"""
        teams_in = defaultdict(list)
        for team in self.teams:
            teams_in[team.room].append(team)
        used = [room for room in self.rooms if teams_in[room]]
        return [(floor, [self._in_room(room, teams_in[room]) for room in rooms]) for floor, rooms in by_floor(used, self.rooms)]

    def _in_room(self, room, teams) -> RoomInPlan:
        rounds = []
        for round_ in self.rounds:
            there = [team for team in teams if self.rules.is_in(team, round_)]
            rounds.append((round_.name, _shared(there, lambda team: get_text_list(sorted(map(str, self.judges[round_][team])), "and"))))
        if all(judges == rounds[0][1] for _, judges in rounds[1:]):
            rounds = [("", judges) for _, judges in rounds[:1]]
        return RoomInPlan(room, teams, _shared(teams, lambda team: team.mentor_display), rounds)

    @property
    def not_used(self) -> list[Room]:
        """The rooms without teams."""
        used = {team.room for team in self.teams}
        return [room for room in self.rooms if room not in used]

    # --- What is right about it, and what isn't -------------------------------------------------------

    def checks(self) -> list[Check]:
        """The first ones always say how it is, and the others only what is wrong."""
        always = [self._have_a_room()]
        if self.event.has("mentors"):
            always.append(self._have_a_mentor())
        if self.rounds:
            always.append(self._have_judges())
        if walking := self._where_they_are():
            always.append(self._stay_on_a_floor(walking))
        if any(judges for teams in self.judges.values() for judges in teams.values()):
            always += [self._have_as_many()] if self.per_team < self.event.jobs.judges().active().count() else []
            always += [self._stay_in_a_room(), self._may_mark()]
            always += [self._change()] if len(self.rounds) > 1 else []
        return always + [check for check in (self._too_full(), self._no_known_floor(), self._cannot_come(), self._nothing_to_do()) if not check.is_fine]

    def _have_a_room(self) -> Check:
        without, places = [team.name for team in self.teams if not team.room], [room.capacity for room in self.rooms]
        if not without:
            return Check("Every team has a room.")
        if len(without) == len(self.teams):
            return Check("No team has a room yet.", for_nobody=True)
        full = None not in places and sum(places) < len(self.teams)
        why = f" There are only {sum(places)} places for {len(self.teams)} teams: add a room, or let more teams into one." if full else ""
        return Check(f"{counted(len(without), 'team has', 'teams have')} no room.{why}", without)

    @property
    def _placed(self) -> list[Team]:
        """The teams that should have a mentor and judges: those with a room, or all of them while there is none with a room. One that
        doesn't fit in any room is named once, for that."""
        return [team for team in self.teams if team.room] or self.teams

    @property
    def _every_team(self) -> str:
        return "every team" if len(self._placed) == len(self.teams) else "every team with a room"

    def _have_a_mentor(self) -> Check:
        without = [team.name for team in self._placed if not team.mentor_display]
        if without and len(without) == len(self._placed):
            return Check("No team has a mentor yet.", for_nobody=True)
        return Check(f"{counted(len(without), 'team has', 'teams have')} no mentor." if without else capfirst(f"{self._every_team} has a mentor."), without)

    def _have_judges(self) -> Check:
        if self.still_on and not any(judges for round_ in self.still_on for judges in self.judges[round_].values()):
            return Check("No team has a judge yet.", for_nobody=True)
        lacking, everyone = defaultdict(list), list(self.event.jobs.judges().active().select_related("person"))
        for team in self._placed:
            for round_ in self.still_on:
                coming = [judge for judge in self.judges[round_][team] if judge.is_active]
                if len(coming) < self.per_team and self.rules.is_in(team, round_) and self._somebody_could(everyone, team, coming):
                    lacking[team].append(round_.name)
        wanted, every_round = counted(self.per_team, "judge"), " in every round" if len(self.rounds) > 1 else ""
        if not lacking:
            return Check(f"Every judge looks at {self._every_team}{every_round}." if self.per_team >= len(everyone) else
                         capfirst(f"{self._every_team} has {wanted}{every_round}."))
        names = [f"{team.name} ({', '.join(rounds)})" if len(rounds) < len(self.still_on) else team.name for team, rounds in lacking.items()]
        return Check(f"{counted(len(lacking), 'team has', 'teams have')} fewer than {wanted}.", names)

    def _somebody_could(self, everyone, team, judges) -> bool:
        """Whether the team should have more judges than these. Not if all of them look at each team, and the others may not mark it."""
        return len(everyone) < self.per_team or any(judge not in judges and not self.rules.why_never(judge, team) for judge in everyone)

    def _where_they_are(self) -> dict:
        """{a judge or a mentor: the floors on which they have teams}, from all the rounds together."""
        there = defaultdict(set)
        for team in self.teams:
            if team.room and team.room.floor:
                people = {judge.person for teams in self.judges.values() for judge in teams[team]} | ({team.mentor} if team.mentor else set())
                for person in people:
                    there[person].add(team.room.on_floor)
        return there

    def _stay_on_a_floor(self, where_they_are) -> Check:
        walking = [f"{person.display_name} ({get_text_list([floor_name(floor, self.rooms) for floor in sorted(floors)], 'and')})"
                   for person, floors in where_they_are.items() if len(floors) > 1]
        return Check(f"{counted(len(walking), 'person has', 'people have')} to change floors." if walking else "Nobody has to change floors.", sorted(walking))

    def _have_as_many(self) -> Check:
        """Whether every judge has about as many teams as the others."""
        loads = {round_: loads for round_ in self.still_on or self.rounds if any(loads := self.loads(round_))}
        if far := {round_: loads for round_, loads in loads.items() if loads[-1] - loads[0] > ABOUT_AS_MANY}:
            return Check("Some judges have many more teams than others.",
                         [f"{round_}: some have {loads[0]}, and others {counted(loads[-1], 'team')}" for round_, loads in far.items()])
        each = {round_: from_to(loads[0], loads[-1]) for round_, loads in loads.items()}
        if len(set(each.values())) > 1:
            return Check(f"Every judge has about as many teams: {', '.join(f'{many} in {round_}' for round_, many in each.items())}.")
        where = " in every round" if len(each) == len(self.rounds) else f" in {get_text_list([*map(str, each)], 'and')}"
        return Check(f"Every judge has {''.join(set(each.values()))}{where if len(self.rounds) > 1 else ''}.")

    def _stay_in_a_room(self) -> Check:
        """How many judges have teams in more than one room. It counts each round for itself, because other judges may do it in the next one."""
        walking, many, used = defaultdict(lambda: defaultdict(list)), [], 0
        for round_ in self.still_on:
            used = max(used, len({team.room for team in self.teams if team.room and self.rules.is_in(team, round_)}))
            rooms = defaultdict(set)
            for team, judges in self.judges[round_].items():
                for judge in judges if team.room else ():
                    rooms[judge].add(team.room)
            some = {judge: sorted(theirs, key=room_order) for judge, theirs in rooms.items() if len(theirs) > 1}
            many.append(len(some))
            for judge, theirs in some.items():
                walking[judge][get_text_list([str(room) for room in theirs], "and")].append(str(round_))
        if not walking:
            return Check("Every judge stays in one room during a round.")
        there, wanted = self.event.jobs.judges().active().count(), used * self.per_team
        why = f" There {'is' if there == 1 else 'are'} {counted(there, 'judge')}, and {used} rooms with {self.per_team} in each need {wanted}." if there < wanted else ""
        most, alike = max(many), min(many) == max(many)
        when = "during a round" if len(many) == 1 else "in every round" if alike else "in a round"
        says = f"{counted(most, 'judge goes', 'judges go')} from room to room {when}.{why}"
        return Check(says if alike else f"Up to {says}", sorted(f"{judge} ({'; '.join(self._in_rounds(rooms, rounds) for rooms, rounds in theirs.items())})"
                                                                for judge, theirs in walking.items()))

    def _in_rounds(self, rooms: str, rounds: list[str]) -> str:
        """"R101 and R102" for whoever has these rooms in all the rounds, or else "Round 1 and Round 2: R101 and R102"."""
        return rooms if len(rounds) == len(self.still_on) else f"{get_text_list(rounds, 'and')}: {rooms}"

    def _may_mark(self) -> Check:
        wrong = [f"{judge} and {team.name} ({why})" for round_ in self.still_on for team, judges in self.judges[round_].items()
                 for judge in judges if (why := self.rules.why_never(judge, team))]
        return Check(f"{counted(len(set(wrong)), 'judge marks', 'judges mark')} a team that they should not mark." if wrong else
                     "Nobody marks a team that they mentor or are in.", sorted(set(wrong)))

    def _change(self) -> Check:
        """Whether each round has the judges that it should: other ones, or the same."""
        again, others = [], []
        for team in self.teams:
            rounds = [set(self.judges[round_][team]) for round_ in self.rounds if self.judges[round_][team]]
            if sum(map(len, rounds)) > len(set().union(*rounds)):
                again.append(team.name)
            if any(judges != rounds[0] for judges in rounds):
                others.append(team.name)
        if self.judges_change:
            return Check(f"{counted(len(again), 'team meets', 'teams meet')} a judge more than once. Their floor has too few judges for other ones "
                         "in every round." if again else "Every round has other judges.", again)
        return Check(f"{counted(len(others), 'team has', 'teams have')} other judges in one of the rounds." if others else
                     "The same judges stay with a team in every round.", others)

    def _too_full(self) -> Check:
        many = Counter(team.room for team in self.teams)
        return Check("In some rooms there are more teams than fit.", [f"{room} has {many[room]} teams, and {room.capacity} fit" for room in self.rooms
                                                                       if room.capacity is not None and many[room] > room.capacity])

    def _no_known_floor(self) -> Check:
        used = {team.room for team in self.teams}
        return Check("The website can't tell on which floor these rooms are. Then it can't say either who has to change floors.",
                     [room.name for room in self.rooms if not room.floor and room in used])

    def _cannot_come(self) -> Check:
        off = {judge for round_ in self.still_on for judges in self.judges[round_].values() for judge in judges if not judge.is_active}
        return Check("These judges can't come any more, and still have teams.", sorted(map(str, off)))

    def _nothing_to_do(self) -> Check:
        busy = {judge.person_id for teams in self.judges.values() for judges in teams.values() for judge in judges} | {team.mentor_id for team in self.teams}
        jobs = self.event.jobs.active().filter(job__in=[job for job in (EventJob.Job.JUDGE, EventJob.Job.MENTOR) if self.event.has(f"{job}s")])
        idle = {job.person: job.get_job_display().lower() for job in jobs.select_related("person") if job.person_id not in busy}
        return Check(f"{counted(len(idle), 'person has', 'people have')} no team.", sorted(f"{person.display_name} ({job})" for person, job in idle.items()))


def from_to(few, many) -> str:
    """"9 teams", "9 or 10 teams", "3 to 5 teams" or, where some have none, "up to 2 teams"."""
    if few == many or not few:
        return f"{'' if few else 'up to '}{counted(many, 'team')}"
    return f"{few} {'or' if many - few == 1 else 'to'} {many} teams"


def _shared(teams, who_has) -> list[tuple[str, list[Team]]]:
    """[(who, their teams)], in the order of the teams. who_has: the name for a team, or "" for nobody."""
    found = defaultdict(list)
    for team in teams:
        if who := who_has(team):
            found[who].append(team)
    return list(found.items())
