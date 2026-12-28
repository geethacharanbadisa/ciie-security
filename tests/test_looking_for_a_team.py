"""Somebody comes alone: they see the teams that have room, ask one, and its leader says yes or no."""

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from events.models import Event
from mailer.models import OutboxEmail
from registrations.services import cancel
from teams import ideas, looking
from teams.models import JoinRequest
from teams.selectors import membership_of
from teams.services import TeamError, join, leave, new_team, put_in_team, remove_teammate, set_rules, start_team
from tests.mailbag import read_by, told
from tests.marking import give, make_round


@pytest.fixture
def ideathon(make_event):
    return make_event(kind="ideathon", title="Idea Sprint", kl_only=False, teams=(1, 3))


@pytest.fixture
def rockets(ideathon, team_of):
    """(the team Rockets, the place of its leader)"""
    return team_of(ideathon, "Asha Rao", "Rockets")


@pytest.fixture
def ravi(ideathon, place_of):
    return place_of(ideathon, "Ravi Kumar")


def question(team, place) -> JoinRequest:
    return JoinRequest.objects.get(team=team, registration=place)


def names(teams):
    return [team.name for team in teams]


# --- Which teams somebody sees ------------------------------------------------------------------


def test_only_teams_that_have_room_and_want_people_show(ideathon, team_of, place_of):
    rockets, comets, full, private = (team_of(ideathon, f"Leader {name}", name)[0] for name in ("Rockets", "Comets", "Full House", "Just Us"))
    new_team(ideathon, "Nobody Yet")  # the organisers made it, and there is no leader who could answer
    for n in range(2):
        join(place_of(ideathon, f"Friend {n}"), full)
    looking.say_who(private.members.get().registration, takes_people=False, looks_for="")
    looking.say_who(rockets.members.get().registration, takes_people=True, looks_for="Somebody who can design")
    teams = looking.teams_with_room(ideathon)
    assert names(teams) == ["Rockets", "Comets"] and [team.size for team in teams] == [1, 1]


def test_others_see_nothing_of_the_people_in_a_team(ideathon, rockets, ravi, page_of):
    team, asha = rockets
    looking.say_who(asha, takes_people=True, looks_for="Somebody who can design")
    ideas.send_idea(asha, title="Bins that call", words="A sensor in each bin.", links={})
    assert "1 team has a free place." in page_of(ravi.person, "own_team", ideathon.slug)
    pages = page_of(ravi.person, "own_team_find", ideathon.slug) + page_of(ravi.person, "own_team_ask", ideathon.slug, team.pk)
    assert "Rockets" in pages and "1 of 3 people" in pages and "Looks for: Somebody who can design" in pages
    assert "Asha" not in pages and "Bins that call" not in pages


def test_when_nobody_can_ask(ideathon, rockets, ravi, judge_at, page_of):
    """Where teams are locked, where the organisers don't want it, and once the event is over."""
    team, slug = rockets[0], ideathon.slug

    def closed(reason):
        event = Event.objects.get(pk=ideathon.pk)
        ravi.refresh_from_db()
        with pytest.raises(TeamError, match=reason):
            looking.ask(ravi, team)
        assert "Find a team" not in page_of(ravi.person, "own_team", slug)
        assert "Teams with a free place" not in page_of(ravi.person, "own_team_find", slug)  # it leads back to the page about their team
        return not looking.can_ask(event)

    assert looking.can_ask(ideathon)
    set_rules(ideathon, people_can_ask=False)
    assert closed("Nobody can ask a team here any more.")
    set_rules(ideathon, people_can_ask=True, people_make_teams=False)
    assert closed("The organisers have locked teams.")
    set_rules(ideathon, people_make_teams=True)
    [sheet] = give(judge_at(ideathon), make_round(ideathon, "First look"), team)
    assert closed("The first round has begun, so nobody can join a team any more.")
    sheet.delete()
    set_rules(ideathon, largest=1)
    assert closed("Nobody can ask a team here any more.")
    set_rules(ideathon, largest=3)
    Event.objects.filter(pk=ideathon.pk).update(starts_at=timezone.now() - timedelta(hours=3), ends_at=timezone.now() - timedelta(hours=1))
    assert closed("Nobody can ask a team here any more.")


def test_once_the_judges_have_their_teams_somebody_can_still_join_one(ideathon, rockets, ravi, judge_at, page_of, admin_user):
    """The others stay as they are, and that goes on until the first round begins."""
    (team, asha), slug = rockets, ideathon.slug
    soon = timezone.now() + timedelta(hours=1)
    [sheet] = give(judge_at(ideathon), make_round(ideathon, "First look", opens_at=soon, closes_at=soon + timedelta(hours=1)), team)
    looking.say_who(asha, takes_people=False, looks_for="")
    assert "Ask the organisers to put you in one." in page_of(ravi.person, "own_team", slug)
    page = page_of(ravi.person, "own_team_find", slug)
    assert "No team has a free place right now" in page and "Ask the organisers to put you in one." in page and "Start a team" not in page
    looking.say_who(asha, takes_people=True, looks_for="")
    page = page_of(ravi.person, "own_team", slug)
    assert "1 team has a free place." in page and "Start my team" not in page and "Or start your own" not in page
    with pytest.raises(TeamError, match="The judges know which teams they mark, so nobody can start or leave one any more."):
        start_team(ravi, "Owls", [])
    page_of(ravi.person, "own_team_ask", slug, team.pk, send={"words": ""})
    page = page_of(asha.person, "own_team", slug)
    assert "Ravi Kumar wants to join your team" in page and 'data-testid="add-teammate"' in page and "Others can ask to join" in page
    assert "nobody can start or leave one any more." in page and "Leave this team" not in page
    assert "Whoever has no team can still ask one" in page_of(admin_user, "event_teams", slug)
    page = page_of(asha.person, "own_team_answer", slug, question(team, ravi).pk, send={"answer": "yes"})
    assert "Ravi Kumar is in your team now" in page and membership_of(ravi).team == team and "Take out" not in page
    assert list(team.assignments.all()) == [sheet]
    ideathon.rounds.update(opens_at=timezone.now())
    page = page_of(asha.person, "own_team", slug)
    assert "Others can ask to join" not in page and 'data-testid="add-teammate"' not in page
    assert "Whoever has no team" not in page_of(admin_user, "event_teams", slug)


# --- Asking -------------------------------------------------------------------------------------


def test_somebody_asks_and_the_leader_says_yes(ideathon, rockets, ravi, team_of, page_of):
    team, asha = rockets
    comets, _ = team_of(ideathon, "Kiran Das", "Comets")
    ravi.person.branch, ravi.person.year_of_study, ravi.person.institution = "CSE", "3", "Another College"
    ravi.person.save()
    slug = ideathon.slug
    page = page_of(ravi.person, "own_team_ask", slug, team.pk, send={"words": "I know Python."})
    assert "Rockets knows that you want to join." in page and "You asked. Their leader still has to answer." in page
    page_of(ravi.person, "own_team_ask", slug, comets.pk, send={"words": ""})
    letter = read_by(asha.person, "wants-to-join")
    assert "Ravi Kumar wants to join Rockets\n" in letter and "Ravi Kumar (CSE, year 3, Another College) asks whether they can join Rockets at Idea Sprint." in letter
    assert "I know Python." in letter and "Your team has 1 of 3 people now." in letter

    page = page_of(asha.person, "own_team", slug)
    assert "Ravi Kumar wants to join your team" in page and "CSE, year 3, Another College: “I know Python.”" in page
    page = page_of(asha.person, "own_team_answer", slug, question(team, ravi).pk, send={"answer": "yes"})
    assert "Ravi Kumar is in your team now, and gets an email." in page and "wants to join your team" not in page
    assert membership_of(ravi).team == team and not membership_of(ravi).is_leader
    letter = read_by(ravi.person, "joined-a-team")
    assert "Asha Rao said yes: you're in Rockets at Idea Sprint now." in letter and "Members: Asha Rao, Ravi Kumar" in letter
    assert not looking.who_asks(comets).exists()  # the others needn't answer any more
    assert "Find a team" not in page_of(ravi.person, "own_team", slug)


def test_a_no_is_for_good_and_no_email(ideathon, rockets, ravi, page_of):
    team, asha = rockets
    looking.ask(ravi, team)
    page = page_of(asha.person, "own_team_answer", ideathon.slug, question(team, ravi).pk, send={"answer": "no"})
    assert "You said no to Ravi Kumar." in page and membership_of(ravi) is None and told("joined-a-team") == set()
    page = page_of(ravi.person, "own_team", ideathon.slug)
    assert "They said no. Ask another team." in page and "Find a team" not in page  # there is no other one
    assert looking.teams_to_ask(ravi) == []
    with pytest.raises(TeamError, match="Rockets said no already."):
        looking.ask(ravi, team)
    with pytest.raises(TeamError, match="They don't ask any more."):
        looking.answer(asha, question(team, ravi).pk, yes=True)
    page_of(asha.person, "own_team_add", ideathon.slug, send={"mate-who": ravi.person.email})  # the leader can think again
    assert membership_of(ravi).team == team


def test_one_email_while_somebody_waits(ideathon, rockets, ravi, place_of):
    team, asha = rockets
    neha, kiran = place_of(ideathon, "Neha Joshi"), place_of(ideathon, "Kiran Das")
    looking.ask(ravi, team, "First")
    looking.ask(ravi, team, "Twice")  # a second tap
    looking.ask(neha, team)
    assert OutboxEmail.objects.filter(about="wants-to-join").count() == 1 and question(team, ravi).words == "First"
    for place in (ravi, neha):
        assert looking.take_back(place, team)
    assert not looking.take_back(ravi, team)
    looking.ask(ravi, team)  # the leader has heard of this one
    assert OutboxEmail.objects.filter(about="wants-to-join").count() == 1
    looking.take_back(ravi, team)
    looking.ask(kiran, team)
    assert OutboxEmail.objects.filter(about="wants-to-join", person=asha.person).count() == 2


def test_three_teams_at_once(ideathon, ravi, team_of, page_of):
    teams = [team_of(ideathon, f"Leader {n}", f"Team {n}")[0] for n in range(1, 5)]
    for team in teams[:3]:
        looking.ask(ravi, team)
    page = page_of(ravi.person, "own_team_ask", ideathon.slug, teams[3].pk, send={"words": ""})
    assert "You asked 3 teams already. Wait until one answers, or take a question back." in page
    page = page_of(ravi.person, "own_team_ask", ideathon.slug, teams[0].pk, send={"back": "1"})
    assert "You took back your question to Team 1." in page and "2 other teams have a free place." in page
    looking.ask(ravi, teams[3])
    assert [one.team.name for one in looking.asked_by(ravi)] == ["Team 2", "Team 3", "Team 4"]


def test_the_last_place(ideathon, rockets, ravi, place_of, page_of):
    """Whoever still waits when a team is full can be let in once somebody has left."""
    team, asha = rockets
    neha, kiran = place_of(ideathon, "Neha Joshi"), place_of(ideathon, "Kiran Das")
    for place in (ravi, neha, kiran):
        looking.ask(place, team)
    for place in (ravi, neha):
        looking.answer(asha, question(team, place).pk, yes=True)
    with pytest.raises(TeamError, match="Your team already has 3 members"):
        looking.answer(asha, question(team, kiran).pk, yes=True)
    page = page_of(asha.person, "own_team", ideathon.slug)
    assert "Kiran Das wants to join your team" in page and "Your team is full, so somebody has to leave it first." in page and 'value="yes"' not in page
    assert "It is full by now." in page_of(kiran.person, "own_team", ideathon.slug)
    remove_teammate(asha, membership_of(ravi).pk)
    looking.answer(asha, question(team, kiran).pk, yes=True)
    assert membership_of(kiran).team == team
    with pytest.raises(TeamError, match="Rockets has no free place any more."):
        looking.ask(ravi, team)


def test_somebody_who_left_can_ask_again(rockets, ravi):
    team, asha = rockets
    looking.ask(ravi, team)
    looking.answer(asha, question(team, ravi).pk, yes=True)
    leave(ravi)
    assert looking.asked_by(ravi) == []
    looking.ask(ravi, team, "Can I come back?")
    assert question(team, ravi).words == "Can I come back?" and question(team, ravi).said_yes is None


def test_whoever_found_another_way_does_not_ask_any_more(ideathon, rockets, ravi, team_of, place_of):
    team, asha = rockets
    comets, _ = team_of(ideathon, "Kiran Das", "Comets")
    neha = place_of(ideathon, "Neha Joshi")
    looking.ask(ravi, team)
    looking.ask(neha, team)
    put_in_team(ideathon, [ravi], comets)  # an organiser helped
    cancel(neha, by=neha.person)
    assert not looking.who_asks(team).exists()
    with pytest.raises(TeamError, match="They may be in another team by now."):
        looking.answer(asha, question(team, ravi).pk, yes=True)
    with pytest.raises(TeamError, match="You're in a team already."):
        looking.ask(ravi, team)


# --- Who may do what ----------------------------------------------------------------------------


def test_only_the_leader_answers(ideathon, rockets, ravi, place_of, team_of, page_of):
    team, asha = rockets
    neha = place_of(ideathon, "Neha Joshi")
    _, kiran = team_of(ideathon, "Kiran Das", "Comets")
    join(neha, team)
    looking.ask(ravi, team)
    asks, slug = question(team, ravi), ideathon.slug
    assert "wants to join your team" not in page_of(neha.person, "own_team", slug)
    for other in (neha, kiran):  # a member of the team, and the leader of another one
        page_of(other.person, "own_team_answer", slug, asks.pk, send={"answer": "yes"})
        assert membership_of(ravi) is None


def test_a_team_of_another_event(make_event, client, ravi, team_of):
    other, _ = team_of(make_event(kind="ideathon", title="Other", kl_only=False, teams=(1, 3)), "Kiran Das", "Comets")
    client.force_login(ravi.person)
    assert client.post(reverse("own_team_ask", args=[ravi.event.slug, other.pk]), {"words": ""}).status_code == 404
    assert client.get(reverse("own_team_find", args=[other.event.slug])).status_code == 404  # no place there


def test_the_leader_says_who_they_look_for(ideathon, rockets, ravi, page_of):
    team, asha = rockets
    slug = ideathon.slug
    page = page_of(asha.person, "own_team", slug)
    assert "2 places are free, and people without a team can see that. Say who you look for" in page
    page = page_of(asha.person, "own_team_looking", slug, send={"takes_people": "on", "looks_for": "Somebody who can design"})
    assert "You look for: Somebody who can design" in page
    page = page_of(asha.person, "own_team_looking", slug, send={"looks_for": ""})
    assert "Nobody can ask to join" in page and looking.teams_with_room(ideathon) == []
    join(ravi, team)
    page_of(ravi.person, "own_team_looking", slug, send={"takes_people": "on", "looks_for": "Anyone"})  # not the leader
    team.refresh_from_db()
    assert not team.takes_people


def test_a_long_list_asks_the_database_no_more(ideathon, ravi, team_of, client):
    client.force_login(ravi.person)

    def queries():
        with CaptureQueriesContext(connection) as asked:
            for name in ("own_team", "own_team_find"):
                assert client.get(reverse(name, args=[ideathon.slug])).status_code == 200
        return len(asked)

    teams = [team_of(ideathon, f"Leader {n}", f"Team {n}")[0] for n in range(2)]
    looking.ask(ravi, teams[0])
    queries()  # the first pages of all look up what the website keeps for a while
    before = queries()
    for n in range(2, 12):
        team_of(ideathon, f"Leader {n}", f"Team {n}")
    looking.ask(ravi, teams[1])
    assert queries() == before


@pytest.mark.parametrize(("details", "words"), [
    ({}, ""), ({"branch": "CSE", "year_of_study": "3"}, "CSE, year 3"), ({"branch": "CSE", "year_of_study": "3rd year"}, "CSE, 3rd year"),
    ({"institution": "Another College"}, "Another College"), ({"branch": "ECE", "institution": "KL University", "student_id": "2300000001"}, "ECE"),
])
def test_what_is_said_about_somebody(make_person, details, words):
    """As far as it is known, and the college only where it is another one."""
    assert make_person(full_name="Ravi Kumar", **{"institution": "", **details}).studies == words
