"""What an Excel sheet says about teams: the problem that each one picked, its idea and the link to its slides, on the way in and
on the way out, and the list of when each team is on."""

from datetime import timedelta
from io import BytesIO

import pytest
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from access.services import give_job
from home.exports import build_export, files_of
from spreadsheets.reading import plain
from teams import ideas
from teams.forms import ProblemsForm
from teams.models import Problem, Room
from teams.selectors import problems_meant
from teams.services import join, set_rules
from tests.excel import rows_of, xlsx
from times.models import TeamTime
from uploads.models import ImportUpload

LONG = "A cheap filter " * 20  # 300 characters


@pytest.fixture
def ideathon(make_event):
    event = make_event(kind="ideathon", title="Idea Sprint", kl_only=False, teams=(1, 3))
    ideas.add_problems(event, [("Waste bins", ""), ("Traffic at the gate", ""), ("నీటి కొరత", "")])
    return event


@pytest.fixture
def bring(client, admin_user):
    """Upload a sheet, as an admin does: what the page shows before anything is saved, and what came of it."""
    client.force_login(admin_user)

    def send(event, kind, rows):
        steps = client.post(reverse("upload_file", args=[event.slug, kind]), {"file": xlsx(rows)})["Location"]
        checked = client.post(steps, {"action": "check"})
        client.post(steps, {"action": "import"})
        return checked, ImportUpload.objects.latest("pk").result

    return send


def work(team):
    return team.problem and team.problem.title, team.project_title, team.project_description, team.link


# --- Which problem is meant -----------------------------------------------------------------------


@pytest.mark.parametrize(("text", "title"), [
    ("waste  BINS", "Waste bins"), ("Traffic at the gate.", "Traffic at the gate"), ("2", "Traffic at the gate"), ("PS-02", "Traffic at the gate"),
    ("Problem statement no. 1", "Waste bins"), ("1. Waste bins", "Waste bins"), ("నీటి కొరత", "నీటి కొరత"),
    ("Waste", None), ("9", None), ("", None), ("--", None),
])
def test_a_problem_is_meant_by_its_title_or_its_number(ideathon, text, title):
    assert [problem.title for problem in problems_meant(ideathon.problems.all(), text)] == ([title] if title else [])


@pytest.mark.parametrize(("text", "category", "title"), [
    ("Clean water", "", "PS-07 Clean water"), ("PS-07 Clean water", "", "PS-07 Clean water"), ("ps 7: clean water", "", "PS-07 Clean water"),
    ("7. Clean water", "", "PS-07 Clean water"), ("PS07", "", "PS-07 Clean water"), ("7", "", "PS-07 Clean water"), ("Water", "", None),
    ("Open innovation", "FARMING", "PS-12 Open innovation"), ("Open innovation", "Health", "PS-03 Open innovation"), ("PS-12", "", "PS-12 Open innovation"),
])
def test_a_title_is_enough_where_the_list_has_numbers_too(ideathon, text, category, title):
    """A sheet often says only "Clean water" where the list says "PS-07 Clean water". Where two have the same title, the category says which."""
    problems = [Problem(title=f"PS-{number} {words}", category=theirs, position=n) for n, (number, words, theirs) in enumerate(
        [("03", "Open innovation", "Health"), ("07", "Clean water", "Farming"), ("12", "Open innovation", "Farming")], 1)]
    assert [problem.title for problem in problems_meant(problems, text, category)] == ([title] if title else [])
    assert [problem.title for problem in problems_meant(problems, "Open innovation", "Roads")] == ["PS-03 Open innovation", "PS-12 Open innovation"]


def test_a_long_problem_is_known_by_the_whole_of_it(ideathon):
    form = ProblemsForm({"lines": LONG}, event=ideathon)
    assert form.is_valid()
    ideas.add_problems(ideathon, form.cleaned_data["lines"])
    shown = ideathon.problems.last().title
    assert shown.endswith("…") and [problem.title for problem in problems_meant(ideathon.problems.all(), LONG)] == [shown]
    assert problems_meant(ideathon.problems.all(), "A cheap filter") == []  # only the beginning of it


def test_words_are_the_same_in_every_script():
    assert plain("  Reg. No.* ") == "reg no" and plain("నీటి కొరత!") == plain("నీటి  కొరత") != plain("నీరు")


# --- On the way in --------------------------------------------------------------------------------


def test_a_sheet_of_people_says_what_their_teams_work_on(ideathon, bring, admin_user):
    checked, result = bring(ideathon, "students", [
        ["Name", "Email", "Team", "Problem Statement", "Idea", "About the idea", "PPT"],
        ["Asha Rao", "asha@example.com", "Rockets", "waste bins", "Smart bins", "They call when they are full.", "drive.google.com/file/d/1"],
        ["Ravi Kumar", "ravi@example.com", "Rockets", "", "", "", ""],
        ["Neha Joshi", "neha@example.com", "Comets", "Flying cars", "", "", "slides.pptx"],
    ])
    left_out = ['Row 4: "Flying cars" is left out, because it isn\'t on the list of problem statements.',
                'Row 4: "slides.pptx" is left out, because it isn\'t a web address.']
    assert checked.context["skipped"] == [] and checked.context["notes"] == left_out == result["warnings"]
    assert "Look at this before you import:" in checked.content.decode()
    rockets, comets = ideathon.teams.get(name="Rockets"), ideathon.teams.get(name="Comets")
    assert work(rockets) == ("Waste bins", "Smart bins", "They call when they are full.", "https://drive.google.com/file/d/1")
    assert rockets.idea_by == admin_user and work(comets) == (None, "", "", "")

    # What the next sheet doesn't say stays as it is, and one without a column for teams is about the teams that there are.
    sent_in = rockets.idea_at
    bring(ideathon, "students", [["Name", "Email", "Problem", "Category"], ["Asha Rao", "asha@example.com", 2, "Roads"]])
    rockets.refresh_from_db()
    assert work(rockets) == ("Traffic at the gate", "Smart bins", "They call when they are full.", "https://drive.google.com/file/d/1")
    assert rockets.category == "Roads" and rockets.idea_at == sent_in and rockets.members.count() == 2


def test_a_sheet_of_teams_says_it_too(ideathon, bring):
    checked, _ = bring(ideathon, "teams", [
        ["Team name", "PS No", "Idea", "Category", "Link", "Member 1 name", "Member 1 email"],
        ["Rockets", "1", "Smart bins", "Cleaner", "https://example.com/slides", "Asha Rao", "asha@example.com"],
        ["Comets", "7", "", "", "", "Neha Joshi", "neha@example.com"],
    ])
    assert checked.context["notes"] == ['Row 3: "7" is left out, because it isn\'t on the list of problem statements.']
    rockets = ideathon.teams.get(name="Rockets")
    assert work(rockets) == ("Waste bins", "Smart bins", "", "https://example.com/slides") and rockets.category == "Cleaner"
    assert work(ideathon.teams.get(name="Comets")) == (None, "", "", "")


def test_a_sheet_and_the_list_write_things_differently(make_event, bring):
    """The categories of the event come from a file, and somebody typed the sheet: capitals, titles without their numbers, a title that is there twice."""
    event = make_event(kind="hackathon", teams=(1, 3))
    ideas.ask_for(event, problems=True, by_category=True, categories=["Health", "Smart campus"])
    for title, category in (("PS-01 Clean water", "Health"), ("PS-02 Open innovation", "Health"), ("PS-03 Open innovation", "Smart campus")):
        ideas.save_problem(Problem(event=event, title=title, category=category))
    checked, _ = bring(event, "students", [
        ["Name", "KL ID", "Team", "Category", "Problem Statement"],
        ["Asha Rao", "2300000101", "Rockets", "", "Clean water"],
        ["Ravi Kumar", "2300000102", "Comets", "SMART CAMPUS", "open innovation"],
        ["Neha Joshi", "2300000103", "Pixels", "SMART CAMPUS", ""],
        ["Kiran Das", "2300000104", "Makers", "", "Open innovation"],
    ])
    assert checked.context["notes"] == ['Row 5: "Open innovation" is left out, because 2 problem statements have this title. Write the number of the right one.']
    assert {team.name: (team.problem and team.problem.title, team.category) for team in event.teams.all()} == {
        "Rockets": ("PS-01 Clean water", "Health"), "Comets": ("PS-03 Open innovation", "Smart campus"), "Pixels": (None, "Smart campus"), "Makers": (None, "")}


@pytest.mark.parametrize("kind", ["ideathon", "hackathon"])
def test_without_a_list_a_problem_is_what_the_project_is_about(make_event, bring, kind):
    event = make_event(kind=kind, teams=(1, 3))
    checked, result = bring(event, "students", [["Name", "KL ID", "Team", "Problem Statement"], ["Asha Rao", "2300000101", "Rockets", "Bins are full by noon"]])
    assert "problem" not in {target.key for target in checked.context["sheet"].targets} and result["warnings"] == []
    assert work(event.teams.get()) == (None, "", "Bins are full by noon", "")


@pytest.mark.parametrize("kind", ["students", "teams"])
def test_a_long_title_is_cut_and_nothing_of_it_is_lost(ideathon, bring, kind):
    who = ["Name", "Email"] if kind == "students" else ["Member 1 name", "Member 1 email"]
    checked, result = bring(ideathon, kind, [
        ["Team name", "Idea", "About the idea", "Category", *who],
        ["Rockets", LONG, "", "", "Asha Rao", "asha@example.com"],
        ["Comets", LONG, "It is made of sand.", LONG, "Neha Joshi", "neha@example.com"],
    ])
    assert checked.context["skipped"] == [] and result["skipped"] == {}
    assert [note.split(":", 2)[2] for note in checked.context["notes"]] == [" a title has 200 characters at most.", " a category has 150 characters at most."]
    rockets, comets = ideathon.teams.get(name="Rockets"), ideathon.teams.get(name="Comets")
    assert len(rockets.project_title) <= 200 and rockets.project_title.endswith("A…") and rockets.project_description == LONG.strip()
    assert comets.project_title == rockets.project_title and comets.project_description == "It is made of sand." and len(comets.category) <= 150


@pytest.mark.parametrize(("kind", "heading", "most"), [
    ("students", "Team name", 150), ("students", "Team number", 30), ("students", "Room", 100), ("students", "Mentor", 150),
    ("teams", "Team name", 150), ("teams", "Room", 100), ("teams", "Mentor", 150), ("rooms", "Room", 100), ("rooms", "Max teams", 4),
])
def test_a_name_that_is_too_long_is_pointed_out(make_event, bring, kind, heading, most):
    row = {
        "students": {"Name": "Asha Rao", "KL ID": "2300000101", "Team name": "Rockets", "Team number": "7", "Room": "L502", "Mentor": "Dr. B"},
        "teams": {"Team name": "Rockets", "Room": "L502", "Mentor": "Dr. B", "Member 1 name": "Asha Rao", "Member 1 KL ID": "2300000101"},
        "rooms": {"Room": "L502", "Max teams": "4"},
    }[kind]
    row[heading] = "9" * 300 if heading in ("Team number", "Max teams") else "L" * 297 + "502"
    checked, result = bring(make_event(kind="hackathon", teams=(1, 3)), kind, [list(row), list(row.values())])
    [(line, [reason])] = checked.context["skipped"]
    assert line == 2 and reason.endswith(f"({heading}): too long. It has 300 characters, and {most} is the most.") and result["added"] == 0


def test_the_samples_have_a_column_for_what_is_asked(make_event, ideathon, client, admin_user):
    client.force_login(admin_user)

    def sample(event, kind):
        book = load_workbook(BytesIO(client.get(reverse("upload_sample", args=[event.slug, kind])).content))
        return dict(zip(*book["Example"].iter_rows(max_row=2, values_only=True))), {row[0]: row[2] for row in book["What goes in"].iter_rows(values_only=True)}

    for kind in ("students", "teams"):
        example, explained = sample(ideathon, kind)
        assert example["Problem statement"] == "Waste bins" and example["Link to the slides"].startswith("https://") and example["Idea"]
        assert explained["Problem statement"].startswith("Its title or its number on the list.")
        example, explained = sample(make_event(kind="hackathon", teams=(1, 3)), kind)
        assert not {"Problem statement", "Link to the slides", "Link to the code", "Idea"} & set(example)
        assert explained["Link to the code"].startswith("A web address")  # its teams give the links on the day, but a sheet may have them


# --- On the way out -------------------------------------------------------------------------------


def test_a_download_can_be_uploaded_again(ideathon, make_event, team_of, bring, admin_user):
    rockets, _ = team_of(ideathon, "Asha Rao", "Rockets")
    ideas.change_work(rockets, admin_user, problem=ideathon.problems.first(), category="", title="Smart bins", words="They call.", links={"link": "https://example.com/slides"})
    team_of(ideathon, "Neha Joshi", "Comets")
    content = build_export(ideathon, "teams", admin_user)[1]
    headings, *rows = rows_of(content, "Teams")
    assert headings[:6] == ("Team", "Problem statement", "Idea", "About the idea", "Link", "Size")
    assert [row[:5] for row in rows] == [("Comets", None, None, None, None), ("Rockets", "Waste bins", "Smart bins", "They call.", "https://example.com/slides")]
    link = load_workbook(BytesIO(content))["Teams"]["E3"]
    assert link.hyperlink.target == "https://example.com/slides"
    assert rows_of(content, "Students")[0][:3] == ("Team", "Problem statement", "Idea")

    second = make_event(kind="ideathon", kl_only=False, teams=(1, 3))
    ideas.add_problems(second, [("Waste bins", "")])
    checked, _ = bring(second, "teams", [headings, *rows])
    assert checked.context["skipped"] == checked.context["notes"] == []
    assert work(second.teams.get(name="Rockets")) == ("Waste bins", "Smart bins", "They call.", "https://example.com/slides")


def test_the_links_of_a_hackathon_go_out_and_come_back(make_event, team_of, bring, admin_user):
    first, second = make_event(kind="hackathon", teams=(1, 2)), make_event(kind="hackathon", teams=(1, 2))
    team, asha = team_of(first, "Asha Rao", "Rockets")
    asha.person.student_id = "2300000101"
    asha.person.save()
    given = {"code_link": "https://example.com/code", "video_link": "https://example.com/video"}
    ideas.change_work(team, admin_user, problem=None, category="", title="Smart bins", words="", links=given)
    headings, *rows = rows_of(build_export(first, "teams", admin_user)[1], "Teams")
    assert headings[2:7] == ("Project title", "Project description", "Category", "Link to the code", "Link to the video")
    checked, _ = bring(second, "teams", [headings, *rows])
    assert checked.context["skipped"] == checked.context["notes"] == []
    copy = second.teams.get(name="Rockets")
    assert copy.links == {"Code": given["code_link"], "Video": given["video_link"]}

    # A sheet that names only one of them leaves the other as it is, and what isn't an address is left out and said.
    checked, _ = bring(second, "students", [["Name", "KL ID", "GitHub", "Demo video"],
                                            ["Asha Rao", "2300000101", "github.com/rockets/bins", "on my phone"]])
    assert checked.context["notes"] == ['Row 2: "on my phone" is left out, because it isn\'t a web address.']
    copy.refresh_from_db()
    assert copy.links == {"Code": "https://github.com/rockets/bins", "Video": given["video_link"]}


def test_other_links_go_out_and_come_back_too(ideathon, make_event, team_of, bring, admin_user):
    second = make_event(kind="ideathon", kl_only=False, teams=(1, 3))
    for event in (ideathon, second):
        set_rules(event, more_links=["Website", "Photos"], by_category=True, categories=["Health", "Farming"])
    team, asha = team_of(ideathon, "Asha Rao", "Rockets")
    ideas.change_work(team, admin_user, problem=None, category="Farming", title="Bins", words="", links={}, more_links={"Website": "https://bins.example.com"})
    team_of(ideathon, "Neha Joshi", "Comets")
    headings, *rows = rows_of(build_export(ideathon, "teams", admin_user)[1], "Teams")
    assert headings[1:5] == ("Idea", "Category", "Website", "Size") and [row[3] for row in rows] == [None, "https://bins.example.com"]
    checked, _ = bring(second, "teams", [headings, *rows])
    assert checked.context["skipped"] == checked.context["notes"] == []
    assert second.teams.get(name="Rockets").links == {"Website": "https://bins.example.com"}

    checked, _ = bring(second, "students", [["Name", "Email", "Link to photos", "Website link"], ["Asha Rao", asha.person.email, "photos.example.com/1", "ours"]])
    assert checked.context["notes"] == ['Row 2: "ours" is left out, because it isn\'t a web address.']
    assert second.teams.get(name="Rockets").links == {"Website": "https://bins.example.com", "Photos": "https://photos.example.com/1"}


def test_the_category_of_a_problem_comes_before_the_one_in_a_sheet(ideathon, bring):
    set_rules(ideathon, by_category=True, categories=["Health", "Farming"])
    ideas.add_problems(ideathon, [("Clinics", "")], "Health")
    ideathon.refresh_from_db()
    checked, _ = bring(ideathon, "teams", [
        ["Team name", "Problem statement", "Category", "Member 1 name", "Member 1 email"],
        ["Rockets", "Clinics", "Farming", "Asha Rao", "asha@example.com"], ["Comets", "Clinics", "health", "Neha Joshi", "neha@example.com"]])
    assert checked.context["notes"] == ['Row 2: the category "Farming" is left out, because their problem statement is in Health.']
    assert {team.category for team in ideathon.teams.all()} == {"Health"}


def test_the_leader_comes_first_and_can_be_called(ideathon, team_of, place_of, admin_user):
    team, zoya = team_of(ideathon, "Zoya Rao", "Rockets")
    zoya.person.phone = "9876543210"
    zoya.person.save()
    join(place_of(ideathon, "Asha Rao"), team)
    content = build_export(ideathon, "teams", admin_user)[1]
    headings, *rows = rows_of(content, "Students")
    assert [(row[headings.index("Name")], row[headings.index("Leads the team")]) for row in rows] == [("Zoya Rao", "Yes"), ("Asha Rao", None)]
    headings, row = rows_of(content, "Teams")
    assert (row[headings.index("Leader's phone")], row[headings.index("Member 1 name (leader)")]) == ("9876543210", "Zoya Rao")


def test_the_files_of_a_hackathon_keep_their_columns(make_event, team_of, admin_user):
    event = make_event(kind="hackathon", teams=(1, 2))
    team, _ = team_of(event, "Asha Rao", "Rockets")
    headings = rows_of(build_export(event, "teams", admin_user)[1], "Teams")[0]
    assert headings[:8] == ("Team no", "Team", "Project title", "Project description", "Category", "Room", "Mentor", "Size")
    ideas.add_problems(event, [("Waste bins", "")])
    ideas.change_work(team, admin_user, problem=event.problems.get(), category="", title="", words="", links={})
    assert rows_of(build_export(event, "teams", admin_user)[1], "Teams")[0][:4] == ("Team no", "Team", "Problem statement", "Project title")
    assert rows_of(build_export(event, "marks", admin_user)[1], "Final")[1][:3] == (None, "Rockets", "Waste bins")


def test_a_file_says_when_each_team_is_on(make_event, team_of, client, admin_user, make_person):
    event = make_event(kind="pitching", title="Pitch Night", teams=(1, 3))
    judge = give_job(event, make_person(full_name="Dr. Judge"), "judge")[0]
    first, final = event.rounds.create(name="First pitch", position=1), event.rounds.create(name="Final", position=2)
    teams = [team_of(event, f"Leader {name}", name)[0] for name in ("Comets", "Rockets")]
    first.assignments.create(faculty=judge, team=teams[0])
    starts = timezone.localtime(event.starts_at).replace(hour=17, minute=0, second=0, microsecond=0)
    client.force_login(admin_user)
    assert "times" not in files_of(event) and client.get(reverse("event_export", args=[event.slug, "times"])).status_code == 404
    TeamTime.objects.create(team=teams[0], round=first, starts_at=starts + timedelta(minutes=10), minutes=10, place="Stage")
    TeamTime.objects.create(team=teams[1], round=first, starts_at=starts, minutes=10, place="Stage")
    TeamTime.objects.create(team=teams[1], round=final, starts_at=starts + timedelta(hours=1), minutes=5)
    assert "When each team is on" in client.get(reverse("event_home", args=[event.slug])).content.decode()
    headings, *rows = rows_of(client.get(reverse("event_export", args=[event.slug, "times"])).content)
    assert headings == ("Round", "From", "Until", "Where", "Team", "People", "Judges")
    at = lambda minutes: starts.replace(tzinfo=None) + timedelta(minutes=minutes)  # noqa: E731
    assert rows == [("First pitch", at(0), at(10), "Stage", "Rockets", "Leader Rockets", None),
                    ("First pitch", at(10), at(20), "Stage", "Comets", "Leader Comets", "Dr. Judge"),
                    ("Final", at(60), at(65), None, "Rockets", "Leader Rockets", None)]

    helper = make_person()
    give_job(event, helper, "volunteer")
    client.force_login(helper)
    assert client.get(reverse("event_export", args=[event.slug, "times"])).status_code == 403


def test_a_team_without_a_place_is_on_in_its_room(make_event, team_of, admin_user):
    event = make_event(kind="hackathon", teams=(1, 3))
    team, _ = team_of(event, "Asha Rao", "Rockets")
    team.room = Room.objects.create(event=event, name="L502")
    team.save()
    TeamTime.objects.create(team=team, round=event.rounds.create(name="Round 1"), starts_at=event.starts_at, minutes=5)
    assert rows_of(build_export(event, "times", admin_user)[1])[1][3] == "L502"
