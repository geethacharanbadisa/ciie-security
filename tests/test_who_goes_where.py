"""Who goes where: a room, a mentor and judges for every team in one go, so that nobody has to change floors. First the plans, then
saving one, and then the pages."""

import re
from datetime import timedelta
from html import unescape

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from access.models import EventJob
from access.services import change_job, give_job
from judging.allocation import pass_on
from judging.models import Assignment, RubricSettings
from judging.plan import JUDGES, MENTORS, ROOMS, Plan
from judging.planner import Wishes, make_plan
from judging.rubric import decide
from judging.selectors import many_change_floors
from teams.models import Room, Team
from teams.selectors import floor_name
from teams.services import set_mentor
from tests.marking import give, give_marks, give_teams, make_round
from tests.reading import words

pytestmark = pytest.mark.django_db
Job = EventJob.Job
ANEW = frozenset()  # nothing stays as it is
NINE_ROOMS = [f"R{floor}0{number}" for floor in (1, 2, 3) for number in (1, 2, 3)]


@pytest.fixture
def make_hackathon(make_event, make_person):
    """A hackathon with rooms on a few floors, where nothing is given out yet. Its faculty members judge, and they mentor too. rooms: their
    names, for "fit" teams each, or {a name: how many teams fit there}."""

    def make(teams=24, faculty=12, rooms=NINE_ROOMS, fit=4, rounds=("Round 1", "Round 2"), **details):
        event = make_event(kind="hackathon", title="Autumn Hackathon", **details)
        Team.objects.bulk_create(Team(event=event, name=f"Team {n}", number=str(n)) for n in range(1, teams + 1))
        for name in rooms:
            Room.objects.create(event=event, name=name, capacity=rooms[name] if isinstance(rooms, dict) else fit)
        for n in range(1, faculty + 1):
            person = make_person(full_name=f"Prof. {n:02}")
            give_job(event, person, Job.JUDGE)
            give_job(event, person, Job.MENTOR)
        for name in rounds:
            make_round(event, name, opens_at=None, closes_at=None)
        return event

    return make


def wrong(plan) -> list[str]:
    """What isn't right about a plan, in words."""
    return [check.says for check in plan.checks() if not check.is_fine]


def floors_of(plan) -> dict:
    """{a person: the floors on which they have something to do}"""
    found = {}
    for team in plan.teams:
        for person in {team.mentor_id, *(judge.person_id for teams in plan.judges.values() for judge in teams[team])}:
            found.setdefault(person, set()).add(team.room.on_floor)
    return found


# --- A plan of everything -------------------------------------------------------------------------------


@pytest.mark.parametrize("judges_change", [False, True])
def test_everything_in_one_go(make_hackathon, judges_change):
    rooms = [f"R{floor}0{number}" for floor in (1, 2) for number in (1, 2, 3, 4)]
    event = make_hackathon(teams=32, faculty=16, rooms=rooms, rounds=("Round 1", "Round 2", "Round 3"))
    plan = make_plan(event, Wishes(judges_change=judges_change))
    assert wrong(plan) == [] and all(len(floors) == 1 for floors in floors_of(plan).values())
    assert [check.says for check in plan.checks()] == [
        "Every team has a room.", "Every team has a mentor.", "Every team has 2 judges in every round.", "Nobody has to change floors.",
        "Every judge has 4 teams in every round.", "Every judge stays in one room during a round.", "Nobody marks a team that they mentor or are in.",
        "Every round has other judges." if judges_change else "The same judges stay with a team in every round."]
    for team in plan.teams:
        rounds = [{judge.person_id for judge in plan.judges[round_][team]} for round_ in plan.rounds]
        assert all(len(judges) == 2 and team.mentor_id not in judges for judges in rounds)
        assert len(set.union(*rounds)) == (6 if judges_change else 2)
    loads = [sum(judge in judges for judges in plan.judges[plan.rounds[0]].values()) for judge in event.jobs.judges()]
    assert loads == [4] * 16  # everybody marks as many teams
    assert not Team.objects.exclude(room=None, mentor=None).exists() and not Assignment.objects.exists()  # and nothing is saved


def test_the_same_number_makes_the_same_plan(make_hackathon):
    event = make_hackathon()
    first, again, other = (make_plan(event, Wishes(mix=mix)).mark for mix in (0, 0, 1))
    assert first == again != other


def test_no_more_floors_than_it_takes(make_hackathon):
    plan = make_plan(make_hackathon(teams=8, faculty=4), Wishes())
    assert len({team.room.on_floor for team in plan.teams}) == 1 and wrong(plan) == []
    assert len({team.room for team in plan.teams}) == 2  # a room for each two judges
    assert [room.name for room in plan.not_used] == [name for name in NINE_ROOMS if name not in {team.room.name for team in plan.teams}]


def test_the_teams_come_by_their_numbers(make_hackathon):
    plan = make_plan(make_hackathon(teams=12, faculty=6), Wishes())
    assert [[team.name for team in room.teams] for _, rooms in plan.floors() for room in rooms] == [
        [f"Team {n}" for n in some] for some in (range(1, 5), range(5, 9), range(9, 13))]


def test_with_fewer_judges_than_rooms_they_stay_on_the_floor(make_hackathon):
    event = make_hackathon(teams=36, faculty=12)  # nine rooms are full, and there are only six pairs
    plan = make_plan(event, Wishes())
    assert wrong(plan) == ["12 judges go from room to room in every round. There are 12 judges, and 9 rooms with 2 in each need 18."]
    assert all(len(floors) == 1 for floors in floors_of(plan).values())
    loads = [sum(judge in judges for judges in plan.judges[plan.rounds[0]].values()) for judge in event.jobs.judges()]
    assert loads == [6] * 12


def test_rooms_without_a_number_of_their_own(make_hackathon):
    event = make_hackathon(teams=20, faculty=4, fit=None, rooms=["R101", "R102", "R201"])
    assert {len(room.teams) for _, rooms in make_plan(event, Wishes()).floors() for room in rooms} == {10}  # two pairs, two rooms
    plan = make_plan(event, Wishes(most=7))
    assert sorted(len(room.teams) for _, rooms in plan.floors() for room in rooms) == [6, 7, 7]
    plan.carry_out(by=None)
    assert set(event.rooms.values_list("capacity", flat=True)) == {7}


def teams_in(plan) -> dict:
    """{the name of a room: how many teams the plan puts there}"""
    return {row.room.name: len(row.teams) for _, rooms in plan.floors() for row in rooms}


def test_classrooms_of_different_sizes(make_hackathon):
    sizes = {"R101": 4, "R102": 10, "R103": 6, "R104": 8, "R105": 4, "R201": 12, "R202": 5, "R203": 7, "R204": 4, "R205": 6}
    plan = make_plan(make_hackathon(teams=48, faculty=20, rooms=sizes, fit=None), Wishes())
    assert wrong(plan) == [] and all(len(floors) == 1 for floors in floors_of(plan).values())
    assert sum(teams_in(plan).values()) == 48 and all(many <= sizes[name] for name, many in teams_in(plan).items())
    assert plan.loads(plan.rounds[0])[-1] - plan.loads(plan.rounds[0])[0] <= 2


def test_a_hall_is_for_more_than_one_group_of_judges(make_hackathon):
    sizes = {"C001": 30, "R101": 4, "R102": 4, "R103": 4, "R201": 4, "R202": 4, "R203": 4}
    plan = make_plan(make_hackathon(teams=30, faculty=12, rooms=sizes), Wishes())
    assert teams_in(plan) == {"C001": 30} and wrong(plan) == []  # six pairs with five teams each, all of them in the hall
    assert plan.loads(plan.rounds[0]) == [5] * 12


def test_small_rooms_next_to_each_other_are_for_one_group(make_hackathon):
    sizes = {name: 3 for name in ("R101", "R102", "R103", "R104", "R105", "R106")}
    plan = make_plan(make_hackathon(teams=18, faculty=6, rooms=sizes, rounds=("Round 1",)), Wishes())
    round_ = plan.rounds[0]
    rooms = {tuple(sorted({team.room.name for team in plan.teams if judge in plan.judges[round_][team]})) for judge in plan.event.jobs.judges()}
    assert rooms == {("R101", "R102"), ("R103", "R104"), ("R105", "R106")} and plan.loads(round_) == [6] * 6


def test_a_late_team_goes_where_most_is_still_free(make_hackathon):
    event = make_hackathon(teams=9, faculty=0, rooms={"R101": 5, "R102": 12}, rounds=())
    for team, name in zip(event.teams.all(), ["R101"] * 3 + ["R102"] * 6):
        team.room = event.rooms.get(name=name)
        team.save()
    Team.objects.create(event=event, name="Late", number="10")
    assert teams_in(make_plan(event, Wishes())) == {"R101": 3, "R102": 7}  # half of the big one is still free


def test_without_judges_the_rooms_are_as_full_as_each_other(make_hackathon):
    plan = make_plan(make_hackathon(teams=30, faculty=0, rooms={"R101": 20, "R102": 10, "R103": 10}, rounds=()), Wishes())
    assert teams_in(plan) == {"R101": 15, "R102": 8, "R103": 7}


def test_only_rooms_while_there_are_no_judges_and_mentors(make_hackathon):
    event = make_hackathon(faculty=0, rounds=())
    plan = make_plan(event, Wishes())
    assert plan.given_out == {ROOMS: 24, MENTORS: 0, JUDGES: 0} and wrong(plan) == ["No team has a mentor yet."]


def test_the_judges_can_be_the_mentors(make_hackathon):
    event = make_hackathon()
    event.jobs.filter(job=Job.MENTOR).delete()
    assert wrong(make_plan(event, Wishes())) == ["No team has a mentor yet."]
    plan = make_plan(event, Wishes(who_mentors=JUDGES))
    assert wrong(plan) == [] and {team.mentor_id for team in plan.teams} <= set(event.jobs.judges().values_list("person", flat=True))
    plan.carry_out(by=None)
    assert event.jobs.mentors().count() == 12  # and now they have that job too


# --- What is there already ------------------------------------------------------------------------------


def test_only_what_is_missing_is_added(make_hackathon):
    event = make_hackathon(teams=23)
    make_plan(event, Wishes()).carry_out(by=None)
    before, sheets = {team.pk: (team.room_id, team.mentor_id) for team in event.teams.all()}, set(Assignment.objects.values_list("pk", flat=True))
    late = Team.objects.create(event=event, name="Team 24", number="24")
    plan = make_plan(event, Wishes(mix=5))
    assert wrong(plan) == []
    plan.carry_out(by=None)
    after = {team.pk: (team.room_id, team.mentor_id) for team in event.teams.all()}
    assert after.pop(late.pk) != (None, None) and after == before and sheets < set(Assignment.objects.values_list("pk", flat=True))
    assert late.assignments.count() == 4


def test_a_team_that_came_later_gets_its_place_with_one_tap(make_hackathon, admin_user, page_of):
    event = make_hackathon(teams=23)
    where = lambda: page_of(admin_user, "event_who_goes_where", event.slug)  # noqa: E731
    assert "still need" not in where()  # nobody has a place yet, so it takes a whole plan
    make_plan(event, Wishes(judges_change=True)).carry_out(by=None)
    assert "still need" not in where() and Plan(event).late_teams == []
    before = {team.pk: (team.room_id, team.mentor_id) for team in event.teams.all()}
    late = Team.objects.create(event=event, name="Late Lanterns")
    page = where()
    assert "Late Lanterns still needs a place The website finds a room, a mentor and judges for it." in words(page)
    assert "1 team has no room." in page and "Every team with a room has a mentor." in page and "Every team with a room has 2 judges in every round." in page
    address = re.search(r'href="([^"]*who-goes-where/plan/[^"]*)">Find a place', page)[1].replace("&amp;", "&")
    page = page_of(admin_user, "event_plan", event.slug, query=address[address.index("?"):])
    assert re.search(r"What is new Late Lanterns R\d0\d, and Prof\. \d\d mentors them", words(page))
    assert "What is new" not in page_of(admin_user, "event_plan", event.slug, query="?per_team=2&judges_change=True&who_mentors=mentors")
    page_of(admin_user, "event_plan", event.slug, send=answers_in(page))
    after = {team.pk: (team.room_id, team.mentor_id) for team in event.teams.all()}
    assert None not in after.pop(late.pk) and after == before and late.assignments.count() == 4 and "still need" not in where()
    assert Plan(event).judges_change and wrong(Plan(event)) == []


def test_teams_that_do_not_fit_any_more_get_another_room(make_hackathon, admin_user, page_of):
    """Somebody finds out that a room is smaller than everybody thought."""
    event = make_hackathon()
    where = lambda: words(page_of(admin_user, "event_who_goes_where", event.slug))  # noqa: E731
    fit = lambda name, most: event.rooms.filter(name=name).update(capacity=most)  # noqa: E731
    make_plan(event, Wishes()).carry_out(by=None)
    before = dict(event.teams.values_list("number", "room__name"))
    assert [before[n] for n in "1234"] == ["R101"] * 4 and "Find a place" not in where()
    fit("R101", 2)
    assert "2 teams don't fit in their rooms The website finds another room for them. All the others stay as they are." in where()
    fit("R101", 3)
    fit("R102", 5)
    page = page_of(admin_user, "event_who_goes_where", event.slug)
    assert "Team 4 doesn't fit in its room" in words(page) and [team.name for team in Plan(event).late_teams] == ["Team 4"]
    address = unescape(re.search(r'href="[^"?]+([^"]+)">Find a place', page)[1])
    page = page_of(admin_user, "event_plan", event.slug, query=address)
    assert "What is new Team 4 R102, and Prof." in words(page)
    page_of(admin_user, "event_plan", event.slug, send=answers_in(page))
    plan, team = Plan(event), event.teams.get(number="4")
    assert dict(event.teams.values_list("number", "room__name")) == {**before, "4": "R102"} and "Find a place" not in where()
    there = {judge.person for other in plan.teams if other.room == team.room and other != team for judge in plan.judges[plan.rounds[0]][other]}
    judges = {judge.person for judge in plan.judges[plan.rounds[0]][team]}
    assert there - judges <= {team.mentor} and len(judges) == 2  # the judges of its new room mark it, unless one of them mentors it


def test_nobody_loses_a_room_when_there_is_no_other(make_hackathon, admin_user, page_of):
    event = make_hackathon(teams=8, faculty=4, rooms=["R101", "R102"])
    make_plan(event, Wishes()).carry_out(by=None)
    event.rooms.filter(name="R101").update(capacity=3)
    assert Plan(event).too_many == Plan(event).late_teams == []
    page = words(page_of(admin_user, "event_who_goes_where", event.slug))
    assert "Find a place" not in page and "2 rooms. Places for 7 teams: 1 too few for 8 teams." in page and "R101 has 4 teams, and 3 fit" in page
    assert not any(team.room is None for team in make_plan(event, Wishes()).teams)


def test_no_team_goes_to_a_room_for_none(make_hackathon):
    event = make_hackathon(teams=6, faculty=12, rooms={"R101": 0, "R102": 3, "R103": 3, "R104": 0})
    assert teams_in(make_plan(event, Wishes())) == {"R102": 3, "R103": 3}
    event.jobs.all().delete()
    assert teams_in(make_plan(event, Wishes())) == {"R102": 3, "R103": 3}


def test_who_counts_as_late(make_hackathon):
    event = make_hackathon(teams=6, faculty=4, rounds=["Round 1"])
    late = lambda: [team.name for team in Plan(event).late_teams]  # noqa: E731
    Team.objects.filter(event=event, number="1").update(room=event.rooms.first())
    assert late() == []  # no team has judges yet
    make_plan(event, Wishes(who_mentors="")).carry_out(by=None)
    assert late() == []  # nobody mentors here
    set_mentor(event.teams.get(number="1"), event.jobs.mentors().last().person)
    assert late() == [f"Team {n}" for n in range(2, 7)]
    make_plan(event, Wishes()).carry_out(by=None)
    team = event.teams.get(number="4")
    team.assignments.all().delete()
    assert late() == ["Team 4"]
    event.rounds.update(opens_at=timezone.now() - timedelta(hours=1))  # and the judges have not begun
    give_marks(give(event.jobs.judges().first(), event.rounds.get(), event.teams.get(number="2"))[0])
    assert late() == []  # the round is under way, so it is no longer dealt out


def test_whoever_is_on_a_floor_already_stays_there(make_hackathon):
    event = make_hackathon(teams=12, faculty=6)
    second = event.rooms.get(name="R201")
    event.teams.filter(number__in="1234").update(room=second, mentor=event.jobs.mentors().first().person)
    plan = make_plan(event, Wishes())
    assert floors_of(plan)[event.jobs.mentors().first().person_id] == {("R", "2")} and wrong(plan) == []
    assert {team.number for team in plan.teams if team.room == second} == set("1234")


def test_rooms_follow_the_judges_that_a_sheet_brought(make_hackathon):
    """An Excel sheet says who marks which teams, and only then the rooms are given out."""
    event = make_hackathon(teams=16, faculty=4, rounds=["Round 1"], rooms=["R101", "R102", "R103", "R104", "R201", "R202"])
    round_, teams = event.rounds.get(), list(event.teams.order_by("pk"))
    judges = list(event.jobs.judges().order_by("pk"))
    for n in range(4):
        give(judges[n], round_, *teams[n::4])
    plan = make_plan(event, Wishes(per_team=1))
    assert wrong(plan) == [] and len({team.room for team in plan.teams}) == 4
    assert all(len({team.room for team in teams if judge in plan.judges[round_][team]}) <= 1 for judge in judges)


def test_teams_of_one_mentor_go_to_one_floor(make_hackathon):
    event = make_hackathon(teams=36, faculty=12)
    for n, job in enumerate(event.jobs.mentors().order_by("pk")):
        event.teams.filter(number__in=[str(n + 1), str(n + 13), str(n + 25)]).update(mentor=job.person)
    plan = make_plan(event, Wishes())
    assert "Nobody has to change floors." in [check.says for check in plan.checks()] and all(team.room for team in plan.teams)


def test_a_round_that_has_begun_stays_as_it_is(make_hackathon, admin_user):
    event = make_hackathon(teams=8, faculty=8)
    make_plan(event, Wishes(judges_change=True)).carry_out(by=None)
    first, second = event.rounds.all()
    first.opens_at, first.closes_at = timezone.now() - timedelta(hours=1), timezone.now() + timedelta(hours=1)
    first.save()
    give_marks(first.assignments.first())
    before = {round_: set(round_.assignments.values_list("faculty", "team")) for round_ in (first, second)}
    make_plan(event, Wishes(per_team=1, judges_change=True, keep=frozenset({ROOMS, MENTORS}))).carry_out(by=admin_user)
    after = {round_: set(round_.assignments.values_list("faculty", "team")) for round_ in (first, second)}
    assert after[first] == before[first] and len(before[second]) == 16 and len(after[second]) == 8 and wrong(Plan(event)) == []


def test_only_the_teams_that_went_on_get_judges(make_hackathon, admin_user):
    event = make_hackathon(teams=8, faculty=4)
    first, second = event.rounds.all()
    RubricSettings.objects.create(event=event, eliminate_teams=True)
    for n, team in enumerate(event.teams.all()):
        first.outcomes.create(team=team, advanced=n < 4, decided_by=admin_user)
    plan = make_plan(event, Wishes())
    assert sum(bool(judges) for judges in plan.judges[first].values()) == 8 and sum(bool(judges) for judges in plan.judges[second].values()) == 4
    assert "Every team has 2 judges in every round." in [check.says for check in plan.checks()]


# --- What a plan says about itself ---------------------------------------------------------------------


def test_what_is_wrong_is_said_in_words(make_hackathon):
    event = make_hackathon(teams=6, faculty=3, rounds=["Round 1"], rooms=["R101", "R201", "Hall"], fit=2)
    round_, teams, judges = event.rounds.get(), list(event.teams.order_by("pk")), list(event.jobs.judges().order_by("pk"))
    assert wrong(Plan(event)) == ["No team has a room yet.", "No team has a mentor yet.", "No team has a judge yet.", "3 people have no team."]
    first, second, hall = event.rooms.order_by("block", "floor").filter(floor="1").get(), event.rooms.get(floor="2"), event.rooms.get(name="Hall")
    for team, room in zip(teams, [first, first, first, second, hall]):
        Team.objects.filter(pk=team.pk).update(room=room)
    set_mentor(teams[0], judges[0].person)
    give(judges[0], round_, teams[0], teams[3], teams[4])
    give(judges[1], round_, *teams)
    change_job(judges[1], is_active=False)
    checks = {check.says: check.about for check in Plan(event).checks() if not check.is_fine}
    assert checks == {
        "1 team has no room.": ["Team 6"],
        "4 teams have no mentor.": [f"Team {n}" for n in range(2, 6)],
        "5 teams have fewer than 2 judges.": [f"Team {n}" for n in range(1, 6)],
        "2 people have to change floors.": ["Prof. 01 (floor 1 and floor 2)", "Prof. 02 (floor 1 and floor 2)"],
        "2 judges go from room to room during a round. There are 2 judges, and 3 rooms with 2 in each need 6.":
            ["Prof. 01 (R101, R201 and Hall)", "Prof. 02 (R101, R201 and Hall)"],
        "1 judge marks a team that they should not mark.": ["Prof. 01 and Team 1 (they mentor this team)"],
        "In some rooms there are more teams than fit.": ["R101 has 3 teams, and 2 fit"],
        "The website can't tell on which floor these rooms are. Then it can't say either who has to change floors.": ["Hall"],
        "These judges can't come any more, and still have teams.": ["Prof. 02"],
        "1 person has no team.": ["Prof. 03 (mentor)"],
    }


def test_who_goes_from_room_to_room_is_counted_for_each_round(make_hackathon):
    """With other judges in the next round, others do it there. All of them together would sound like many more."""
    event = make_hackathon(teams=3, faculty=4, rooms=["R101", "R102", "R103"], fit=1)
    RubricSettings.objects.create(event=event, eliminate_teams=True)
    (first, second), teams, judges = event.rounds.all(), list(event.teams.order_by("pk")), list(event.jobs.judges().order_by("pk"))
    for team, room in zip(teams, event.rooms.all()):
        Team.objects.filter(pk=team.pk).update(room=room)

    def walking() -> tuple[str, list[str]]:
        return next((check.says, check.about) for check in Plan(event).checks() if "from room to room" in check.says)

    why = " There are 4 judges, and 3 rooms with 2 in each need 6."
    for round_, walkers, others in ((first, judges[:2], judges[2:]), (second, judges[2:], judges[:2])):
        for judge in walkers:
            give(judge, round_, *teams[:2])
        for judge in others:
            give(judge, round_, teams[2])
    assert walking() == (f"2 judges go from room to room in every round.{why}", [
        "Prof. 01 (Round 1: R101 and R102)", "Prof. 02 (Round 1: R101 and R102)", "Prof. 03 (Round 2: R101 and R102)", "Prof. 04 (Round 2: R101 and R102)"])
    give(judges[0], second, teams[0], teams[1])
    says, about = walking()
    assert says == f"Up to 3 judges go from room to room in a round.{why}"
    assert about[0] == "Prof. 01 (Round 1: R101 and R102; Round 2: R101, R102 and R103)" and len(about) == 4
    first.assignments.all().delete()
    give(judges[1], first, *teams)
    give(judges[1], second, *teams[:2])
    assert "Prof. 02 (R101, R102 and R103)" in walking()[1]  # the same rooms all the time

    first.opens_at, first.closes_at = (timezone.now() + timedelta(hours=hours) for hours in (-2, 1))
    first.save()
    give_marks(first.assignments.first())
    first.closes_at = timezone.now()
    first.save()
    decide(first, teams, teams[:2], by=judges[0].person)
    assert walking()[0] == "4 judges go from room to room during a round."  # two rooms are left, and there are judges enough for those


def test_too_few_places_and_too_few_judges(make_hackathon):
    event = make_hackathon(teams=40, faculty=1, rounds=["Round 1"])
    assert wrong(make_plan(event, Wishes(who_mentors=""))) == [
        "4 teams have no room. There are only 36 places for 40 teams: add a room, or let more teams into one.", "No team has a mentor yet.",
        "36 teams have fewer than 2 judges.", "1 person has to change floors.",
        "1 judge goes from room to room during a round. There is 1 judge, and 9 rooms with 2 in each need 18."]
    event = make_hackathon(teams=8, faculty=4)
    assert wrong(make_plan(event, Wishes(judges_change=True))) == [
        "8 teams meet a judge more than once. Their floor has too few judges for other ones in every round."]


def test_the_names_of_the_floors(make_hackathon):
    event = make_hackathon(teams=6, faculty=0, rooms=["R201", "R1001", "Hall"], fit=2, rounds=())
    assert [floor for floor, _ in make_plan(event, Wishes()).floors()] == ["Floor 2", "Floor 10", "An unknown floor"]
    Room.objects.create(event=event, name="L502")
    rooms = Plan(event).rooms
    assert [floor_name(room.on_floor, rooms) for room in rooms] == ["block L, floor 5", "block R, floor 2", "block R, floor 10", "an unknown floor"]


# --- Saving it, and what follows ------------------------------------------------------------------------


def test_a_saved_plan_is_how_it_is(make_hackathon, admin_user):
    event = make_hackathon()
    plan = make_plan(event, Wishes(judges_change=True))
    with CaptureQueriesContext(connection) as queries:
        plan.carry_out(by=admin_user)
    now = Plan(event)
    assert now.mark == plan.mark and wrong(now) == [] and len(queries) < 12 * 10 + 30  # about ten for each mentor, none for each team
    settings = RubricSettings.objects.get(event=event)
    assert (settings.judges_per_team, settings.judges_change) == (2, True)
    assert set(Assignment.objects.values_list("source", flat=True)) == {Assignment.Source.RANDOM} and Assignment.objects.count() == 2 * 2 * 24
    assert many_change_floors(event) == 0


def test_another_plan_takes_the_teams_away_again(make_hackathon):
    event = make_hackathon()
    make_plan(event, Wishes()).carry_out(by=None)
    make_plan(event, Wishes(per_team=1, keep=ANEW, mix=1)).carry_out(by=None)
    assert Assignment.objects.count() == 2 * 24 and wrong(Plan(event)) == []


def test_whoever_takes_over_is_on_the_same_floor(make_hackathon):
    event = make_hackathon(teams=24, faculty=12, rounds=["Round 1"])
    make_plan(event, Wishes(per_team=1)).carry_out(by=None)
    judge = event.jobs.judges().filter(assignments__team__room__floor="2").first()
    theirs = set(judge.assignments.values_list("team", flat=True))
    pass_on(judge, [event.rounds.get()])
    assert not judge.assignments.exists() and many_change_floors(event) == 0
    assert set(Assignment.objects.filter(team__in=theirs).values_list("team", flat=True)) == theirs


# --- The pages ------------------------------------------------------------------------------------------


@pytest.fixture
def olga(make_person):
    """An organiser: olga(event, edit_teams=True)."""
    person = make_person(full_name="Olga Organiser")

    def make(event, **switches):
        give_job(event, person, Job.ORGANISER, switches=switches)
        return person

    return make


def answers_in(page) -> dict:
    """The hidden boxes with which a plan is asked for again."""
    form = re.search(r'<form[^>]*method="post"[^>]*who-goes-where/plan/.*?</form>', page, re.S)[0]
    found = {}
    for name, value in re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', form):
        if name != "csrfmiddlewaretoken":
            found.setdefault(name, []).append(value)
    return found


def test_the_plan_is_saved_only_with_the_button(client, make_hackathon, olga, page_of):
    event = make_hackathon()
    organiser = olga(event, edit_teams=True, edit_allocations=True)
    start = page_of(organiser, "event_who_goes_where", event.slug)
    assert "Let the website make a plan" in start and "What stays as it is?" not in start and "How many teams fit in a room?" not in start
    page = page_of(organiser, "event_plan", event.slug, query="?per_team=2&judges_change=True&who_mentors=mentors")
    assert "Nothing is saved yet" in page and "Nobody has to change floors." in words(page) and "Nobody needs R3" in page
    assert not Assignment.objects.exists() and not event.teams.exclude(room=None).exists()

    answers = answers_in(page)
    page = page_of(organiser, "event_plan", event.slug, send=answers)
    assert "Saved. Everybody sees their own teams" in page and "Make a new plan" in page and "Every team has a room." in page
    assert Assignment.objects.count() == 96 and wrong(Plan(event)) == []
    assert "24 teams have a room" in words(page) and "24 teams have judges" in words(page)  # what can stay as it is


def test_a_plan_that_came_out_differently_is_shown_again(client, make_hackathon, admin_user, page_of):
    event = make_hackathon()
    answers = answers_in(page_of(admin_user, "event_plan", event.slug, query="?per_team=2&judges_change=False&who_mentors=mentors&mix=4"))
    assert answers["mix"] == ["4"]
    Team.objects.create(event=event, name="Late", number="25")
    page = page_of(admin_user, "event_plan", event.slug, send=answers)
    assert "Something has changed since you saw the plan" in page and "Late" in page and not Assignment.objects.exists()
    assert answers_in(page)["mix"] == ["4"]
    page_of(admin_user, "event_plan", event.slug, send=answers_in(page))
    assert Assignment.objects.filter(team__name="Late").count() == 4


def test_after_a_choice_the_teams_are_shared_out_again(make_hackathon, admin_user, page_of):
    """The teams that go on are not spread over the judges. Here they sit in one of three rooms on each floor, and every room has two judges."""
    event = make_hackathon(rounds=("Round 1", "Round 2", "Round 3"))
    RubricSettings.objects.create(event=event, eliminate_teams=True)
    make_plan(event, Wishes(judges_change=True)).carry_out(by=None)
    first, second, third = event.rounds.all()
    event.rounds.filter(pk=first.pk).update(opens_at=timezone.now() - timedelta(hours=1))
    give_marks(first.assignments.select_related("round").first())
    event.rounds.filter(pk=first.pk).update(closes_at=timezone.now())
    assert Plan(event).loads(second) == [4] * 12 and Plan(event).after_a_choice is None
    going_on = event.teams.filter(room__name__in=("R101", "R201")).values_list("pk", flat=True)
    page = page_of(admin_user, "event_who_goes_on", event.slug, first.pk, send={"advance": going_on})
    said = words(page)
    assert "8 of 24 teams go on to Round 2." in said and "In Round 2 some judges have no team, and others 4" in said
    assert "so that every judge has 1 or 2 teams. The rooms and the mentors stay." in said
    assert "Round 2: some have 0, and others 4 teams, Round 3: some have 0, and others 4 teams" in said
    again = unescape(re.search(r'href="[^"?]+([^"]+)">Share them out again', page)[1])
    page = page_of(admin_user, "event_plan", event.slug, query=again)
    assert "Every judge has 1 or 2 teams in Round 2 and Round 3." in words(page) and Plan(event).loads(second)[0] == 0
    page = page_of(admin_user, "event_plan", event.slug, send=answers_in(page))
    assert "Share them out again" not in page and set(Plan(event).loads(second)) == set(Plan(event).loads(third)) == {1, 2}
    assert first.assignments.count() == 48  # nothing changes in the round that is over
    decide(first, event.teams.all(), event.teams.filter(number__in="123"), by=admin_user)
    make_plan(event, Wishes(judges_change=True, keep=frozenset({ROOMS, MENTORS}))).carry_out(by=None)
    assert "Every judge has up to 1 team in Round 2 and Round 3." in [check.says for check in Plan(event).checks()]


def test_what_is_asked_first(make_hackathon, admin_user, page_of, make_event, judge_at):
    empty = make_event(kind="hackathon", title="Empty")
    assert "First the teams" in page_of(admin_user, "event_who_goes_where", empty.slug)
    Team.objects.create(event=empty, name="Rockets")
    assert "First the rooms" in page_of(admin_user, "event_who_goes_where", empty.slug)
    Room.objects.create(event=empty, name="R101")
    page = page_of(admin_user, "event_who_goes_where", empty.slug)
    assert "There is no round yet" in page and "How many judges" not in page and "For R101, which has no limit yet." in page
    assert "1 room. No room has a limit yet. Say how many fit in each" in words(page) and reverse("event_room_sizes", args=[empty.slug]) in page
    make_round(empty)
    assert "There is no judge and no mentor yet." in page_of(admin_user, "event_who_goes_where", empty.slug)
    judge_at(empty)
    page = page_of(admin_user, "event_who_goes_where", empty.slug)
    assert "How many judges look at each team?" in page and "Do the judges change after a round?" not in page  # there is one round
    assert "The mentors" not in page and "Nobody judges a team that they mentor" in page
    page = page_of(admin_user, "event_plan", empty.slug, query="?per_team=1&who_mentors=")  # without a number of teams
    assert "Show me the plan" in page and "This field is required" in page
    assert "Show me the plan" in page_of(admin_user, "event_plan", empty.slug)


def test_who_may_plan(make_hackathon, make_event, olga, page_of, make_person):
    event = make_hackathon()
    organiser = olga(event, edit_teams=True, edit_allocations=False)
    page = page_of(organiser, "event_who_goes_where", event.slug)
    assert "Nothing is given out yet" in page and "Show me the plan" not in page
    assert page_of(organiser, "event_plan", event.slug, query="?per_team=2") == 403
    make_plan(event, Wishes()).carry_out(by=None)
    assert "Prof. 01" in page_of(organiser, "event_who_goes_where", event.slug)  # they see it all the same
    volunteer = make_person()
    give_job(event, volunteer, Job.VOLUNTEER)
    for person in (volunteer, make_person(), event.jobs.judges().first().person):
        assert page_of(person, "event_who_goes_where", event.slug) == page_of(person, "event_plan", event.slug) == 403
    session = make_event(kind="session")
    assert page_of(olga(session), "event_who_goes_where", session.slug) == 404


def test_the_ways_to_it(make_event, make_person, judge_at, admin_user, page_of):
    event = make_event(kind="ideathon", blocks=["teams", "rooms", "judges", "rounds"])
    home, page = lambda: words(page_of(admin_user, "event_home", event.slug)), reverse("event_who_goes_where", args=[event.slug])
    assert "No rooms yet. See the rooms" in home()
    rooms = [Room.objects.create(event=event, name=name) for name in ("R101", "R201")]
    teams = [Team.objects.create(event=event, name=name, room=room) for name, room in (("Red", rooms[0]), ("Blue", None))]
    assert "2 rooms, and 1 team has none yet." in home() and f'href="{page}"' in page_of(admin_user, "event_home", event.slug)
    judge, round_ = judge_at(event), make_round(event)
    assert f'href="{page}"' in page_of(admin_user, "event_judges", event.slug) and "Share them out" not in page_of(admin_user, "event_judges", event.slug)
    Team.objects.filter(pk=teams[1].pk).update(room=rooms[1])
    give_teams(round_, [judge], list(event.teams.all()))
    assert "2 rooms, and every team has one. 1 person has to change floors." in home()
    assert "1 person has to change floors." in words(page_of(admin_user, "event_judges", event.slug))
