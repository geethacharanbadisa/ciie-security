"""Looking things up about teams: the rules of an event for them, who is in which one, and what they work on."""

import re
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby

from django.db.models import Count, Prefetch, Q, prefetch_related_objects
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.text import capfirst, get_text_list

from events.models import Event
from ops.moments import in_words
from ops.words import counted
from registrations.models import Registration
from spreadsheets.reading import plain

from .models import LINKS, Problem, Team, TeamMember, TeamRules, clean_team_name, own_number, room_order, team_number_order, walking_order, without_number


# --- The rules of an event ----------------------------------------------------------------------


def usual_rules(event) -> dict:
    """What an event starts with, where that is not the same for every kind: only at a hackathon do teams make something that has
    code, and show it in a video."""
    return {"asks_for_code": event.is_hackathon, "asks_for_video": event.is_hackathon}


def rules_of(event) -> TeamRules:
    """The event's own rules for its teams, or the usual ones."""
    return getattr(event, "team_rules", None) or TeamRules(event=event, **usual_rules(event))


def category_names(event) -> list[str]:
    """The categories that the teams of an event can be in; none where the organisers said no to them."""
    rules = rules_of(event)
    return rules.categories if rules.by_category else []


def known_category(event, words) -> str:
    """The category of the event that somebody means, as the event writes it, or "" where it has none like that."""
    theirs = plain(words)
    return next((name for name in category_names(event) if theirs and plain(name) == theirs), "")


def category_by(event, problem) -> str:
    """The category that a team is in because it picked this problem, or "" where that isn't said there."""
    return known_category(event, problem.category) if problem else ""


def size_limits(event) -> tuple[int, int]:
    rules = rules_of(event)
    return rules.smallest, rules.largest


def locked_reason(event) -> str:
    """Why people can't make teams or change their own right now, or "" when they can."""
    if not rules_of(event).people_make_teams:
        return "The organisers have locked teams."
    if event.teams.filter(assignments__isnull=False).exists():
        return "The judges know which teams they mark, so nobody can start or leave one any more."
    return ""


def closed_reason(event) -> str:
    """Why nobody can come into a team any more, or "" while people can. For its judges nothing changes when a team gets one more person,
    so that goes on until the first round begins."""
    locked = locked_reason(event)
    if locked and rules_of(event).people_make_teams:
        return "The first round has begun, so nobody can join a team any more." if event.rounds.filter(opens_at__lte=timezone.now()).exists() else ""
    return locked


# --- Teams and the people in them ---------------------------------------------------------------


def teams_in_order(event) -> list[Team]:
    """The teams of an event, each with its .size: those with a number first, 2 before 10, then the others by name."""
    return sorted(Team.objects.filter(event=event).annotate(size=Count("members")), key=team_number_order)


def fetch_people(teams) -> list[Team]:
    """These teams, with everyone who is in them looked up at once."""
    prefetch_related_objects(teams, Prefetch("members", TeamMember.objects.select_related("registration__person")))
    return teams


def teams_with_people(event) -> list[Team]:
    """The teams of an event in the same order, each with its people, its problem, its room and its mentor."""
    return fetch_people(sorted(Team.objects.filter(event=event).select_related("problem", "room", "idea_by", "mentor"), key=team_number_order))


def what_teams_lack(event) -> dict[str, tuple[str, Callable[[Team], bool]]]:
    """What a team here can still lack: {a key: (how to say it, whether it is so for one of teams_with_people)}."""
    smallest, work = rules_of(event).smallest, work_of(event)
    lacks = {"too_small": ("Too small", lambda team: len(team.members.all()) < smallest)}
    if work.has_problems:
        lacks["no_problem"] = ("No problem statement", lambda team: team.problem_id is None)
    if work.has_ideas:
        lacks["no_idea"] = (f"No {event.idea_word} yet", lambda team: not team.has_idea)
    if categories_of(event):
        lacks["no_category"] = ("No category", lambda team: not plain(team.category))
    if event.has("rooms"):
        lacks["no_room"] = ("No room", lambda team: team.room_id is None)
    if event.has("mentors"):
        lacks["no_mentor"] = ("No mentor", lambda team: not team.mentor_display)
    return lacks


def find_team(event, name) -> Team | None:
    """The team with this name at this event, ignoring case and extra spaces, as the database compares them."""
    name = clean_team_name(name)
    return event.teams.filter(name__iexact=name).first() if name else None


def membership_of(registration) -> TeamMember | None:
    return TeamMember.objects.filter(registration=registration).select_related("team").order_by("pk").first()


def who_speaks_for(teams):
    """One of the people in each of these teams, to write to: whoever leads it or, where nobody does, the first who joined it."""
    members = TeamMember.objects.filter(team__in=teams, registration__status=Registration.Status.CONFIRMED)
    return members.order_by("team_id", "-is_leader", "pk").distinct("team_id")


def not_in_a_team(event):
    """The people who have a place at this event and are in no team."""
    return event.registrations.with_a_place().filter(team_membership=None).select_related("person").order_by("person__full_name")


def own_place(person, slug) -> Registration:
    """The place that someone has at an event with teams, or a 404. A draft is hidden from everyone who takes part in it."""
    return get_object_or_404(
        Registration.objects.select_related("event__kind", "person"), ~Q(event__status=Event.Status.DRAFT),
        event__slug=slug, event__blocks__contains=["teams"], person=person, status=Registration.Status.CONFIRMED,
    )


# --- Mentors ------------------------------------------------------------------------------------


def mentored_teams(event) -> dict[int, list[Team]]:
    """{person: the teams they mentor}, for the mentors of this event who have an account."""
    teams = defaultdict(list)
    for team in sorted(event.teams.exclude(mentor=None), key=team_number_order):
        teams[team.mentor_id].append(team)
    return dict(teams)


def teams_to_mentor(job, *also) -> list[Team]:
    """The teams of this mentor, room by room. also: what else to fetch with each team."""
    teams = job.event.teams.filter(mentor=job.person_id).select_related("room", "problem").prefetch_related(*also)
    return sorted(teams, key=walking_order)


# --- What teams work on -------------------------------------------------------------------------


def problems_of(event) -> list[Problem]:
    """The list of an event, each with how many teams have picked it (.picked)."""
    return list(event.problems.annotate(picked=Count("teams")).prefetch_related("teams").order_by("position", "pk"))


def sorted_into(event, problems) -> dict[str, list[Problem]]:
    """{a category: those of these problems that are in it}, and under "" the ones that are in none. Categories without any are left out."""
    names, parts = {plain(name): name for name in category_names(event)}, defaultdict(list)
    for problem in problems:
        parts[names.get(plain(problem.category), "")].append(problem)
    return {name: parts[name] for name in (*names.values(), "") if name in parts}


BY_NUMBER = re.compile(r"(?:(?:ps|problem)(?: statement)?(?: no| number| id)? ?)?0*(\d+)")


NUMBER_IN_FRONT = re.compile(r"^(?:(?:problem statement|[a-z]{1,8}) ?)?\d+ ")  # of words that spreadsheets.reading.plain has made plain


def problems_meant(problems, text, category="") -> list[Problem]:
    """Those of these problems that somebody can mean: by the title, by the number, or by both ("2. Clean water", "PS-07"). A title may
    stand there without the number that it has on the list, and all of a long one of which the list shows only the beginning. Where more
    than one has this title, the category says which."""
    words = plain(text)
    if not words:
        return []
    both = (words, NUMBER_IN_FRONT.sub("", words))
    found = ([problem for problem in problems if plain(problem.title) == words]
             or [problem for problem in problems if plain(without_number(problem.title)) in both])
    if not found:
        one = _numbered(problems, text, BY_NUMBER.fullmatch(words))
        return [one] if one else [problem for problem in problems if problem.title.endswith("…") and words.startswith(plain(problem.title))][:1]
    in_it = [problem for problem in found if plain(problem.category) == plain(category)]
    return in_it if len(found) > 1 and in_it else found


def _numbered(problems, text, number) -> Problem | None:
    """The one with this number. Where problems have numbers of their own, such as PS-07, those count, and not their places on the list."""
    own = {theirs: problem for problem in problems if (theirs := own_number(problem.title))}
    if found := own.get(own_number(text.strip().upper())):
        return found
    if number and own:
        same = [problem for theirs, problem in own.items() if re.sub(r"\D", "", theirs) == number[1]]
        return same[0] if len(same) == 1 else None
    return next((problem for problem in problems if number and str(problem.position) == number[1]), None)


def what_teams_sent(event) -> list[Team]:
    """Every team with its people. Each has .missing: what it still has to send in, or "" once everything is there."""
    work, teams = work_of(event), teams_with_people(event)
    for team in teams:
        team.missing = work.missing_from(team, "the") if team.has_idea else f"the {event.idea_word}"
    return teams


def problems_are_out(event) -> bool:
    """Whether everybody may see the list. Until then only the organisers do."""
    starts = rules_of(event).problems_from
    return starts is None or starts <= timezone.now()


def last_moment(event):
    """Until when teams can pick a problem and send in their idea, or change them."""
    return rules_of(event).ideas_until or event.ends_at


def ideas_closed(event) -> str:
    """Why teams can't pick a problem or send in their idea right now, or "" while they can."""
    if event.status == Event.Status.CANCELLED:
        return "This event was cancelled."
    ends = last_moment(event)
    return "" if timezone.now() <= ends else f"The last moment for this was {in_words(ends)}. Ask the organisers if something has to change."


@dataclass
class Work:
    """What the teams of an event work on, and what one can still do about it."""

    has_problems: bool  # there is a list to pick from
    has_ideas: bool  # they send in an idea
    can_pick: bool  # a problem, or another one
    can_send: bool  # an idea, or a change to it
    until: datetime  # the last moment for both
    problems_from: datetime | None  # when the problems come, while nobody sees them yet
    ideas_from: datetime | None  # when they can send something in, while they can't yet
    has_categories: bool  # they pick one with their idea
    links: list[str]  # which web addresses they give, as teams.models.LINKS calls the fields
    more_links: list[str]  # and what else they can give one of, such as their website
    closed: str  # why a team can't change either of them, if it could before; not said after the event

    @property
    def is_asked(self) -> bool:
        return self.has_problems or self.has_ideas

    @property
    def links_in_words(self) -> str:
        """In a sentence, like: your slides, your code and a short video."""
        return self._in_words(self.links, "your")

    @staticmethod
    def _in_words(links, whose) -> str:
        words = {"link": f"{whose} slides", "code_link": f"{whose} code", "video_link": "a short video"}
        return get_text_list([words[name] for name in links], "and")

    @property
    def needed(self) -> list[str]:
        """What belongs to the idea of a team, as its fields are called: the category and the links that are asked. Slides can stay away."""
        return ["category"] * self.has_categories + [name for name in self.links if name != "link"]

    def missing_from(self, team, whose="your") -> str:
        """What a team that sent in its project still has to give, like: the links to your code and a short video."""
        if not team.has_idea:
            return ""
        left = [name for name in self.needed if not getattr(team, name)]
        links, missing = [name for name in left if name in LINKS], [f"{whose} category"] if "category" in left else []
        if links:
            missing.append(f"the link{'s' if len(links) > 1 else ''} to {self._in_words(links, whose)}")
        return " and ".join(missing)


def links_asked(event) -> list[str]:
    """Which web addresses the teams of an event give with their idea."""
    rules = rules_of(event)
    asked = {"link": True, "code_link": rules.asks_for_code, "video_link": rules.asks_for_video}
    return [name for name in LINKS if asked[name]]


def work_of(event) -> Work:
    has_problems, has_ideas = event.has("problems") and event.problems.exists(), event.has("ideas")
    are_out, closed, until = problems_are_out(event), ideas_closed(event), last_moment(event)
    # A hackathon is where the teams make what they send in, so they do that from its start on, unless it has to be there before.
    too_early = has_ideas and not closed and event.is_hackathon and timezone.now() < event.starts_at < until
    return Work(
        has_problems=has_problems, has_ideas=has_ideas,
        can_pick=has_problems and are_out and not closed, can_send=has_ideas and not closed and not too_early, until=until,
        problems_from=None if are_out or closed or not has_problems else rules_of(event).problems_from,
        ideas_from=event.starts_at if too_early else None, has_categories=has_ideas and bool(category_names(event)),
        links=links_asked(event) if has_ideas else [], more_links=rules_of(event).more_links if has_ideas else [],
        closed=closed if (has_problems or has_ideas) and not event.is_over else "",
    )


# --- Parts of an event that can each have a winner ----------------------------------------------


def categories_of(event) -> dict[str, list[Team]]:
    """{a category: its teams}: first those that the teams pick from, then any other that an organiser or a sheet gave a team. One that
    was typed in several ways ("health", "Health ") is there once, called as the rules say it or else as most of its teams have it."""
    named, typed, teams = {plain(name): name for name in category_names(event)}, defaultdict(Counter), defaultdict(list)
    for team in event.teams.exclude(category="").order_by("name"):
        if key := plain(team.category):
            typed[key][team.category] += 1
            teams[key].append(team)
    others = {key: spellings.most_common(1)[0][0] for key, spellings in sorted(typed.items()) if key not in named}
    return {name: teams[key] for key, name in {**named, **others}.items()}


def picked_by(event) -> dict[str, list[Team]]:
    """{a problem of the list: the teams that picked it}"""
    return {problem.title: list(problem.teams.all()) for problem in event.problems.prefetch_related("teams")}


# --- Rooms --------------------------------------------------------------------------------------


def why_not_there(teams, room) -> str:
    """Why these teams don't fit into this room together, or ""."""
    there = room.teams.exclude(pk__in=[team.pk for team in teams]).count()
    if room.capacity is None or there + len(teams) <= room.capacity:
        return ""
    if len(teams) == 1:
        return f"{room.name} already has {there} of {room.capacity} teams."
    return f"{room.name} holds {counted(room.capacity, 'team')}; {there} {'is' if there == 1 else 'are'} already there and you picked {len(teams)}."


def floor_name(on_floor, rooms) -> str:
    """"floor 2", or "block R, floor 2" where these rooms are in more than one block. on_floor: as Room.on_floor says it."""
    (block, floor), blocks = on_floor, {room.block for room in rooms if room.block}
    return ", ".join(([f"block {block}"] if block and (len(blocks) > 1 or not floor) else []) + ([f"floor {floor}"] if floor else [])) or "an unknown floor"


def by_floor(rooms, every_room=None) -> list[tuple[str, list]]:
    """[("Floor 2", its rooms)], in the order in which somebody walks past them. every_room: where only some of an event's rooms are
    asked for, so that a floor has the same name everywhere."""
    return [(capfirst(floor_name(on_floor, every_room or rooms)), list(there))
            for on_floor, there in groupby(sorted(rooms, key=room_order), key=lambda room: room.on_floor)]


@dataclass(frozen=True)
class Space:
    """How many teams fit in the rooms of an event."""

    rooms: int
    no_limit: int  # so many of the rooms take as many teams as like
    places: int  # so many teams fit in the others, all together
    teams: int

    @property
    def missing(self) -> int:
        """So many teams find no place."""
        return 0 if self.no_limit else max(self.teams - self.places, 0)

    @property
    def in_words(self) -> str:
        places = f"Places for {counted(self.places, 'team')}"
        if self.no_limit:
            return "No room has a limit yet." if self.no_limit == self.rooms else f"{places}, and {counted(self.no_limit, 'room')} without a limit."
        if self.missing:
            return f"{places}: {self.missing} too few for {counted(self.teams, 'team')}."
        return f"{places}, and {counted(self.teams, 'team needs', 'teams need')} one." if self.teams else f"{places}."


def space_in(event) -> Space:
    sizes = list(event.rooms.values_list("capacity", flat=True))
    known = [size for size in sizes if size is not None]
    return Space(len(sizes), len(sizes) - len(known), sum(known), event.teams.count())


# --- What is recorded for a team ----------------------------------------------------------------


def is_used(team) -> bool:
    """Judges, marks, attendance or a decision of a round are recorded for it: it is never deleted by itself."""
    return team.assignments.exists() or team.presences.exists() or team.attendance.exists() or team.outcomes.exists()


def named_after(team, person) -> bool:
    """The team's name is only this person's name, email or KL ID: a team that was made up for one person."""
    return clean_team_name(team.name).lower() in {clean_team_name(v).lower() for v in (person.full_name, person.email, person.student_id) if v}
