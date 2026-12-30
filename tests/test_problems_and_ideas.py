"""What teams work on: the organisers make a list of problem statements, each team picks one, and sends in its idea before the last moment."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from access.services import change_job, give_job
from events.models import Event
from teams import ideas
from teams.forms import ProblemsForm
from teams.models import Problem, Team
from teams.selectors import problems_of, rules_of
from teams.services import TeamError, join, set_rules
from tests.marking import give, make_round
from tests.reading import words


@pytest.fixture
def ideathon(make_event, organiser):
    event = make_event(kind="ideathon", title="Idea Sprint", kl_only=False, teams=(1, 3))
    give_job(event, organiser, "organiser")
    return event


def titles(event):
    return [f"{problem.position} {problem.title}" for problem in event.problems.all()]


# --- The list of problem statements -------------------------------------------------------------


@pytest.mark.parametrize(("typed", "problems"), [
    ("Waste bins\n\n  Traffic   at the gate  \n", [("Waste bins", ""), ("Traffic at the gate", "")]),
    ("1. Waste bins\n2) Traffic\n- Water\n• Light", [("Waste bins", ""), ("Traffic", ""), ("Water", ""), ("Light", "")]),
    ("3D printing for all\n24 hour library", [("3D printing for all", ""), ("24 hour library", "")]),
    ("1\tWaste bins\tThey are full by noon\n2\tTraffic\t", [("Waste bins", "They are full by noon"), ("Traffic", "")]),
    ('Waste bins\t"Full by noon.\nNobody empties them."\nTraffic\tAt 9', [("Waste bins", "Full by noon.\nNobody empties them."), ("Traffic", "At 9")]),
])
def test_a_list_is_typed_or_copied(ideathon, typed, problems):
    form = ProblemsForm({"lines": typed}, event=ideathon)
    assert form.is_valid() and form.cleaned_data["lines"] == problems


def test_a_long_problem_gets_a_shorter_title(ideathon):
    long = "How can we " + "help everyone " * 20
    form = ProblemsForm({"lines": f"{long}\tMore words"}, event=ideathon)
    assert form.is_valid()
    [(title, details)] = form.cleaned_data["lines"]
    assert len(title) <= 200 and title.endswith("help…") and details == f"{long.strip()}\nMore words"


def test_organisers_make_the_list(ideathon, organiser, team_of, page_of):
    slug = ideathon.slug
    assert "No problem statements yet" in page_of(organiser, "event_problems", slug)
    page = page_of(organiser, "event_problems_add", slug, send={"lines": "Waste bins\nTraffic\nWater"})
    assert "3 problem statements are on the list now." in page and "No team yet" in page
    page = page_of(organiser, "event_problems_add", slug, send={"lines": "traffic\nLight"})
    assert "1 problem statement is on the list now." in page and "1 was on it already." in page
    page_of(organiser, "event_problem_add", slug, send={"title": "Food", "details": "In the canteen", "most_teams": "2"})
    assert titles(ideathon) == ["1 Waste bins", "2 Traffic", "3 Water", "4 Light", "5 Food"]
    food = ideathon.problems.get(title="Food")
    assert "At least 1, or leave it empty." in page_of(organiser, "event_problem", slug, food.pk, send={"title": "Food", "most_teams": "0"})
    page_of(organiser, "event_problems", slug, send={"problem": food.pk, "move": "up"})
    page_of(organiser, "event_problems", slug, send={"problem": ideathon.problems.get(title="Waste bins").pk, "move": "down"})
    assert titles(ideathon) == ["1 Traffic", "2 Waste bins", "3 Water", "4 Food", "5 Light"]

    team, place = team_of(ideathon, "Asha Rao", "Rockets")
    ideas.pick(place, food)
    page = page_of(organiser, "event_problems", slug)
    assert "1 team: Rockets · 1 more can pick it" in page and "1 of 1 teams have picked one" in page
    assert "1 team has picked it, and need" not in page and "1 team has picked this one." in page_of(organiser, "event_problem", slug, food.pk)
    page_of(organiser, "event_problem_delete", slug, food.pk, send={})
    team.refresh_from_db()
    assert team.problem is None and titles(ideathon) == ["1 Traffic", "2 Waste bins", "3 Water", "4 Light"]


def test_who_may_change_the_list(ideathon, organiser, make_event, make_person, page_of):
    [problem] = [ideas.save_problem(Problem(event=ideathon, title="Waste bins"))]
    helper, slug = make_person(), ideathon.slug
    give_job(ideathon, helper, "volunteer")
    assert page_of(helper, "event_problems", slug) == page_of(helper, "event_ideas", slug) == 403
    change_job(ideathon.jobs.get(person=organiser), switches={"edit_teams": False})
    page = page_of(organiser, "event_problems", slug)
    assert "Waste bins" in page and "Add one" not in page and "From a file" not in page and "Change" not in page
    for name, *args in (("event_problems",), ("event_problem_add",), ("event_problems_add",), ("event_problem", problem.pk), ("event_problem_delete", problem.pk)):
        assert page_of(organiser, name, slug, *args, send={"problem": problem.pk, "move": "up"}) == 403
    assert page_of(organiser, "team_rules", slug) == 403
    session = make_event(kind="session")
    give_job(session, organiser, "organiser")
    assert page_of(organiser, "event_problems", session.slug) == page_of(organiser, "event_ideas", session.slug) == 404


# --- A team picks one ----------------------------------------------------------------------------


def test_a_team_picks_a_problem(ideathon, team_of, place_of, page_of, make_event, make_person):
    team, asha = team_of(ideathon, "Asha Rao", "Rockets")
    ravi = place_of(ideathon, "Ravi Kumar")
    join(ravi, team)
    ideas.add_problems(ideathon, [("Waste bins", "They are full by noon."), ("Traffic", "")])
    waste, traffic = ideathon.problems.all()
    slug = ideathon.slug
    assert "Pick a problem" in page_of(asha.person, "own_team", slug)
    page = page_of(ravi.person, "own_problem", slug)  # not only the leader
    assert "1. Waste bins" in page and "They are full by noon." in page
    page = page_of(ravi.person, "own_problem", slug, send={"problem": waste.pk})
    assert "Your problem statement is “Waste bins”." in page and "Pick another problem" in page and 'data-testid="pick-a-problem"' not in page
    assert "This is yours now." in page_of(asha.person, "own_problem", slug)
    page_of(asha.person, "own_problem", slug, send={"problem": traffic.pk})
    team.refresh_from_db()
    assert team.problem == traffic and team.idea_by is None  # nobody has sent in an idea yet
    ideas.send_idea(asha, title="Bins that call", words="", links={})
    page = page_of(ravi.person, "own_problem", slug, send={"problem": waste.pk})
    assert "Last changed by Ravi Kumar on" in page and "Last changed by Asha Rao" not in page

    elsewhere = ideas.save_problem(Problem(event=make_event(kind="ideathon"), title="Elsewhere"))
    assert page_of(asha.person, "own_problem", slug, send={"problem": elsewhere.pk}) == 404
    alone = place_of(ideathon, "Kiran Das")
    assert "You need a team first." in page_of(alone.person, "own_problem", slug)
    assert page_of(make_person(), "own_problem", slug) == 404


def test_only_so_many_teams_get_a_problem(ideathon, team_of, page_of):
    waste = ideas.save_problem(Problem(event=ideathon, title="Waste bins", most_teams=1))
    _, asha = team_of(ideathon, "Asha Rao", "Rockets")
    _, ravi = team_of(ideathon, "Ravi Kumar", "Comets")
    assert "1 more team can pick it." in page_of(ravi.person, "own_problem", ideathon.slug)
    ideas.pick(asha, waste)
    ideas.pick(asha, waste)  # again: they have it already
    page = page_of(ravi.person, "own_problem", ideathon.slug)
    assert "Full" in page and "Pick this one" not in page
    page = page_of(ravi.person, "own_problem", ideathon.slug, send={"problem": waste.pk})
    assert "Another team was faster: “Waste bins” is full now. Pick another one." in page
    assert [problem.left for problem in problems_of(ideathon)] == [0]


def test_the_problems_come_later(client, ideathon, organiser, team_of, page_of):
    ideas.add_problems(ideathon, [("Waste bins", "")])
    team, asha = team_of(ideathon, "Asha Rao", "Rockets")
    public = reverse("event_detail", args=[ideathon.slug])
    assert "Problem statements to pick from" in client.get(public).content.decode()
    set_rules(ideathon, problems_from=timezone.now() + timedelta(days=1))
    client.logout()
    assert "Waste bins" not in client.get(public).content.decode()
    page = page_of(asha.person, "own_team", ideathon.slug)
    assert "The problem statements come on" in page and "See the list" not in page
    assert "Waste bins" not in page_of(asha.person, "own_problem", ideathon.slug)
    with pytest.raises(TeamError, match="aren't out yet"):
        ideas.pick(asha, ideathon.problems.get())
    assert "Teams see them from" in page_of(organiser, "event_problems", ideathon.slug)


# --- A team sends in its idea ----------------------------------------------------------------------


def test_a_team_sends_in_its_idea(ideathon, organiser, team_of, place_of, page_of):
    team, asha = team_of(ideathon, "Asha Rao", "Rockets")
    ravi = place_of(ideathon, "Ravi Kumar")
    join(ravi, team)
    team_of(ideathon, "Kiran Das", "Comets")
    slug, idea = ideathon.slug, {"project_title": "Bins that call", "project_description": "A sensor\nin each bin.", "link": "https://example.com/slides"}
    assert "Send in your idea" in page_of(asha.person, "own_team", slug)
    assert "This field is required." in page_of(asha.person, "own_idea", slug, send={**idea, "project_title": ""})
    assert "Enter a valid URL." in page_of(asha.person, "own_idea", slug, send={**idea, "link": "javascript:alert(1)"})
    page = page_of(asha.person, "own_idea", slug, send=idea)
    assert "Everyone in Rockets can change it until the last moment." in page and "Bins that call" in page
    assert "Last changed by Asha Rao" in page and "A sensor<br>in each bin." in page and 'data-testid="send-an-idea"' not in page
    page_of(ravi.person, "own_idea", slug, send=idea)  # nothing is different
    team.refresh_from_db()
    assert team.idea_by == asha.person
    page_of(ravi.person, "own_idea", slug, send={**idea, "link": ""})
    team.refresh_from_db()
    assert team.idea_by == ravi.person and team.link == ""

    page = words(page_of(organiser, "event_ideas", slug))
    assert "1 of 2 teams have sent theirs in All 2 Something is missing 1 Complete 1" in page and "Last changed by Ravi Kumar" in page
    assert "Comets Nothing yet" in page and "Rockets Bins that call Idea Bins that call" in page  # with a few teams, everything is open to read
    page = words(page_of(organiser, "event_ideas", slug, query="?show=missing"))
    assert "Comets Nothing yet" in page and "Bins that call" not in page


def test_nothing_changes_after_the_last_moment(ideathon, organiser, team_of, page_of):
    ideas.add_problems(ideathon, [("Waste bins", "")])
    waste = ideathon.problems.get()
    team, asha = team_of(ideathon, "Asha Rao", "Rockets")
    ideas.pick(asha, waste)
    set_rules(ideathon, ideas_until=timezone.now() - timedelta(minutes=1))
    page = page_of(asha.person, "own_team", ideathon.slug)
    assert "The last moment for this was" in page and "Ask the organisers if something has to change." in page
    assert "Pick another problem" not in page and "Send in your idea" not in page
    for change in (lambda: ideas.pick(asha, waste), lambda: ideas.send_idea(asha, title="Bins", words="", links={})):
        with pytest.raises(TeamError, match="The last moment for this was"):
            change()
    ideas.change_work(team, organiser, problem=None, category="", title="Bins", words="", links={})  # the organisers still can
    assert Team.objects.with_an_idea().get() == team


@pytest.fixture
def hackathon(make_event, organiser):
    """It starts in three days and goes on for 24 hours."""
    morning = timezone.localtime().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=3)
    event = make_event(kind="hackathon", title="Build Day", teams=(1, 3), starts_at=morning, ends_at=morning + timedelta(days=1))
    give_job(event, organiser, "organiser")
    return event


def begin(event) -> Event:
    """The same event, one hour after it has started."""
    longer = event.ends_at - event.starts_at
    Event.objects.filter(pk=event.pk).update(starts_at=timezone.now() - timedelta(hours=1), ends_at=timezone.now() - timedelta(hours=1) + longer)
    return Event.objects.get(pk=event.pk)


def test_a_hackathon_takes_projects_from_its_start_on(hackathon, organiser, team_of, page_of):
    team, asha = team_of(hackathon, "Asha Rao", "Rockets")
    slug, project = hackathon.slug, {"project_title": "Bins that call", "code_link": "https://example.com/code"}
    page = page_of(asha.person, "own_team", slug)
    assert "You hand in your project here" in page and "a few words and links to your slides, your code and a short video." in page
    assert "Send in your project" not in page and "Pick a problem" not in page
    assert "Everyone in a team can send its project in from " in page_of(organiser, "event_ideas", slug)
    assert "Teams send in their project from " in page_of(organiser, "event_home", slug)
    assert "You hand in your project here" in page_of(asha.person, "own_idea", slug, send=project)
    with pytest.raises(TeamError, match="You can send this in from "):
        ideas.send_idea(asha, title="Bins that call", words="", links={})
    ideas.add_problems(hackathon, [("Waste bins", "")])
    assert "See the list" in page_of(asha.person, "own_team", slug)  # they can choose before the day

    begin(hackathon)
    assert "Send in your project" in page_of(asha.person, "own_team", slug)
    page = page_of(asha.person, "own_idea", slug, send=project)
    assert "What you work on" in page and "Bins that call" in page and "Change your project" in page
    assert "Still missing: the link to a short video" in page
    assert "Rockets Bins that call Not complete" in (page := words(page_of(organiser, "event_ideas", slug)))
    assert "0 of 1 teams have sent everything in" in page and "Still missing: the link to a short video" in page
    assert "0 of 1 team have sent in everything." in words(page_of(organiser, "event_home", slug))
    page = page_of(asha.person, "own_idea", slug, send={**project, "video_link": "https://example.com/video"})
    assert "Still missing" not in page and 'href="https://example.com/video"' in page  # slides are welcome, but nobody is asked for them again
    team.refresh_from_db()
    assert team.links == {"Code": "https://example.com/code", "Video": "https://example.com/video"}


def test_a_hackathon_can_ask_for_projects_before_its_start(hackathon, team_of, page_of):
    _, asha = team_of(hackathon, "Asha Rao", "Rockets")
    set_rules(hackathon, ideas_until=hackathon.starts_at - timedelta(days=1))
    page = page_of(asha.person, "own_team", hackathon.slug)
    assert "Send in your project" in page and "You hand in your project here" not in page


def test_every_event_says_which_links_it_wants(ideathon, organiser, team_of, judge_at, page_of):
    team, asha = team_of(ideathon, "Asha Rao", "Rockets")
    slug, idea = ideathon.slug, {"project_title": "Bins that call", "code_link": "example.com/code", "video_link": "https://example.com/video"}
    form = {"smallest": 1, "largest": 3, "people_make_teams": "on", "people_can_ask": "on", "has_problems": "True", "by_category": "False"}
    page = page_of(asha.person, "own_idea", slug)
    assert "Link to your slides" in page and "Link to your code" not in page and "Link to a short video" not in page
    page_of(asha.person, "own_idea", slug, send=idea)
    team.refresh_from_db()
    assert team.links == {}

    assert "A link to their code" in page_of(organiser, "team_rules", slug)
    page_of(organiser, "team_rules", slug, send={**form, "asks_for_code": "on"})
    page = page_of(asha.person, "own_idea", slug)
    assert "Link to your code" in page and "Link to a short video" not in page
    page_of(asha.person, "own_idea", slug, send=idea)
    team.refresh_from_db()
    assert team.links == {"Code": "https://example.com/code"}

    first = make_round(ideathon, "First look", opens_at=timezone.now() - timedelta(hours=1))
    judge = judge_at(ideathon)
    [sheet] = give(judge, first, team)
    assert 'href="https://example.com/code"' in page_of(judge.person, "judge_sheet", sheet.pk)

    page_of(organiser, "team_rules", slug, send=form)  # not asked for any more: what a team gave stays
    page_of(asha.person, "own_idea", slug, send={"project_title": "Bins that sing"})
    team.refresh_from_db()
    assert team.project_title == "Bins that sing" and team.links == {"Code": "https://example.com/code"}


def test_an_event_can_ask_for_other_links(ideathon, organiser, team_of, judge_at, page_of):
    team, asha = team_of(ideathon, "Asha Rao", "Rockets")
    slug, idea = ideathon.slug, {"project_title": "Bins that call", "more_website": "bins.example.com", "more_photos_of_it": ""}
    form = {"smallest": 1, "largest": 3, "people_make_teams": "on", "people_can_ask": "on", "has_problems": "True", "by_category": "False"}
    for typed, why in (("video", "There is a box for “video” already."), ("\n".join(map(str, range(11))), "10 are the most.")):
        assert why in words(page_of(organiser, "team_rules", slug, send={**form, "more_links": typed}))
    page_of(organiser, "team_rules", slug, send={**form, "more_links": " Website \nPhotos of it\n\nwebsite"})
    ideathon.refresh_from_db()
    assert rules_of(ideathon).more_links == ["Website", "Photos of it"]

    assert "You can also add: Website, Photos of it." in page_of(asha.person, "own_team", slug)
    assert "Website (optional)" in words(page_of(asha.person, "own_idea", slug))
    assert "Enter a valid URL." in page_of(asha.person, "own_idea", slug, send={**idea, "more_website": "ours"})
    page = page_of(asha.person, "own_idea", slug, send=idea)
    team.refresh_from_db()
    assert team.links == {"Website": "https://bins.example.com"} and 'href="https://bins.example.com"' in page and "Photos of it" not in page
    [sheet] = give(judge_at(ideathon), make_round(ideathon, "First look", opens_at=timezone.now() - timedelta(hours=1)), team)
    assert 'href="https://bins.example.com"' in page_of(sheet.faculty.person, "judge_sheet", sheet.pk)

    page_of(organiser, "team_rules", slug, send=form)  # not asked for any more: what a team gave stays, and it can still change that
    page = page_of(asha.person, "own_idea", slug)
    assert 'name="more_website"' in page and "more_photos_of_it" not in page
    page_of(organiser, "event_team_work", slug, team.pk, send={"project_title": "Bins", "more_website": ""})
    team.refresh_from_db()
    assert team.links == {} and team.project_title == "Bins"


# --- How teams work here ---------------------------------------------------------------------------


def test_the_rules_for_teams(ideathon, organiser, admin_user, make_event, page_of):
    slug, form = ideathon.slug, {"smallest": 2, "largest": 4, "people_make_teams": "on", "has_problems": "True", "by_category": "False"}
    page = page_of(organiser, "team_rules", slug, query="?next=/manage/x/problems/")
    assert "People make their own teams" in page and "The last moment for the teams" in page
    late = f"{timezone.localtime(ideathon.ends_at + timedelta(hours=1)):%Y-%m-%dT%H:%M}"
    assert "Teams need some time to pick one" in page_of(organiser, "team_rules", slug, send={**form, "problems_from": late})
    soon = f"{timezone.localtime(ideathon.starts_at):%Y-%m-%dT%H:%M}"
    assert "Saved." in page_of(organiser, "team_rules", slug, send={**form, "people_make_teams": "", "ideas_until": soon})
    ideathon.refresh_from_db()
    rules = rules_of(ideathon)
    assert (rules.size, rules.people_make_teams, f"{timezone.localtime(rules.ideas_until):%Y-%m-%dT%H:%M}") == ("2 to 4", False, soon)

    hackathon = make_event(kind="hackathon")  # there, only an admin locks the teams
    give_job(hackathon, organiser, "organiser")
    assert "People make their own teams" not in page_of(organiser, "team_rules", hackathon.slug)
    page_of(organiser, "team_rules", hackathon.slug, send={**form, "people_make_teams": ""})
    hackathon.refresh_from_db()
    assert rules_of(hackathon).people_make_teams and rules_of(hackathon).size == "2 to 4"
    assert "People make their own teams" in page_of(admin_user, "team_rules", hackathon.slug)


def test_where_it_stands_on_the_event_page(ideathon, organiser, team_of, page_of):
    slug = ideathon.slug
    page = page_of(organiser, "event_home", slug)
    assert "None yet. Each team picks one from your list." in page and "Make the list" in page
    ideas.add_problems(ideathon, [("Waste bins", ""), ("Traffic", "")])
    team, asha = team_of(ideathon, "Asha Rao", "Rockets")
    team_of(ideathon, "Ravi Kumar", "Comets")
    ideas.pick(asha, ideathon.problems.first())
    ideas.send_idea(asha, title="Bins that call", words="", links={})
    page = page_of(organiser, "event_home", slug)
    assert "2 problem statements. 1 of 2 teams have picked one." in page and "1 of 2 teams have sent in their idea. They can until" in page
