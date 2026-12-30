"""Teams are sorted into categories, such as Health and Farming, and each of them has a best team: the marks say which one."""

import pytest
from django.urls import reverse

from access.services import change_job, give_job
from home.again import set_up_at
from home.exports import build_export
from judging import rubric
from judging.prizes import best_in_each, parts_of, suggestions
from judging.selectors import ranking, standings
from teams.ideas import add_problems, pick, sort_into
from teams.models import Problem
from teams.selectors import categories_of, category_names, rules_of, what_teams_lack, work_of
from teams.services import set_rules, set_up_like
from tests.excel import rows_of
from tests.marking import give, give_marks, make_round
from tests.reading import words

NAMES = ["Health", "Farming"]
IDEA = {"project_title": "Smart Bins", "project_description": "They say when they are full.", "link": "https://slides.example.com/1"}


@pytest.fixture
def ideathon(make_event, organiser):
    event = make_event(kind="ideathon", title="Idea Sprint", kl_only=False, teams=(1, 3))
    give_job(event, organiser, "organiser", switches={"see_marks": True})
    set_rules(event, by_category=True, categories=NAMES)
    return event


@pytest.fixture
def marked(ideathon, judge_at, team_of):
    """Teams with a category and marks in one round: marked(Rocket=("Health", 5), Comet=("Farming", None)). None: no marks."""

    def make(**teams):
        judge, round_, made = judge_at(ideathon), make_round(ideathon), {}
        for name, (category, stars) in teams.items():
            made[name], _ = team_of(ideathon, f"Someone of {name}", name)
            sort_into([made[name]], category)
            if stars is not None:
                give_marks(*give(judge, round_, made[name]), stars)
        return made

    return make


def says(event, way="category", **how) -> list[str]:
    """The prizes and who gets them: ["1st place: Rocket", "2nd place: Comet or Lotus", "3rd place: "]."""
    return [f"{one.name}: {' or '.join(team.name for team in one.teams)}" for one in suggestions(event, way, **how)]


def named(event) -> list[str]:
    event.refresh_from_db()
    return rules_of(event).categories


def sorted_into(event) -> dict[str, list[str]]:
    return {name: [team.name for team in teams] for name, teams in categories_of(event).items()}


# --- Which categories there are, and which one a team has -------------------------------------------


def test_organisers_name_the_categories(ideathon, organiser, page_of, team_of):
    page = page_of(organiser, "team_rules", ideathon.slug)
    assert "Health\nFarming</textarea>" in page
    send = {"smallest": 1, "largest": 3, "has_problems": "False", "by_category": "True",
            "categories": " Clean   water\r\nHEALTH\r\n---\r\nHealth\r\n\r\nclean water!"}
    page_of(organiser, "team_rules", ideathon.slug, send=send)
    assert named(ideathon) == ["Clean water", "HEALTH"]  # each once, as it was typed first
    team_of(ideathon, "Asha", "Rocket")
    assert "Each team is in a category: Clean water, HEALTH." in words(page_of(organiser, "event_teams", ideathon.slug))
    page = words(page_of(organiser, "team_rules", ideathon.slug, send=send | {"categories": "x" * 151}))
    assert "is too long: 150 letters are the most." in page and named(ideathon) == ["Clean water", "HEALTH"]
    page_of(organiser, "team_rules", ideathon.slug, send=send | {"categories": ""})
    assert named(ideathon) == [] and "a category:" not in page_of(organiser, "event_teams", ideathon.slug)


def test_a_no_keeps_the_names_and_shows_them_to_nobody(ideathon, organiser, page_of, team_of):
    team, place = team_of(ideathon, "Asha", "Rocket")
    form = {"smallest": 1, "largest": 3, "has_problems": "False", "by_category": "False", "categories": "\n".join(NAMES)}
    page_of(organiser, "team_rules", ideathon.slug, send=form)
    ideathon.refresh_from_db()
    assert named(ideathon) == NAMES and category_names(ideathon) == [] and not work_of(ideathon).has_categories
    assert "Category" not in words(page_of(place.person, "own_idea", ideathon.slug)) and "Health" not in page_of(organiser, "event_teams", ideathon.slug)
    page_of(organiser, "team_rules", ideathon.slug, send=form | {"by_category": "True"})
    assert "Category Choose one Health Farming" in words(page_of(place.person, "own_idea", ideathon.slug))


def test_nobody_is_asked_where_no_ideas_are_sent_in(ideathon, organiser, page_of):
    """The categories are there for the problem statements then, or for whoever sorts the teams."""
    ideathon.blocks = [block for block in ideathon.blocks if block != "ideas"]
    ideathon.save()
    assert 'name="categories"' in page_of(organiser, "team_rules", ideathon.slug) and not work_of(ideathon).has_categories


def test_a_team_picks_one_with_its_idea(ideathon, team_of, page_of):
    team, place = team_of(ideathon, "Asha", "Rocket")
    assert "A name, a category, a few words" in words(page_of(place.person, "own_team", ideathon.slug))
    page = words(page_of(place.person, "own_idea", ideathon.slug))
    assert "Category Choose one Health Farming The one that fits best." in page
    page_of(place.person, "own_idea", ideathon.slug, send=IDEA | {"category": ""})
    page_of(place.person, "own_idea", ideathon.slug, send=IDEA | {"category": "Space"})
    team.refresh_from_db()
    assert not team.has_idea and team.category == ""
    page_of(place.person, "own_idea", ideathon.slug, send=IDEA | {"category": "Farming"})
    team.refresh_from_db()
    assert team.has_idea and team.category == "Farming" and "Farming" in words(page_of(place.person, "own_team", ideathon.slug))


def test_without_categories_nobody_is_asked(ideathon, team_of, page_of):
    set_rules(ideathon, categories=[])
    team, place = team_of(ideathon, "Asha", "Rocket")
    sort_into([team], "Water")  # an organiser did that
    assert "Category" not in words(page_of(place.person, "own_idea", ideathon.slug))
    page_of(place.person, "own_idea", ideathon.slug, send=IDEA | {"category": "Farming"})
    team.refresh_from_db()
    assert team.has_idea and team.category == "Water"


@pytest.mark.parametrize(("has", "picked", "there"), [("HEALTH ", "Health", ["Health", "Farming"]), ("Open", "Open", ["Health", "Farming", "Open"])])
def test_what_a_team_has_already_is_picked(ideathon, team_of, page_of, has, picked, there):
    """A sheet or an organiser gave it. The same word in other letters is the one on the list."""
    team, place = team_of(ideathon, "Asha", "Rocket")
    sort_into([team], has)
    page = page_of(place.person, "own_idea", ideathon.slug)
    assert page.count(" selected") == 1 and f'<option value="{picked}" selected>{picked}</option>' in page
    assert [name for name in ["Health", "HEALTH ", "Farming", "Open"] if f'<option value="{name}"' in page] == there


def test_a_team_hears_that_its_category_is_missing(ideathon, team_of, page_of, organiser):
    team, place = team_of(ideathon, "Asha", "Rocket")
    page_of(place.person, "own_idea", ideathon.slug, send=IDEA | {"category": "Health"})
    sort_into(categories_of(ideathon)["Health"], "")
    page = words(page_of(place.person, "own_team", ideathon.slug))
    assert "Still missing: your category" in page and "Add it" in page
    assert "Still missing: the category" in words(page_of(organiser, "event_ideas", ideathon.slug))
    set_rules(ideathon, asks_for_code=True)
    team.refresh_from_db()
    assert work_of(ideathon).missing_from(team, "the") == "the category and the link to the code"


def test_one_category_can_be_typed_in_many_ways(ideathon, team_of):
    teams = [team_of(ideathon, f"Someone {name}", name)[0] for name in ("Ant", "Bee", "Cat", "Dog", "Elk", "Fox")]
    for team, category in zip(teams, ["health", "Clean water", "clean  water", "Clean water", "-", "farming!"]):
        sort_into([team], category)
    assert sorted_into(ideathon) == {"Health": ["Ant"], "Farming": ["Fox"], "Clean water": ["Bee", "Cat", "Dog"]}
    assert [team.name for team in teams if what_teams_lack(ideathon)["no_category"][1](team)] == ["Elk"]


# --- Problem statements in categories -----------------------------------------------------------------


@pytest.fixture
def problems(ideathon):
    """Water is in Farming, Clinics in Health, and Your own in none."""
    for title, category in (("Water", "Farming"), ("Clinics", "HEALTH"), ("Your own", "")):
        add_problems(ideathon, [(title, "")], category)
    return {problem.title: problem for problem in ideathon.problems.all()}


def test_what_a_team_picks_says_its_category(ideathon, problems, team_of, page_of):
    team, place = team_of(ideathon, "Asha", "Rocket")
    page = words(page_of(place.person, "own_problem", ideathon.slug))
    assert "One tap picks it for your whole team, and its category with it." in page and "All 3 Health 1 Farming 1" in page
    page = words(page_of(place.person, "own_problem", ideathon.slug, query="?show=Farming"))
    assert "1. Water Pick this one" in page and "Clinics" not in page
    page = words(page_of(place.person, "own_problem", ideathon.slug, send={"problem": problems["Clinics"].pk}))
    team.refresh_from_db()
    assert team.category == "Health" and "Your problem statement is “Clinics”." in page
    page = words(page_of(place.person, "own_idea", ideathon.slug))  # nobody is asked for it again
    assert "For the problem statement “Clinics”, in Health." in page and "Choose one" not in page
    page_of(place.person, "own_idea", ideathon.slug, send=IDEA | {"category": "Farming"})
    team.refresh_from_db()
    assert team.has_idea and team.category == "Health"
    page_of(place.person, "own_problem", ideathon.slug, send={"problem": problems["Your own"].pk})
    assert "Category Choose one Health Farming" in words(page_of(place.person, "own_idea", ideathon.slug))
    team.refresh_from_db()
    assert team.category == "Health"  # until they pick another one


def test_a_team_goes_where_its_problem_goes(ideathon, problems, organiser, team_of, page_of):
    (rocket, place), (comet, _) = team_of(ideathon, "Asha", "Rocket"), team_of(ideathon, "Ravi", "Comet")
    pick(place, problems["Water"])
    send = {"do": "category", "ids": [rocket.pk, comet.pk], "sure": "1", "category": "Health"}
    page = words(page_of(organiser, "event_teams_ticked", ideathon.slug, send=send))
    assert "Comet is in Health now." in page and "Rocket stays in Farming, because the problem statement that it picked is in it." in page
    page_of(organiser, "event_team_work", ideathon.slug, rocket.pk, send={"problem": problems["Water"].pk, "category": "Health"})
    assert sorted_into(ideathon) == {"Health": ["Comet"], "Farming": ["Rocket"]}
    page_of(organiser, "event_problem", ideathon.slug, problems["Water"].pk, send={"title": "Water", "category": "Health"})
    assert sorted_into(ideathon) == {"Health": ["Comet", "Rocket"], "Farming": []}


def test_the_list_is_sorted_by_category(ideathon, problems, organiser, page_of, client):
    page = words(page_of(organiser, "event_problems", ideathon.slug))
    assert page.index("Health (1)") < page.index("2. Clinics") < page.index("Farming (1)") < page.index("1. Water") < page.index("In no category (1)")
    page_of(organiser, "event_problems_add", ideathon.slug, send={"lines": "Sick crops\nRain", "category": "Farming"})
    page_of(organiser, "event_problems", ideathon.slug, send={"problem": ideathon.problems.get(title="Rain").pk, "move": "up"})  # past Sick crops only
    page_of(organiser, "event_problems", ideathon.slug, send={"problem": ideathon.problems.get(title="Rain").pk, "move": "up"})
    assert [problem.title for problem in ideathon.problems.filter(category="Farming")] == ["Rain", "Water", "Sick crops"]
    set_rules(ideathon, by_category=True, categories=[*NAMES, "Space"])
    assert "None yet in Space." in page_of(organiser, "event_problems", ideathon.slug)
    client.logout()
    page = words(client.get(reverse("event_detail", args=[ideathon.slug])).content.decode())
    assert "Problem statements to pick from Health 2. Clinics Farming" in page and "More 3. Your own" in page


def test_a_category_with_problem_statements_stays(ideathon, problems, organiser, page_of):
    send = {"smallest": 1, "largest": 3, "has_problems": "True", "by_category": "True", "categories": "Health"}
    page = words(page_of(organiser, "team_rules", ideathon.slug, send=send))
    assert "“Farming” has to stay, because 1 problem statement is in it." in page and named(ideathon) == NAMES
    page_of(organiser, "team_rules", ideathon.slug, send=send | {"categories": "Health\nfarming\nSpace"})  # in other letters it is the same one
    assert named(ideathon) == ["Health", "farming", "Space"]


# --- Organisers sort the teams ------------------------------------------------------------------------


def test_ticked_teams_get_a_category(ideathon, organiser, team_of, page_of):
    (rocket, _), (comet, _) = team_of(ideathon, "Asha", "Rocket"), team_of(ideathon, "Ravi", "Comet")
    ticked = {"do": "category", "ids": [rocket.pk, comet.pk]}
    page = words(page_of(organiser, "event_teams_ticked", ideathon.slug, send=ticked))
    assert "A category for 2 teams" in page and "Comet and Rocket" in page and "Choose one Health (0 teams) Farming (0 teams) No category" in page
    assert "Choose a category, or type a new one." in words(page_of(organiser, "event_teams_ticked", ideathon.slug, send=ticked | {"sure": "1"}))
    page = words(page_of(organiser, "event_teams_ticked", ideathon.slug, send=ticked | {"sure": "1", "category": "Health"}))
    assert "2 teams are in Health now." in page and sorted_into(ideathon) == {"Health": ["Comet", "Rocket"], "Farming": []}
    page = words(page_of(organiser, "event_teams_ticked", ideathon.slug, send={"do": "category", "ids": rocket.pk, "sure": "1", "category": "", "new": " Clean  water"}))
    assert "Rocket is in Clean water now." in page and sorted_into(ideathon)["Clean water"] == ["Rocket"]
    page = words(page_of(organiser, "event_teams_ticked", ideathon.slug, send=ticked | {"sure": "1", "category": "none"}))
    assert "2 teams are in no category now." in page and sorted_into(ideathon) == {"Health": [], "Farming": []}


def test_the_first_category_is_typed(ideathon, organiser, team_of, page_of):
    set_rules(ideathon, categories=[])
    team, _ = team_of(ideathon, "Asha", "Rocket")
    ticked = {"do": "category", "ids": team.pk}
    assert "Name of the category" in words(page_of(organiser, "event_teams_ticked", ideathon.slug, send=ticked))
    page_of(organiser, "event_teams_ticked", ideathon.slug, send=ticked | {"sure": "1", "new": "Health"})
    assert sorted_into(ideathon) == {"Health": ["Rocket"]}


def test_only_who_may_change_teams_sorts_them(ideathon, organiser, team_of, page_of):
    team, _ = team_of(ideathon, "Asha", "Rocket")
    change_job(ideathon.jobs.get(person=organiser), switches={"edit_teams": False})
    assert page_of(organiser, "event_teams_ticked", ideathon.slug, send={"do": "category", "ids": team.pk, "sure": "1", "category": "Health"}) == 403


def test_the_next_event_has_the_same_categories(ideathon, make_event):
    assert "2 categories" in set_up_at(ideathon)
    event = make_event(kind="ideathon")
    set_up_like(event, ideathon, lambda at: event.starts_at - ideathon.starts_at)
    assert category_names(event) == NAMES


# --- Who is best in each ------------------------------------------------------------------------------


def test_each_category_has_its_best_team(ideathon, marked):
    marked(Rocket=("Health", 5), Comet=("Health", 4), Lotus=("farming", 3), Nova=("Farming", 2), Orbit=("", 1), Pulse=("Farming", None))
    first = ["1st place: Rocket", "2nd place: Comet", "3rd place: Lotus"]
    assert says(ideathon) == [*first, "Best in Health: Rocket", "Best in Farming: Lotus"]
    assert says(ideathon, once=True) == [*first, "Best in Farming: Nova"]  # both teams of Health have a prize
    assert says(ideathon, "") == says(ideathon, "none") == first


def test_teams_with_the_same_marks_are_best_together(ideathon, marked):
    marked(Rocket=("Health", 4), Comet=("Farming", 4), Lotus=("Farming", 4), Nova=("Health", 4))
    assert says(ideathon) == ["1st place: Comet or Lotus or Nova or Rocket", "2nd place: ", "3rd place: ", "Best in Health: Nova or Rocket",
                              "Best in Farming: Comet or Lotus"]


def test_one_category_alone_needs_no_winner(ideathon, marked):
    marked(Rocket=("Health", 4), Comet=("", 5))
    assert parts_of(ideathon) == {} and len(says(ideathon)) == 3


def test_each_problem_can_have_a_winner(ideathon, marked):
    set_rules(ideathon, categories=[])
    ideathon.blocks = [*{*ideathon.blocks, "problems"}]
    ideathon.save()
    teams = marked(Rocket=("", 5), Comet=("", 4), Lotus=("", 3))
    water, light = (Problem.objects.create(event=ideathon, title=title, position=position) for position, title in enumerate(["Water " * 30, "Light"]))
    for team, problem in zip(teams.values(), (light, water, light)):
        team.problem = problem
        team.save()
    assert list(parts_of(ideathon)) == ["problem"] and says(ideathon)[3:] == []
    of_water, of_light = says(ideathon, "problem")[3:]
    assert of_light == "Best solution for Light: Rocket"
    assert of_water.startswith("Best solution for Water Water") and of_water.endswith("…: Comet") and len(of_water) <= 100 + len(": Comet")


def test_the_winners_page_fills_them_in(ideathon, marked, organiser, client):
    marked(Rocket=("Health", 5), Comet=("Farming", 4), Lotus=("Farming", 4), Nova=("Health", 2))
    client.force_login(organiser)
    url = reverse("event_winners_choose", args=[ideathon.slug])

    def look(**asked):
        answer = client.get(url, asked)
        who = dict(answer.context["form"].forms[0].fields["winner"].choices)
        return words(answer.content.decode()), [f"{line['name'].value()}: {who[line['winner'].value()]}" for line in answer.context["form"]]

    first = ["1st place: Rocket", "2nd place: Nobody yet", "3rd place: Nobody yet"]
    said, filled_in = look()
    assert "The teams with the best marks in Final are filled in, and the best one in each category. Change them if you like." in said
    assert "2nd place: Comet and Lotus have the same marks, so you choose. Best in Farming: Comet and Lotus have the same marks, so you choose." in said
    assert "Rocket gets more than one prize. Only one for each team" in said and "One for each category 2 Only the first three" in said
    assert filled_in == [*first, "Best in Health: Rocket", "Best in Farming: Nobody yet"]
    said, filled_in = look(once="1")
    assert filled_in == [*first, "Best in Health: Nova"] and "A team on one of the first three places gets no other prize." in said
    said, filled_in = look(each="none")
    assert filled_in == first and "are filled in. Change them if you like." in said and "more than one prize" not in said


def test_the_marks_pages_say_who_is_best(ideathon, marked, organiser, page_of):
    teams = marked(Rocket=("Health", 5), Comet=("Farming", 4), Lotus=("Farming", 4), Nova=("Health", 2))
    page = words(page_of(organiser, "event_marks", ideathon.slug))
    assert [page.count(f"Best in {name}") for name in NAMES] == [1, 2]  # two in Farming share the place
    assert "Rocket Best in Health" in page and "Comet Best in Farming" in page and "Lotus Best in Farming" in page
    give_marks(*give(ideathon.jobs.get(job="judge"), make_round(ideathon, "Last"), teams["Nova"]), 5)
    settings = rubric.settings_for(ideathon)
    settings.all_rounds_count = True
    settings.save()
    rubric.look_again()
    page = words(page_of(organiser, "event_marks", ideathon.slug))
    assert "All rounds" in page and "Nova Best in Health" in page and "Rocket Best in Health" not in page


def test_the_excel_file_has_every_category(ideathon, marked, admin_user):
    sheets = lambda: rows_of(build_export(ideathon, "marks", admin_user)[1], "By category")  # noqa: E731
    marked(Rocket=("Health", 5), Comet=("Farming", 4), Lotus=("Farming", 4), Nova=("Farming", 2), Orbit=("", 3))
    heading, *rows = sheets()
    assert heading[:3] == ("Category", "Rank in it", "Team") and heading[-1] == "Rank among all"
    assert [(row[0], row[1], row[2], row[-1]) for row in rows] == [
        ("Health", 1, "Rocket", 1), ("Farming", 1, "Comet", 2), ("Farming", 1, "Lotus", 2), ("Farming", 3, "Nova", 5)]


def test_who_is_best_goes_by_the_places(ideathon, marked):
    """In a round, and in the event as a whole."""
    marked(Rocket=("Health", 3), Comet=("Farming", 4))
    parts = parts_of(ideathon)["category"]
    for rows in (ranking(ideathon), standings(ideathon.rounds.get())):
        assert {name: [team.name for team in best] for name, best in best_in_each(rows, parts).items()} == {"Health": ["Rocket"], "Farming": ["Comet"]}


def test_a_team_that_picks_a_problem_keeps_its_category(ideathon, team_of):
    team, place = team_of(ideathon, "Asha", "Rocket")
    sort_into([team], "Health")
    problem = Problem.objects.create(event=ideathon, title="Water", position=1)
    assert pick(place, problem).category == "Health"
