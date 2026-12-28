"""Who marks which team: the rules, giving teams and taking them away, and sharing them out fairly among the judges."""

from datetime import timedelta

import pytest
from django.utils import timezone

from access.models import EventJob
from access.services import change_job, give_job
from home.exports import build_export
from judging import allocation, rubric
from judging.allocation import AllocationError, give_teams, pass_on, set_teams, share_out, take_away
from judging.models import Assignment
from judging.selectors import groups_in
from judging.services import change_settings, save_ratings
from registrations.services import register
from teams.models import Room, Team, TeamMember
from tests.excel import rows_of
from tests.marking import give, give_marks, make_round, make_teams

pytestmark = pytest.mark.django_db
Job = EventJob.Job


@pytest.fixture
def ideathon(make_event):
    return make_event(kind="ideathon", title="Idea Sprint")


@pytest.fixture
def judges_at(make_person):
    """New judges: judges_at(event, "Prof. Asha", "Prof. Ravi")."""
    return lambda event, *names: [give_job(event, make_person(full_name=name), Job.JUDGE)[0] for name in names]


def teams_of(judge, round_=None) -> set[str]:
    sheets = judge.assignments.filter(round=round_) if round_ else judge.assignments
    return set(sheets.values_list("team__name", flat=True))


def judges_of(team, round_) -> set[int]:
    return set(team.assignments.filter(round=round_).values_list("faculty", flat=True))


# --- Who may mark which team --------------------------------------------------------------------------


@pytest.fixture
def quiz(make_event, judges_at):
    """Three judges and three teams: the first judge guides a team, the second is in one."""
    event = make_event(kind="session", title="Quiz", blocks=["names", "teams", "judges", "mentors", "rooms"])
    guide, member, neither = judges_at(event, "Prof. Guide", "Prof. Member", "Prof. Neither")
    guided, joined, free = make_teams(event, "Guided", "Joined", "Free")
    guided.mentor = guide.person
    guided.save()
    TeamMember.objects.create(team=joined, registration=register(event=event, person=member.person)[0])
    return event, [guide, member, neither], [guided, joined, free]


def test_nobody_marks_a_team_they_guide_or_are_in(quiz):
    event, (guide, member, neither), (guided, joined, free) = quiz
    made, refused = give_teams(make_round(event), [guide, member, neither], [guided, joined, free])
    assert made == 7 and [str(one) for one in refused] == [
        "Prof. Guide does not get Guided: they mentor this team.", "Prof. Member does not get Joined: they are in this team."]
    assert teams_of(guide) == {"Joined", "Free"} and teams_of(member) == {"Guided", "Free"}


def test_nobody_marks_the_teams_in_a_room_they_volunteer_in(quiz):
    event, (guide, member, neither), (guided, joined, free) = quiz
    room = Room.objects.create(event=event, name="L502")
    Team.objects.filter(pk=free.pk).update(room=room)
    helper = give_job(event, neither.person, Job.VOLUNTEER)[0]
    allocation.set_volunteer_rooms(helper, [room])
    round_ = make_round(event)
    _, (refused,) = give_teams(round_, [neither], list(event.teams.select_related("room")))
    assert refused.team == free and refused.why == "they volunteer in L502, where they take the attendance of this team"
    change_job(helper, is_active=False)
    assert give_teams(round_, [neither], [free]) == (1, [])
    change_job(helper, is_active=True)
    with pytest.raises(allocation.RoomsRefused, match="Prof. Neither judges Free in L502"):
        allocation.set_volunteer_rooms(helper, [room])


def test_nobody_marks_a_team_that_did_not_go_on(ideathon, judges_at, admin_user):
    (judge,), (rocket, comet) = judges_at(ideathon, "Prof. Asha"), make_teams(ideathon, "Rocket", "Comet")
    first, final = make_round(ideathon, "First look"), make_round(ideathon, "Final")
    first.outcomes.create(team=rocket, advanced=False, decided_by=admin_user)
    first.outcomes.create(team=comet, advanced=True, decided_by=admin_user)
    made, refused = give_teams(final, [judge], [rocket, comet])
    assert made == 1 and str(refused[0]) == "Prof. Asha does not get Rocket: it did not go on to Final."
    assert share_out([first, final], 1).given == 2 and teams_of(judge, first) == {"Rocket", "Comet"} and teams_of(judge, final) == {"Comet"}


def test_a_judge_who_becomes_the_mentor_of_a_team_later_is_pointed_out(quiz):
    event, (guide, member, neither), (guided, joined, free) = quiz
    round_ = make_round(event)
    give(neither, round_, guided, free)
    assert allocation.not_theirs_any_more(event) == []
    Team.objects.filter(pk=free.pk).update(mentor=neither.person)
    assert allocation.not_theirs_any_more(event) == ["Prof. Neither should not mark Free in Final: they mentor this team."]


def test_one_room_for_a_judge_is_a_rule_of_hackathons_only(make_event, judges_at):
    for kind, one_room in (("hackathon", True), ("ideathon", False)):
        event = make_event(kind=kind, title=f"The {kind}")
        (judge,), rooms, round_ = judges_at(event, "Prof. Asha"), [Room.objects.create(event=event, name=name) for name in ("L502", "L503")], make_round(event)
        here, there = [Team.objects.create(event=event, name=room.name, room=room) for room in rooms]
        if one_room:
            with pytest.raises(AllocationError, match="Pick teams from one room.*L502, L503"):
                give_teams(round_, [judge], [here, there])
            give_teams(round_, [judge], [here])
            with pytest.raises(AllocationError, match="Prof. Asha already judges in L502 in Final"):
                give_teams(round_, [judge], [there])
            assert teams_of(judge) == {"L502"}
        else:
            assert give_teams(round_, [judge], [here, there]) == (2, [])
            assert allocation.two_rooms(event) == []


# --- Giving teams and taking them away ----------------------------------------------------------------


def test_a_team_that_a_judge_has_begun_with_stays(ideathon, judges_at):
    (judge,), round_ = judges_at(ideathon, "Prof. Asha"), make_round(ideathon)
    rocket, comet, orbit, lotus = make_teams(ideathon, "Rocket", "Comet", "Orbit", "Lotus")
    marked, only_words, untouched = give(judge, round_, rocket, comet, orbit)
    give_marks(marked, submit=False)
    save_ratings(only_words, {}, "Ask them about the price", submit=False)
    assert set_teams(judge, round_, [lotus]) == [comet, rocket]
    assert teams_of(judge) == {"Rocket", "Comet", "Lotus"}
    sheets = Assignment.objects.filter(round=round_)
    assert take_away(sheets) == (1, 2) and teams_of(judge) == {"Rocket", "Comet"}
    assert take_away(sheets, with_marks=True) == (2, 0) and not teams_of(judge)


def test_the_same_team_is_given_once(ideathon, judges_at):
    (judge,), teams, round_ = judges_at(ideathon, "Prof. Asha"), make_teams(ideathon, "Rocket", "Comet"), make_round(ideathon)
    assert give_teams(round_, [judge], teams[:1]) == (1, []) and give_teams(round_, [judge], teams) == (1, [])


def test_nobody_gets_a_team_of_another_event(ideathon, make_event, judges_at):
    other = make_event(kind="ideathon", title="Another one")
    (judge,), (stranger,), round_ = judges_at(ideathon, "Prof. Asha"), make_teams(other, "Rocket"), make_round(ideathon)
    with pytest.raises(ValueError, match="different events"):
        give_teams(round_, [judge], [stranger])


# --- Sharing the teams out ----------------------------------------------------------------------------


def test_everyone_gets_about_as_many_teams(ideathon, judges_at):
    judges = judges_at(ideathon, *(f"Prof. {n}" for n in range(4)))
    teams = make_teams(ideathon, *(f"Team {n}" for n in range(10)))
    first, final = make_round(ideathon, "First look"), make_round(ideathon, "Final")
    shared = share_out([first, final], 2)
    assert (shared.given, shared.short, shared.refused) == (40, [], [])
    for round_ in (first, final):
        assert {len(judges_of(team, round_)) for team in teams} == {2}
        assert {len(teams_of(judge, round_)) for judge in judges} == {5}
    for team in teams:  # whoever saw the team in the first round sees it again
        assert judges_of(team, first) == judges_of(team, final)
    assert share_out([first, final], 2).given == 0  # what is there stays


def test_every_round_has_other_judges(ideathon, judges_at):
    judges = judges_at(ideathon, *(f"Prof. {n}" for n in range(6)))
    teams, rounds = make_teams(ideathon, *(f"Team {n}" for n in range(12))), [make_round(ideathon, name) for name in ("One", "Two", "Three")]
    change_settings(ideathon, judges_change=True)
    shared = share_out(rounds, 2)
    assert (shared.given, shared.short, shared.again) == (72, [], [])
    for team in teams:
        assert len(set().union(*(judges_of(team, round_) for round_ in rounds))) == 6
    assert all(2 <= len(teams_of(judge, round_)) <= 6 for judge in judges for round_ in rounds)  # about four each


def test_groups_go_on_to_other_teams(ideathon, judges_at):
    judges_at(ideathon, *(f"Prof. {n}" for n in range(6)))
    teams, rounds = make_teams(ideathon, *(f"Team {n}" for n in range(9))), [make_round(ideathon, name) for name in ("One", "Two", "Three")]
    change_settings(ideathon, judges_change=True)
    share_out(rounds[:1], 2, in_groups=True)
    panels = {frozenset(judges_of(team, rounds[0])) for team in teams}
    assert len(panels) == 3 and not share_out(rounds[1:], 2, in_groups=True).again  # the same groups, also when that is done later
    assert all({frozenset(judges_of(team, round_)) for round_ in rounds} == panels for team in teams)


def test_too_few_judges_for_other_ones(ideathon, judges_at):
    judges_at(ideathon, "Prof. Asha", "Prof. Meena", "Prof. Ravi")
    teams, first, final = make_teams(ideathon, "Rocket", "Comet", "Orbit"), make_round(ideathon, "First look"), make_round(ideathon, "Final")
    change_settings(ideathon, judges_change=True)
    shared = share_out([first, final], 2)
    assert not shared.short and set(shared.again) == set(teams)
    assert all(len(judges_of(team, first) & judges_of(team, final)) == 1 for team in teams)  # and one is another one all the same


def test_a_round_that_is_shared_out_later(ideathon, judges_at):
    asha, ravi, zoya = judges_at(ideathon, "Prof. Asha", "Prof. Ravi", "Prof. Zoya")
    rocket, comet, orbit = make_teams(ideathon, "Rocket", "Comet", "Orbit")
    first, final = make_round(ideathon, "First look"), make_round(ideathon, "Final")
    give(asha, first, rocket, comet)
    give(ravi, first, orbit)
    share_out([final], 1)
    assert teams_of(asha, final) == {"Rocket", "Comet"} and teams_of(ravi, final) == {"Orbit"} and not teams_of(zoya, final)
    final.assignments.all().delete()
    change_settings(ideathon, judges_change=True)
    share_out([final], 1)
    assert all(judges_of(team, first).isdisjoint(judges_of(team, final)) for team in (rocket, comet, orbit))


@pytest.mark.parametrize("change", [False, True])
def test_who_takes_over_in_two_rounds(ideathon, judges_at, change):
    asha, *others = judges_at(ideathon, *(f"Prof. {n}" for n in range(5)))
    teams, rounds = make_teams(ideathon, "Rocket", "Comet"), [make_round(ideathon, name) for name in ("First look", "Final")]
    for round_ in rounds:
        give(asha, round_, *teams)
    change_settings(ideathon, judges_change=change)
    pass_on(asha, rounds)
    for team in teams:
        first, final = (judges_of(team, round_) for round_ in rounds)
        assert len(first) == len(final) == 1 and first.isdisjoint(final) == change


def test_too_few_judges_for_some_teams(quiz):
    event, (guide, member, neither), (guided, joined, free) = quiz
    change_job(neither, is_active=False)
    shared = share_out([make_round(event)], 2)
    assert shared.given == 4 and shared.short == [guided, joined]  # each of these two has only one judge who may mark it
    assert teams_of(guide) == {"Joined", "Free"} and teams_of(member) == {"Guided", "Free"} and not teams_of(neither)


def test_groups_of_judges_stay_together(ideathon, judges_at):
    judges = judges_at(ideathon, *(f"Prof. {n}" for n in range(7)))
    teams = make_teams(ideathon, *(f"Team {n}" for n in range(9)))
    first, final = make_round(ideathon, "First look"), make_round(ideathon, "Final")
    shared = share_out([first, final], 2, in_groups=True)
    assert sorted(map(len, shared.groups)) == [2, 2, 3] and not shared.short  # nobody is left out
    panels = {frozenset(judge.pk for judge in group) for group in shared.groups}
    for round_ in (first, final):
        assert {frozenset(judges_of(team, round_)) for team in teams} == panels
        assert {len(teams_of(judge, round_)) for judge in judges} == {3}
        assert sorted((len(group.judges), group.size) for group in groups_in(round_)) == [(2, 3), (2, 3), (3, 3)]
    # A team that comes later gets one of the same groups.
    late, = make_teams(ideathon, "Late")
    share_out([first], 2, in_groups=True)
    assert judges_of(late, first) in panels


def test_a_group_leaves_out_who_may_not_mark_a_team(quiz):
    event, (guide, member, neither), (guided, joined, free) = quiz
    round_ = make_round(event)
    shared = share_out([round_], 3, in_groups=True)
    assert shared.given == 7 and not shared.short
    assert {str(one) for one in shared.refused} == {
        "Prof. Guide does not get Guided: they mentor this team.", "Prof. Member does not get Joined: they are in this team."}
    assert judges_of(guided, round_) == {member.pk, neither.pk}


def test_no_more_teams_than_a_group_can_see(ideathon, judges_at):
    judges_at(ideathon, *(f"Prof. {n}" for n in range(4)))
    make_teams(ideathon, *(f"Team {n}" for n in range(1, 8)))
    shared = share_out([make_round(ideathon)], 2, in_groups=True, most=3)
    assert shared.given == 12 and [team.name for team in shared.short] == ["Team 7"] and not shared.idle
    Assignment.objects.all().delete()
    shared = share_out([make_round(ideathon, "Second look")], 2, in_groups=True, most=7)
    assert shared.given == 14 and not shared.short and len(shared.idle) == 1  # one group sees them all


def test_the_next_round_has_the_same_judges(ideathon, judges_at, admin_user):
    asha, ravi = judges_at(ideathon, "Prof. Asha", "Prof. Ravi")
    rocket, comet, orbit = make_teams(ideathon, "Rocket", "Comet", "Orbit")
    first, final = make_round(ideathon, "First look"), make_round(ideathon, "Final")
    give(asha, first, rocket, comet)
    give(ravi, first, orbit)
    for team in (rocket, comet, orbit):
        first.outcomes.create(team=team, advanced=team != comet, decided_by=admin_user)
    change_job(ravi, is_active=False)
    assert allocation.copy_teams(first, final) == 1 and teams_of(asha, final) == {"Rocket"} and not teams_of(ravi, final)


def test_a_judge_who_cannot_come(ideathon, judges_at):
    asha, ravi, meena = judges_at(ideathon, "Prof. Asha", "Prof. Ravi", "Prof. Meena")
    rocket, comet, orbit, lotus = make_teams(ideathon, "Rocket", "Comet", "Orbit", "Lotus")
    round_ = make_round(ideathon)
    begun, *_ = give(asha, round_, rocket, comet, orbit)
    give(ravi, round_, comet, lotus)
    give_marks(begun, submit=False)
    shared = pass_on(asha, [round_])
    assert shared.given == 2 and not shared.short and teams_of(asha) == {"Rocket"}  # what they have begun with stays
    assert shared.kept == [rocket] and shared.more == {meena: 2}
    assert teams_of(meena) == {"Comet", "Orbit"} and teams_of(ravi) == {"Comet", "Lotus"}  # Prof. Ravi marks Comet already
    shared = pass_on(meena, [round_])
    assert shared.given == 2 and not teams_of(meena) and teams_of(asha) >= {"Rocket", "Comet"}
    assert "Orbit" in teams_of(asha) ^ teams_of(ravi)  # one of the two has it now


def test_the_teams_of_a_judge_who_cannot_come_go_to_one_other_or_to_nobody(ideathon, judges_at):
    asha, ravi, meena = judges_at(ideathon, "Prof. Asha", "Prof. Ravi", "Prof. Meena")
    rocket, comet, orbit = make_teams(ideathon, "Rocket", "Comet", "Orbit")
    round_ = make_round(ideathon)
    give(asha, round_, rocket, comet, orbit)
    give(ravi, round_, comet)
    rocket.mentor = ravi.person
    rocket.save()
    shared = pass_on(asha, [round_], to=[ravi])
    assert teams_of(ravi) == {"Comet", "Orbit"} and not teams_of(asha) and shared.more == {ravi: 1}
    assert {team.name for team in shared.short} == {"Rocket", "Comet"}  # they guide the one, and have the other already
    shared = pass_on(ravi, [round_], to=[])
    assert not Assignment.objects.exists() and not shared.given and {team.name for team in shared.short} == {"Comet", "Orbit"}


def test_what_a_judge_still_has_to_mark(ideathon, judges_at, admin_user):
    asha, ravi = judges_at(ideathon, "Prof. Asha", "Prof. Ravi")
    rocket, comet = make_teams(ideathon, "Rocket", "Comet")
    over = make_round(ideathon, "First look", closes_at=timezone.now() - timedelta(minutes=1))
    final = make_round(ideathon, "Final", opens_at=None, closes_at=None)
    give(asha, over, rocket, comet)
    begun, _ = give(asha, final, rocket, comet)
    assert allocation.still_to_mark(asha) == {final: [comet, rocket]}
    begun.scores.create(criterion=final.criteria.get(), marks=8, rating=4)
    assert allocation.still_to_mark(asha) == {final: [comet]}
    # A team that didn't go on is not theirs to mark, and nobody gets it.
    rubric.decide(over, [rocket, comet], [rocket], by=admin_user)
    assert not allocation.still_to_mark(asha)
    assert not pass_on(asha, [final]).given and teams_of(asha, final) == {"Rocket"} and not teams_of(ravi)


def test_groups_that_stay_together(ideathon, judges_at):
    asha, ravi, meena = judges_at(ideathon, "Prof. Asha", "Prof. Ravi", "Prof. Meena")
    rocket, comet, orbit = make_teams(ideathon, "Rocket", "Comet", "Orbit")
    round_ = make_round(ideathon)
    for judge in (asha, ravi):
        give(judge, round_, rocket, comet)
    give(meena, round_, orbit)
    together = lambda: {tuple(map(str, group.judges)): group.stays_together for group in groups_in(round_)}  # noqa: E731
    assert together() == {("Prof. Asha", "Prof. Ravi"): True, ("Prof. Meena",): True}
    ravi.assignments.get(team=comet).delete()
    assert not together()["Prof. Asha", "Prof. Ravi"]
    change_job(ravi, is_active=False)  # who is switched off doesn't count
    assert together()["Prof. Asha", "Prof. Ravi"]
    assert [group.teams for group in groups_in(round_, ideathon.teams.filter(name="Orbit"))] == [[orbit]]


@pytest.mark.parametrize("kind, fine", [("ideathon", "None."), ("hackathon", "None: every faculty member judges one room per round and no mentor judges their own team.")])
def test_the_excel_file_says_which_rules_were_looked_at(make_event, judge_at, kind, fine):
    event = make_event(kind=kind)
    if not event.has("rooms"):
        event.blocks = [*event.blocks, "rooms"]
        event.save(update_fields=["blocks"])
    asha, round_ = judge_at(event, "Prof. Asha"), make_round(event)
    teams = make_teams(event, "Rocket", "Comet")
    for team, name in zip(teams, ("R1", "R2"), strict=True):
        Team.objects.filter(pk=team.pk).update(room=Room.objects.create(event=event, name=name))
    Assignment.objects.create(round=round_, faculty=asha, team=teams[0])
    warnings = lambda: [row[0] for row in rows_of(build_export(event, "allocations", None)[1], "Warnings")[1:]]  # noqa: E731
    assert warnings() == [fine]
    Assignment.objects.create(round=round_, faculty=asha, team=teams[1])
    assert warnings() == ([f"Prof. Asha judges in 2 rooms in {round_}: R1, R2."] if event.is_hackathon else [fine])
