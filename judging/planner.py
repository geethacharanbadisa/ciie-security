"""Making a plan of who goes where: a room for every team, somebody who mentors it, and its judges in every round, all in one go.

The teams come first. They get rooms on as few floors as they fit on. Then everyone who mentors or judges gets one floor, and only
teams that are there: so nobody has to change floors between two rounds. What is there already can stay. Then only what is missing
is added, as close as possible to what the same people do already.

Nothing is saved here. An organiser looks at the plan first (plan.py says what is wrong with it), and Plan.carry_out makes it so.
"""

import random
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import groupby, islice
from math import ceil

from access.models import EventJob
from teams.models import Team, room_order

from .plan import ABOUT_AS_MANY, JUDGES, MENTORS, ROOMS, Plan
from .sharing import cheapest, in_parts, joined, linked, spread, stretches

# What it costs to give judges a team that they never mark, or one that they mark in another round too when each round has other judges.
NEVER, AGAIN = 10 ** 6, 10 ** 3
MANY = 1.5  # a mentor gets no more than this many times as many teams as the others


@dataclass(frozen=True)
class Wishes:
    """What the organisers choose for a plan."""

    per_team: int = 2  # how many judges look at each team
    judges_change: bool = False  # every round has other judges, instead of the same ones all the time
    who_mentors: str = MENTORS  # the teams without a mentor get one of the MENTORS or of the JUDGES. "": they get none
    keep: frozenset[str] = frozenset({ROOMS, MENTORS, JUDGES})  # what stays as it is, where it is there
    most: int | None = None  # how many teams fit in a room that has no number of its own. None: all of them
    mix: int = 0  # another number deals the people out in another way, and the same one always makes the same plan


def make_plan(event, wishes: Wishes) -> Plan:
    plan = Plan(event)
    _Planner(plan, wishes).fill()
    return plan


class _Planner:
    """A plan in the making. Whatever can be dealt out all at once is, and the teams that lack something after that get it one by one."""

    def __init__(self, plan, wishes):
        self.plan, self.wishes, self.chance = plan, wishes, random.Random(wishes.mix)
        plan.per_team, plan.judges_change = wishes.per_team, wishes.judges_change
        jobs = list(plan.event.jobs.active().select_related("person").order_by("pk"))
        self.chance.shuffle(jobs)
        self.judges = [job for job in jobs if job.job == EventJob.Job.JUDGE]
        mentors = [job for job in jobs if job.job == EventJob.Job.MENTOR]
        self.mentors = {MENTORS: mentors, JUDGES: self.judges}.get(wishes.who_mentors, [])
        self.floors = defaultdict(set)  # {person: the floors on which they have something to do}

    def fill(self) -> None:
        plan, keep = self.plan, self.wishes.keep
        for room in plan.rooms:
            room.capacity = self.wishes.most if room.capacity is None else room.capacity
        out = set(plan.too_many if ROOMS in keep else plan.teams)
        for team in plan.teams:
            if team in out:
                team.room = None
            if MENTORS not in keep and self.mentors:
                team.mentor, team.mentor_name = None, ""
        for round_ in plan.ahead:
            for team, judges in plan.judges[round_].items():
                stay = JUDGES in keep and (ROOMS not in keep or team not in out)  # whoever goes to another room alone meets the judges there
                judges[:] = [judge for judge in judges if stay and judge.is_active and plan.rules.is_in(team, round_)]
        if not any(team.room for team in plan.teams):
            if all(map(self._is_empty, plan.rounds)):
                self._deal_rooms()
            else:
                self._rooms_by_judges()
        self._add_rooms()
        self._note_floors()
        at_work = self._over_the_floors(self.judges, plan.teams, self.wishes.per_team) if any(map(self._is_empty, plan.ahead)) else []
        if self.mentors:
            self._deal_mentors(at_work)
            self._add_mentors()
        for round_ in plan.still_on:
            if self._is_empty(round_):
                like = [other for other in plan.rounds if not self._is_empty(other)]
                if like and not self.wishes.judges_change:
                    self._take_over(round_, like[-1])
                else:
                    self._deal_judges(round_, at_work)
            self._add_judges(round_)

    def _note_floors(self) -> None:
        for team in self.plan.teams:
            if team.room:
                people = {team.mentor_id} | {judge.person_id for teams in self.plan.judges.values() for judge in teams[team]}
                for person in people:
                    self.floors[person].add(team.room.on_floor)

    # --- Rooms --------------------------------------------------------------------------------------

    def _places(self, *rooms) -> int:
        """How many teams fit there."""
        return sum(len(self.plan.teams) if room.capacity is None else room.capacity for room in rooms)

    def _deal_rooms(self) -> None:
        """All the teams by their number, on as few floors as they fit on. Every group of judges finds its share of the teams there, in a
        room of its own if there are enough rooms for that many teams. If there aren't, big rooms are for more than one group."""
        teams, floors = self.plan.teams, _by_floor(self.plan.rooms, lambda room: room)
        groups = len(self.judges) // self.wishes.per_team or len(self.plan.rooms)

        def shares(rooms) -> int:
            """For how many groups the teams fit here."""
            return self._places(*rooms) * groups // max(len(teams), 1)

        def alone(rooms) -> int:
            """How many groups can have a room of their own here."""
            enough = max(ceil(len(teams) / groups) - ABOUT_AS_MANY, 1)
            return min(sum(self._places(room) >= enough for room in rooms), shares(rooms))

        fits, chosen = alone if sum(map(alone, floors)) >= groups else shares, []
        for floor in sorted(floors, key=fits, reverse=True):
            if sum(map(fits, chosen)) < groups or sum(self._places(*rooms) for rooms in chosen) < len(teams):
                chosen.append(floor)
        chosen.sort(key=floors.index)
        works, most = [max(many, 1) for many in spread(groups, [max(fits(floor), 1) for floor in chosen])], [self._places(*floor) for floor in chosen]
        for rooms, many, some in zip(chosen, works, self._share_teams(spread(len(teams), works, most=most), most)):
            _put(some, rooms, self._fill(rooms, len(some), many))

    def _fill(self, rooms, teams, groups) -> list[int]:
        """How many teams go to each room of a floor. With judges, their groups need as few rooms as possible. Without, the rooms are as
        full as each other."""
        sizes = {room: self._places(room) for room in rooms}
        if not self.judges:
            return spread(teams, [*sizes.values()], most=[*sizes.values()])
        orders = [rooms, sorted(rooms, key=sizes.get, reverse=True)]  # small rooms can be anywhere on the floor
        ways = [(order, stretches([sizes[room] for room in order], teams, groups, ABOUT_AS_MANY)) for order in orders]
        order, found = min(ways, key=lambda way: sum(end - first - 1 for first, end, *_ in way[1]))
        filled = {}
        for first, end, _, share in found:
            there = order[first:end]
            filled |= dict(zip(there, spread(share, [1] * len(there), most=[sizes[room] for room in there])))
        return [filled.get(room, 0) for room in rooms]

    def _share_teams(self, sizes, most) -> list[list[Team]]:
        """The teams for each floor: about so many on each, and never more than fit. Those with the same mentor stay together where
        that is possible."""
        families, floors, left = defaultdict(list), [[] for _ in sizes], list(sizes)
        for team in self.plan.teams:
            families[team.mentor_display or team].append(team)
        for family in sorted(families.values(), key=len, reverse=True):
            whole = next((n for n, free in enumerate(left) if free >= len(family)), None)
            if whole is None:
                roomy = [n for n, floor in enumerate(floors) if most[n] - len(floor) >= len(family)]
                whole = max(roomy, key=left.__getitem__, default=None)
            for team in family:
                n = whole if whole is not None else next((n for n, free in enumerate(left) if free > 0), None)
                if n is not None:
                    floors[n].append(team)
                    left[n] -= 1
        return floors

    def _rooms_by_judges(self) -> None:
        """Rooms for teams that have judges already. All that a judge marks in one round goes to one room, and whatever a person does
        at all to one floor, as far as that fits. The teams that belong to most others get their rooms first."""
        judges, by_round, by_person = self.plan.judges, defaultdict(list), defaultdict(list)
        for round_, teams in judges.items():
            for team, some in teams.items():
                for judge in some:
                    by_round[round_, judge].append(team)
                    by_person[judge.person_id].append(team)
        for team in self.plan.teams:
            if team.mentor_id:
                by_person[team.mentor_id].append(team)
        free = {room: self._places(room) for room in self.plan.rooms}
        with_people = {team for teams in by_person.values() for team in teams}
        in_one_room = {team: group for group in linked(self.plan.teams, by_round.values()) for team in group}
        floors, used = _by_floor(self.plan.rooms, lambda room: room), set()

        def places(rooms) -> int:
            return sum(free[room] for room in rooms)

        for flock in sorted(linked([team for team in self.plan.teams if team in with_people], by_person.values()), key=len, reverse=True):
            floors.sort(key=lambda rooms: (places(rooms) < len(flock), used.isdisjoint(rooms), -places(rooms)))
            here = floors[:1] if places(floors[0]) >= len(flock) else floors
            groups = {id(in_one_room[team]): in_one_room[team] for team in flock}
            for group in sorted(groups.values(), key=len, reverse=True):
                whole = next(filter(None, ([room for room in rooms if free[room] >= len(group)] for rooms in here)), [])
                if whole:  # an empty room that is just big enough, or else where most is free
                    rooms = [min(whole, key=lambda room: (room in used, -free[room] if room in used else free[room]))]
                else:  # as few rooms as it takes
                    rooms, some = [], [room for rooms in here for room in sorted(rooms, key=free.get, reverse=True) if free[room]]
                    while some and places(rooms) < len(group):
                        rooms.append(some.pop(0))
                sizes = spread(len(group), [1] * len(rooms), most=[free[room] for room in rooms])
                _put(group, rooms, sizes)
                used.update(rooms)
                for room, size in zip(rooms, sizes):
                    free[room] -= size

    def _add_rooms(self) -> None:
        """A room for each team that has none, if any is free: on the floor of its mentor, on one with other teams, and with them, where
        most is still free."""
        teams_in, floors = Counter(team.room for team in self.plan.teams if team.room), defaultdict(set)
        for team in self.plan.teams:
            if team.room:
                floors[team.mentor_id].add(team.room.on_floor)
        in_use = set().union(*floors.values())

        def order(room) -> tuple:
            theirs = floors[team.mentor_id] if team.mentor_id else ()
            full = teams_in[room] / room.capacity if room.capacity else 0
            return bool(theirs) and room.on_floor not in theirs, room.on_floor not in in_use, not teams_in[room], full, teams_in[room]

        for team in self.plan.teams:
            free = [room for room in self.plan.rooms if room.capacity is None or teams_in[room] < room.capacity]
            if team.room is None and free:
                team.room = min(free, key=order)
                teams_in[team.room] += 1
                in_use.add(team.room.on_floor)

    # --- People, each on one floor ------------------------------------------------------------------

    def _over_the_floors(self, people, teams, each=1) -> list[tuple[list[Team], list[EventJob]]]:
        """[(the ones of these teams that are on a floor, who works there)]. Whoever has something to do on a floor stays there. The
        others go to where the most teams are waiting for each of them, so many at a time. With too few people for all the floors, a
        few go together."""
        floors = _by_floor([team for team in teams if team.room], lambda team: team.room)
        floors = joined(floors, len(people) // each)
        of_floor, there, free = [{team.room.on_floor for team in teams} for teams in floors], [[] for _ in floors], []
        for job in people:
            n = next((n for n, names in enumerate(of_floor) if names & self.floors[job.person_id]), None)
            (free if n is None else there[n]).append(job)
        for job in free if floors else ():
            n = min(range(len(floors)), key=lambda n: (len(there[n]) >= each, len(there[n]) % each == 0, len(there[n]) / len(floors[n])))
            there[n].append(job)
            self.floors[job.person_id] |= of_floor[n]
        return list(zip(floors, there))

    # --- Mentors ------------------------------------------------------------------------------------

    def _may_mentor(self, job, team) -> bool:
        return not any(judge.person_id == job.person_id for teams in self.plan.judges.values() for judge in teams[team])

    def _let_mentor(self, job, team) -> None:
        team.mentor, team.mentor_name = job.person, ""
        self.floors[job.person_id].add(team.room.on_floor)

    def _deal_mentors(self, at_work) -> None:
        """Each mentor who has no team gets a few that are next to each other. Best are some that one group of judges will mark
        together (at_work: the judges of each floor), because then the mentor can still judge in all the other groups. But that is no
        reason to give somebody many more teams than the others."""
        busy, most = {team.mentor_id for team in self.plan.teams}, ceil(MANY * len(self.plan.teams) / len(self.mentors))
        free, waiting = [job for job in self.mentors if job.person_id not in busy], [team for team in self.plan.teams if not team.mentor_display]
        parts_of_judges = [part for teams, judges in at_work for part in self._parts(teams, judges)]
        group_of = {team: n for n, part in enumerate(parts_of_judges) for team in part}
        for teams, mentors in self._over_the_floors(free, waiting):
            if not mentors:
                continue
            in_order, average = sorted(teams, key=lambda team: group_of.get(team, 0)), len(teams) / len(mentors)
            parts = in_parts(_one_after_another(in_order, lambda team: group_of.get(team, team.room)), len(mentors), int((MANY - 1) * average))
            costs = [[sum(NEVER for team in part if not self._may_mentor(job, team)) for job in mentors] for part in parts]
            for part, n in zip(parts, cheapest(costs)):
                for team in part[:most]:
                    if self._may_mentor(mentors[n], team):
                        self._let_mentor(mentors[n], team)

    def _add_mentors(self) -> None:
        """A mentor for each team that has none: somebody from its floor, and whoever has the fewest teams."""
        many = Counter(team.mentor_id for team in self.plan.teams)
        rooms = {(team.mentor_id, team.room) for team in self.plan.teams}
        for team in self.plan.teams:
            allowed = [job for job in self.mentors if self._may_mentor(job, team)]
            if team.room is None or team.mentor_display or not allowed:
                continue
            job = min(allowed, key=lambda job: (self._changes_floors(job, team), many[job.person_id], (job.person_id, team.room) not in rooms))
            self._let_mentor(job, team)
            many[job.person_id] += 1
            rooms.add((job.person_id, team.room))

    def _changes_floors(self, job, team) -> bool:
        """Whether they would have to, for this team."""
        there = self.floors[job.person_id]
        return bool(there) and team.room.on_floor not in there

    # --- Judges -------------------------------------------------------------------------------------

    def _is_empty(self, round_) -> bool:
        return not any(self.plan.judges[round_].values())

    def _take_over(self, round_, like) -> None:
        """The teams have the same judges as in this other round."""
        for team, judges in self.plan.judges[like].items():
            if self.plan.rules.is_in(team, round_):
                self.plan.judges[round_][team] += [judge for judge in judges if judge.is_active]

    def _known(self, round_) -> set[tuple[int, Team]]:
        """{(a judge, a team that they mark in another round)}"""
        return {(judge.pk, team) for other, teams in self.plan.judges.items() if other != round_ for team, judges in teams.items() for judge in judges}

    def _parts(self, teams, judges) -> list[list[Team]]:
        """The teams of a floor, cut into a part for each group of its judges, so that as few groups as possible go from room to room."""
        rooms, many = _one_after_another(teams, lambda team: team.room), max(len(judges) // self.wishes.per_team, 1)
        by_size = sorted(rooms, key=lambda some: (room_order(some[0].room)[:3], -len(some)))  # small rooms can be anywhere on the floor
        ways = [in_parts(lists, many, ABOUT_AS_MANY) for lists in (rooms, by_size)]
        return min(ways, key=lambda parts: sum(len({team.room for team in part}) for part in parts))

    def _deal_judges(self, round_, at_work) -> None:
        """On each floor the judges work in groups of as many as look at a team, and each group has a room or a part of one. Who is in
        which group is dealt out anew in every round: so that nobody gets a team that they never mark, or one that they know."""
        never, known, per_team = self.plan.rules.why_never, self._known(round_), self.wishes.per_team
        for teams, judges in at_work:
            parts = self._parts([team for team in teams if self.plan.rules.is_in(team, round_)], judges)
            if not judges or not parts:
                continue
            more = spread(len(judges) % per_team if len(judges) // per_team == len(parts) else 0, [len(part) for part in parts])
            seats = [part for part, extra in zip(parts, more) for _ in range(per_team + extra)]
            seats += [[]] * (len(judges) - len(seats))  # more groups than teams: some have this round off
            costs = [[sum(NEVER * bool(never(judge, team)) + AGAIN * ((judge.pk, team) in known) for team in part) + self.chance.randrange(10)
                      for part in seats] for judge in judges]
            for judge, n in zip(judges, cheapest(costs)):
                for team in seats[n]:
                    if not never(judge, team):
                        self.plan.judges[round_][team].append(judge)

    def _add_judges(self, round_) -> None:
        """Judges for each team that has too few. Where the same ones stay all the time, whoever marks it in another round comes first.
        Then it is whoever stays on their floor, and in their room."""
        marked, known, change = self.plan.judges[round_], self._known(round_), self.wishes.judges_change
        rooms, many, partners = defaultdict(set), Counter(), defaultdict(set)

        def note(judge, team) -> None:
            rooms[judge.pk].add(team.room)
            many[judge.pk] += 1
            for other in marked[team]:
                partners[judge.pk].add(other.pk)
                partners[other.pk].add(judge.pk)

        def order(judge) -> tuple:
            knows_it, two_rooms = (judge.pk, team) in known, bool(rooms[judge.pk]) and team.room not in rooms[judge.pk]
            return (not change and not knows_it, self._changes_floors(judge, team), two_rooms, not two_rooms and not rooms[judge.pk],
                    change and knows_it, bool(there) and not there & partners[judge.pk], many[judge.pk])

        for team, judges in marked.items():
            for judge in judges:
                note(judge, team)
        teams = [team for team in self.plan.teams if team.room and self.plan.rules.is_in(team, round_)]
        for team in sorted(teams, key=lambda team: room_order(team.room)):
            while len(marked[team]) < self.wishes.per_team:
                there = {judge.pk for judge in marked[team]}
                free = [judge for judge in self.judges if judge.pk not in there and not self.plan.rules.why_never(judge, team)]
                if not free:
                    break
                judge = min(free, key=order)
                marked[team].append(judge)
                note(judge, team)
                self.floors[judge.person_id].add(team.room.on_floor)


def _put(teams, rooms, sizes) -> None:
    """The teams go to these rooms one after another, so many to each."""
    rest = iter(teams)
    for room, size in zip(rooms, sizes):
        for team in islice(rest, size):
            team.room = room


# --- Things in the order in which somebody walks past them -------------------------------------------


def _by_floor(things, room_of) -> list[list]:
    """These rooms or teams in one list for each floor. room_of: the room that a thing is in."""
    return _one_after_another(sorted(things, key=lambda thing: room_order(room_of(thing))), lambda thing: room_of(thing).on_floor)


def _one_after_another(things, what) -> list[list]:
    """These in one list for each room, or for whatever else "what" says of a thing. The same comes one after another already."""
    return [list(some) for _, some in groupby(things, key=what)]
