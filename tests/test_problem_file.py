"""The categories of an event and their problem statements as one file: say yes to them, get the sample, write into it or let an AI do that, and
bring it in. Whoever picks a problem statement is in its category from then on."""

import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from access.services import change_job, give_job
from ops.json_files import FileError
from teams import ideas, problem_file
from teams.models import Problem
from teams.selectors import category_names, rules_of, sorted_into
from teams.services import set_rules
from tests.reading import words

RULES = {"smallest": 1, "largest": 3, "has_problems": "True", "by_category": "True", "categories": ""}
HEALTH, FARMING = {"title": "Find a clinic", "details": "Which one is open?"}, {"title": "Sick crops", "most_teams": 2}


@pytest.fixture
def hackathon(make_event, organiser):
    event = make_event(kind="hackathon", title="Build Day", teams=(1, 3))
    event.blocks = [block for block in event.blocks if block != "problems"]  # nobody has said yes to a list yet
    event.save()
    give_job(event, organiser, "organiser")
    return event


def in_parts(**parts) -> dict:
    """A file in the shape of the sample: in_parts(Health=[...], Farming=[...])."""
    return {"categories": [{"name": name, "problem_statements": some} for name, some in parts.items()]}


def bring_in(event, what, **how) -> problem_file.Plan:
    return problem_file.bring_in(event, problem_file.parse(json.dumps(what)), **how)


def read(what) -> list[tuple]:
    """What stands in a file: [(its category, its title, its details, how many teams)]."""
    found = problem_file.parse(json.dumps(what))["problems"]
    return [(one["category"], one["title"], one.get("details"), one.get("most_teams")) for one in found]


def why_not(what) -> str:
    with pytest.raises(FileError) as caught:
        problem_file.parse(what if isinstance(what, str) else json.dumps(what))
    return " ".join(caught.value.problems)


def on_the_list(event) -> dict[str, list[str]]:
    event.refresh_from_db()
    return {name: [str(problem) for problem in some] for name, some in sorted_into(event, event.problems.all()).items()}


def send(client, event, action="look", **how):
    return client.post(reverse("event_problems_file", args=[event.slug]), {"action": action, **how})


# --- On the pages ----------------------------------------------------------------------------------------


def test_say_yes_get_the_sample_write_into_it_and_bring_it_in(client, hackathon, organiser):
    client.force_login(organiser)
    rules, slug = reverse("team_rules", args=[hackathon.slug]), hackathon.slug
    page = words(client.get(rules).content.decode())
    assert "Does each team pick a problem statement? Yes No From a list that you make." in page and "Is each team in a category? Yes No" in page
    assert not hackathon.has("problems") and "Bring them in from a file" in page
    answer = client.post(rules, RULES | {"then": "file"})
    assert answer["Location"] == reverse("event_problems_file", args=[slug])
    page = words(client.get(answer["Location"]).content.decode())
    assert "One file fills both" in page and "It holds a few examples, and it says what goes where." in page

    answer = client.get(reverse("event_problems_download", args=[slug]))
    assert answer["Content-Disposition"] == f'attachment; filename="{slug}-problem-statements.json"'
    file = json.loads(answer.content)
    assert [part["name"] for part in file["categories"]] == ["Health", "Farming"] and "null means as many as like" in file["how_to_fill_this_in"]["most_teams"]
    file["categories"][1] = {"name": "Women safety", "problem_statements": [{"title": "A safe way home", "details": "At night.", "most_teams": 5}]}

    answer = send(client, hackathon, file=SimpleUploadedFile("mine.json", json.dumps(file).encode()))
    page = words(answer.content.decode())
    assert "This is what the file changes. Nothing has changed yet." in page and "3 problem statements in 2 categories: 3 new, 0 changed." in page
    assert "Women safety (1) New A safe way home New At night. 5 teams can pick it." in page and not hackathon.problems.exists()
    answer = client.post(reverse("event_problems_file", args=[slug]), {"action": "bring-in", "text": answer.context["text"]}, follow=True)
    page = words(answer.content.decode())
    assert answer.redirect_chain[0][0] == reverse("event_problems", args=[slug])
    assert "Done. The file brought 2 new categories and 3 new problem statements." in page and "Women safety (1) 3. A safe way home At night." in page
    assert on_the_list(hackathon) == {"Health": ["1. Find a clinic that is open now", "2. Remind older people of their medicine"],
                                      "Women safety": ["3. A safe way home"]}
    assert category_names(hackathon) == ["Health", "Women safety"]


def test_a_file_says_yes_by_itself(client, hackathon, organiser):
    """Whoever comes to the page without saying yes first gets both with the file, and is told before."""
    client.force_login(organiser)
    file = json.dumps(in_parts(Health=[HEALTH]))
    page = words(send(client, hackathon, text=file).content.decode())
    assert "Each team picks a problem statement from then on." in page and "Each team is in a category from then on." in page
    send(client, hackathon, "bring-in", text=file)
    hackathon.refresh_from_db()
    assert hackathon.has("problems") and rules_of(hackathon).by_category
    only_names = json.dumps({"categories": ["Health", "Farming"]})
    assert send(client, hackathon, "bring-in", text=only_names)["Location"] == reverse("event_problems", args=[hackathon.slug])
    assert category_names(hackathon) == ["Health"]  # the event as it was read before
    hackathon.refresh_from_db()
    assert category_names(hackathon) == ["Health", "Farming"] and hackathon.problems.count() == 1


def test_only_categories_need_no_list(client, hackathon, organiser):
    client.force_login(organiser)
    answer = send(client, hackathon, "bring-in", text='["Health"]')
    assert hackathon.problems.get().title == "Health"  # a list of texts is a list of problem statements
    ideas.delete_problem(hackathon.problems.get())
    answer = send(client, hackathon, "bring-in", text='{"categories": ["Health"]}')
    hackathon.refresh_from_db()
    assert category_names(hackathon) == ["Health"] and answer.status_code == 302


def test_what_was_pasted_stays_until_it_works(client, hackathon, organiser):
    client.force_login(organiser)
    answer = send(client, hackathon, text='{"categories": [{"name": "Health", "problem_statements": [{"details": "At night"}]}]}')
    assert "Health, problem statement 1: there is no title in it." in words(answer.content.decode())
    assert "there is no title in it" in answer.context["for_an_ai"] and "At night" in answer.context["text"]
    assert "Choose the file first" in send(client, hackathon).content.decode()


def test_the_words_for_an_ai_hold_an_example_that_works(hackathon):
    said = problem_file.words_for_an_ai(hackathon)
    assert "sort the problem statements into a few that fit" in said and "The website said this" not in said
    example = problem_file.parse(said.partition("before the colons:")[2].partition("How to do it:")[0])
    assert example["categories"] == ["Health", "Farming"] and len(example["problems"]) == 2
    set_rules(hackathon, by_category=True, categories=["Smart campus", "Clean energy"])
    said = problem_file.words_for_an_ai(hackathon, ["Something is wrong."])
    assert "My event has these categories: Smart campus and Clean energy." in said and "Put it right:\n- Something is wrong.\n" in said


def test_who_may_bring_a_file(client, hackathon, organiser, make_person, make_event):
    names = ("event_problems_file", "event_problems_download")
    client.force_login(organiser)
    assert [client.get(reverse(name, args=[hackathon.slug])).status_code for name in names] == [200, 200]
    assert [client.get(reverse(name, args=[make_event(kind="session").slug])).status_code for name in names] == [404, 404]
    change_job(hackathon.jobs.get(person=organiser), switches={"edit_teams": False})
    volunteer = make_person(full_name="Vol Example")
    give_job(hackathon, volunteer, "volunteer")
    for person in (organiser, volunteer):
        client.force_login(person)
        assert [client.get(reverse(name, args=[hackathon.slug])).status_code for name in names] == [403, 403]
        assert send(client, hackathon, "bring-in", text=json.dumps(in_parts(Health=[HEALTH]))).status_code == 403


# --- What a file can look like -----------------------------------------------------------------------------


CLINIC, CROPS = ("Health", "Find a clinic", "Which one is open?", None), ("Farming", "Sick crops", None, None)


@pytest.mark.parametrize("what", [
    {"categories": [{"name": "Health", "problem_statements": [{"title": "Find a clinic", "details": "Which one is open?"}]},
                    {"name": "Farming", "problem_statements": ["Sick crops"]}]},
    {"Themes": [{"Theme": "Health", "Problems": [{"Problem Statement": "Find a clinic", "Description": "Which one is open?"}]},
                {"Theme": "Farming", "Problems": [{"Problem Statement": "Sick crops"}]}]},
    {"Health": [{"title": "Find a clinic", "description": "Which one is open?"}], "Farming": ["Sick crops"]},
    {"categories": {"Health": {"Find a clinic": "Which one is open?"}, "Farming": ["Sick crops"]}},
    {"event": "Build Day", "Health": {"Find a clinic": "Which one is open?"}, "Farming": {"problems": ["Sick crops"]}},
    [{"category": "Health", "title": "Find a clinic", "description": "Which one is open?"}, {"category": "Farming", "title": "Sick crops"}],
    {"problem_statements": [{"S.No": 1, "Domain": "Health", "Title": "Find a clinic", "Problem Statement": "Which one is open?"},
                            {"S.No": 2, "Domain": "Farming", "Title": "Sick crops"}]},
    {"data": [{"category": "Health", "name": "1. Find a clinic", "details": ["Which one is open?"]}, {"category": "Farming", "name": "2) Sick crops"}]},
])
def test_the_same_list_in_many_shapes(what):
    assert read(what) == [CLINIC, CROPS]


@pytest.mark.parametrize(("problem", "is_read_as"), [
    ({"id": "PS-07", "title": "Clean water"}, ("PS-07 Clean water", None)),
    ({"ps_id": "PS-07", "title": "PS-07: Clean water"}, ("PS-07: Clean water", None)),
    ({"id": 7, "title": "Clean water"}, ("Clean water", None)),  # it only counts
    ({"id": 1734, "title": "Clean water"}, ("1734 Clean water", None)),
    ({"title": "Clean water", "details": "", "difficulty": "Hard", "tags": ["AI", "IoT"], "expected_result": "A cheap filter"},
     ("Clean water", "Difficulty: Hard\nTags: AI, IoT\nExpected result: A cheap filter")),
    ({"title": "Clean  water\n for all", "details": "One\n\nTwo"}, ("Clean water for all", "One\n\nTwo")),
    ({"question": "Clean water?"}, ("Clean water?", None)),
])
def test_what_else_is_known_stays(problem, is_read_as):
    [(_, title, details, _)] = read([problem])
    assert (title, details) == is_read_as


def test_a_long_title_goes_on_below():
    long = "How can we " + "help everyone " * 20
    [(_, title, details, _)] = read([{"title": long, "details": "More words"}])
    assert len(title) <= 200 and title.endswith("…") and details == f"{long.strip()}\nMore words"


@pytest.mark.parametrize(("what", "says"), [
    ({"categories": [{"name": "Health", "problem_statements": [{"details": "At night"}]}]}, "Health, problem statement 1: there is no title in it."),
    ([{"title": "Water"}, {"title": "water "}], 'two of them have the name "water".'),
    ([{"title": "Water", "most_teams": 0}], "most_teams: "),
    ([{"title": "Water", "most_teams": "many"}], "most_teams: "),
    ([{"title": "Water", "category": "x" * 151}], "category: "),
    ([{"title": "Water", "details": "x" * 10_001}], "it is longer than 10000 characters."),
    ({"how": "do I do this?"}, "there is no title in it"),
    ({"rounds": [{"name": "Final", "questions": ["Is it new?"]}]}, 'There are no "categories" and no "problem_statements" in it.'),  # mark sheets
    ({"problem_statements": [{"title": f"Problem {n}"} for n in range(501)]}, "500"),
    ('{"problem_statements": [{"title": "Water"}', "The file stops before its end."),
])
def test_what_does_not_work_is_said(what, says):
    assert says in why_not(what)


def test_a_part_that_nobody_knows_is_named(hackathon):
    found = problem_file.plan(hackathon, problem_file.parse(json.dumps({"problem_statements": [HEALTH], "sponsors": {"a": 1}})))
    assert any("sponsors" in warning for warning in found.warnings)


# --- What it does to what is here -------------------------------------------------------------------------------


def test_the_next_file_changes_what_it_names(hackathon):
    bring_in(hackathon, in_parts(Health=[HEALTH, {"title": "Medicine", "most_teams": 3}], Farming=[FARMING]))
    clinic = hackathon.problems.get(title="Find a clinic")
    found = bring_in(hackathon, in_parts(Farming=[{"title": "FIND A CLINIC", "details": "In a village"}, {"title": "Rain"}]))
    assert (found.new, found.changed, found.new_categories) == (1, 1, [])
    clinic.refresh_from_db()
    assert (clinic.title, clinic.details, clinic.category) == ("FIND A CLINIC", "In a village", "Farming")
    # The order of the file comes first, and what it leaves out stays.
    assert on_the_list(hackathon) == {"Farming": ["1. FIND A CLINIC", "2. Rain", "4. Sick crops"], "Health": ["3. Medicine"]}
    assert hackathon.problems.get(title="Medicine").most_teams == 3

    again = in_parts(Farming=[{"title": "Rain"}])
    assert not problem_file.plan(hackathon, problem_file.parse(json.dumps(again))).changes
    found = bring_in(hackathon, again, only_these=True)
    assert [problem.title for problem in found.others] == ["FIND A CLINIC", "Medicine", "Sick crops"] and found.unused == ["Health"]
    assert on_the_list(hackathon) == {"Farming": ["1. Rain"]} and category_names(hackathon) == ["Farming"]


def test_what_a_team_has_picked_stays(client, hackathon, organiser, team_of):
    bring_in(hackathon, in_parts(Health=[HEALTH, {"title": "Medicine"}], Farming=[FARMING]))
    hackathon.refresh_from_db()
    team, place = team_of(hackathon, "Asha Rao", "Rocket")
    ideas.pick(place, hackathon.problems.get(title="Medicine"))
    client.force_login(organiser)
    file = json.dumps(in_parts(Farming=[{"title": "Rain"}, FARMING]))
    page = words(send(client, hackathon, text=file).content.decode())
    assert "1 problem statement is not in the file, and stays, because a team has picked it." in page
    assert "Take away what isn't in the file 1 problem statement that no team has picked: Find a clinic." in page
    send(client, hackathon, "bring-in", text=file, only_these="1")
    # Everybody knows the numbers by now, so they stay, and what is new comes to the end.
    assert on_the_list(hackathon) == {"Farming": ["2. Sick crops", "3. Rain"], "Health": ["1. Medicine"]}
    team.refresh_from_db()
    assert team.problem.title == "Medicine" and team.category == "Health" and category_names(hackathon) == ["Farming", "Health"]


def test_teams_follow_their_problem_into_another_category(hackathon, team_of):
    bring_in(hackathon, {"problem_statements": [HEALTH]})
    hackathon.refresh_from_db()
    team, place = team_of(hackathon, "Asha Rao", "Rocket")
    ideas.pick(place, hackathon.problems.get())
    ideas.sort_into([team], "Open")
    bring_in(hackathon, in_parts(Health=[HEALTH]))
    team.refresh_from_db()
    assert team.category == "Health"


def test_an_empty_category_has_a_part_to_fill_in(hackathon):
    set_rules(hackathon, by_category=True, categories=["Health", "Farming"])
    file = problem_file.for_download(hackathon)
    health, farming = file["categories"]
    assert farming == {"name": "Farming", "problem_statements": [{"title": "", "details": "", "most_teams": None}]}
    assert not problem_file.plan(hackathon, problem_file.parse(json.dumps(file))).lines  # as long as nobody has filled it in
    health["problem_statements"][0]["title"] = "Find a clinic"
    bring_in(hackathon, file)
    assert on_the_list(hackathon) == {"Health": ["1. Find a clinic"]} and category_names(hackathon) == ["Health", "Farming"]


def test_a_download_brings_everything_back(hackathon, make_event):
    bring_in(hackathon, {**in_parts(Health=[HEALTH], Farming=[FARMING], Water=[]), "problem_statements": ["Something of your own"]})
    hackathon.refresh_from_db()
    file = problem_file.for_download(hackathon)
    assert [part["name"] for part in file["categories"]] == ["Health", "Farming", "Water"] and len(file["problem_statements"]) == 1
    found = problem_file.plan(hackathon, problem_file.parse(problem_file.as_text(file)))
    assert not found.changes and found.others == found.unused == found.warnings == []
    second = make_event(kind="ideathon")
    bring_in(second, file)
    assert on_the_list(second) == on_the_list(hackathon) and Problem.objects.count() == 6
