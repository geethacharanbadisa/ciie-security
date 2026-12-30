"""Choosing which teams go on to the next round: what they can be sorted by, and the Excel file with all that is known about them."""

from io import BytesIO

import pytest
from django.urls import reverse
from openpyxl import load_workbook

from access.services import give_job
from judging import rubric
from judging.going_on import choice_of
from judging.models import RoundOutcome
from teams.ideas import add_problems, change_work, sort_into
from teams.services import set_rules
from tests.excel import rows_of
from tests.marking import give, give_marks, make_round, make_teams
from tests.reading import main_words

pytestmark = pytest.mark.django_db


@pytest.fixture
def hackathon(make_event, team_of, judge_at):
    """Five teams in two categories, most of them with a problem statement, and the marks of a first look: Lotus 10, Comet 8, Orbit 8,
    Rocket 4, and Nova, whose judge is still at it."""
    event = make_event(kind="hackathon", title="Hack Night", teams=(1, 3))
    set_rules(event, by_category=True, categories=["Health", "Farming"])
    add_problems(event, [("Clinics", ""), ("Medicine", "")], "Health")
    add_problems(event, [("Crops", "")], "Farming")
    first, judge = make_round(event, "First look"), judge_at(event, "Dr. Rao")
    make_round(event, "Final", opens_at=None, closes_at=None)
    settings = rubric.settings_for(event)
    settings.eliminate_teams = True
    settings.save()
    for name, category, problem, stars in (("Lotus", "Health", "Clinics", 5), ("Comet", "Health", "Medicine", 4), ("Orbit", "Farming", "Crops", 4),
                                           ("Rocket", "Farming", "", 2), ("Nova", "", "", None)):
        team, _ = team_of(event, f"Leader of {name}", name)
        if problem:
            change_work(team, None, problem=event.problems.get(title=problem), category="", title=f"{name}'s idea", words="", links={})
        else:
            sort_into([team], category)
        sheet, = give(judge, first, team)
        if stars:
            give_marks(sheet, stars)
    return event


def address(event, name="event_who_goes_on") -> str:
    return reverse(name, args=[event.slug, event.rounds.first().pk])


def file_of(client, event, send=None):
    answer = client.get(address(event, "event_who_goes_on_file")) if send is None else client.post(address(event, "event_who_goes_on_file"), send)
    assert answer.status_code == 200
    return answer


def ids(event, *names) -> str:
    return ",".join(str(event.teams.get(name=name).pk) for name in names)


# --- What the teams can be sorted by ------------------------------------------------------------------


def test_each_team_with_its_category_and_its_problem_statement(hackathon):
    choice = choice_of(hackathon.rounds.first())
    assert [(row.team.name, row.place, row.category, row.problem) for row in choice.rows] == [
        ("Lotus", 1, "Health", "Clinics"), ("Comet", 2, "Health", "Medicine"), ("Orbit", 2, "Farming", "Crops"), ("Rocket", 4, "Farming", ""), ("Nova", 0, "", "")]
    assert [(way.key, way.parts, way.some_in_none) for way in choice.ways] == [
        ("category", ["Health", "Farming"], True), ("problem", ["Clinics", "Medicine", "Crops"], True)]
    assert (choice.ticked, choice.decided) == (set(), False)


def test_only_what_the_teams_of_the_round_are_in(hackathon, admin_user):
    first, final = hackathon.rounds.all()
    make_round(hackathon, "Last of all", opens_at=None, closes_at=None)
    health = list(hackathon.teams.filter(category="Health"))
    rubric.decide(first, hackathon.teams.all(), health, by=admin_user)
    choice = choice_of(first)
    assert choice.ticked == {team.pk for team in health} and choice.decided and len(choice.ways) == 2
    choice = choice_of(final)  # all of them are in Health now, so nothing is left to sort by it
    assert [(way.key, way.parts, way.some_in_none) for way in choice.ways] == [("problem", ["Clinics", "Medicine"], False)]


def test_the_judges_groups_are_one_more_way(hackathon, judge_at):
    first, strict = hackathon.rounds.first(), judge_at(hackathon, "Dr. Strict")
    assert len(choice_of(first).ways) == 2
    for sheet in give(strict, first, *make_teams(hackathon, "Alpha", "Beta")):
        give_marks(sheet, 1)
    groups = choice_of(first).ways[2]
    assert (groups.key, groups.word, groups.parts, groups.some_in_none, groups.can_be_shown) == ("group", "judge", ["Dr. Rao", "Dr. Strict"], False, False)


def test_an_event_without_any_of_them(make_event, judge_at, admin_user, client):
    event = make_event(kind="ideathon", title="Idea Sprint")
    first, teams = make_round(event, "First look"), make_teams(event, "Lotus", "Comet")
    make_round(event, "Final")
    give(judge_at(event), first, *teams)
    assert choice_of(first).ways == []
    client.force_login(admin_user)
    said = main_words(client.get(address(event)))
    assert "How many go on?" in said and not any(words in said for words in ("Category", "Problem statement", "Which ones?"))


# --- The page ------------------------------------------------------------------------------------------


def test_the_page_can_show_one_category_or_one_problem_statement(hackathon, admin_user, client):
    client.force_login(admin_user)
    page = client.get(address(hackathon))
    said, html = main_words(page), page.content.decode()
    assert "Category All Health Farming No category" in said and "Problem statement All Clinics Medicine Crops No problem statement" in said
    assert "Which ones? The best ones As many from each category As many from each problem statement" in said
    assert "Lotus Health · Clinics 10 out of 10" in said and "Rocket Farming 4 out of 10" in said and "Nova Still missing: Dr. Rao No marks yet" in said
    assert html.count('data-category="Health" data-problem=') == 2 and html.count('data-problem="Crops"') == 1


# --- The Excel file -----------------------------------------------------------------------------------


def test_the_file_has_every_team_with_all_that_is_known_about_it(hackathon, admin_user, client):
    client.force_login(admin_user)
    lotus = hackathon.teams.get(name="Lotus")
    lotus.code_link = "https://example.com/lotus"
    lotus.save()
    person = lotus.members.get().registration.person
    person.phone = "9876543210"
    person.save()
    rubric.decide(hackathon.rounds.first(), hackathon.teams.all(), [lotus], by=admin_user)
    answer = file_of(client, hackathon)
    assert f'filename="{hackathon.slug}-who-goes-on-first-look-' in answer["Content-Disposition"]
    headings, *rows = rows_of(answer.content, "Teams")
    rows = [dict(zip(headings, row)) for row in rows]
    assert headings[:5] == ("Goes on", "Place", "Marks (out of 10)", "Marks of each judge", "Still missing")
    assert [(row["Team"], row["Goes on"], row["Place"], row["Marks (out of 10)"]) for row in rows] == [
        ("Lotus", "Yes", 1, 10), ("Comet", "No", 2, 8), ("Orbit", "No", 2, 8), ("Rocket", "No", 4, 4), ("Nova", "No", None, None)]
    first = rows[0]
    assert (first["Problem statement"], first["Category"], first["Project title"]) == ("Clinics", "Health", "Lotus's idea")
    assert (first["Link to the code"], first["Leader's phone"], first["Member 1 name (leader)"]) == ("https://example.com/lotus", "9876543210", "Leader of Lotus")
    assert (first["Marks of each judge"], rows[4]["Still missing"]) == ("Dr. Rao: 10", "Dr. Rao")

    headings, *rows = rows_of(answer.content, "People")
    rows = [dict(zip(headings, row)) for row in rows]
    assert [(row["Goes on"], row["Place"], row["Team"], row["Name"], row["Leads the team"]) for row in rows[:2]] == [
        ("Yes", 1, "Lotus", "Leader of Lotus", "Yes"), ("No", 2, "Comet", "Leader of Comet", "Yes")]
    book = load_workbook(BytesIO(answer.content))
    assert book["Teams"].auto_filter.ref.startswith("A1:") and book["People"].auto_filter.ref.endswith("6")  # each heading can sort and hide rows


def test_the_file_goes_by_what_is_ticked_and_shown_right_now(hackathon, admin_user, client):
    """And saves nothing of that."""
    client.force_login(admin_user)
    answer = file_of(client, hackathon, {"ticked": ids(hackathon, "Comet", "Orbit"), "only": ids(hackathon, "Lotus", "Comet")})
    note, headings, *rows = rows_of(answer.content, "Teams")
    assert note[0] == "Who goes on is not saved on the website yet."
    assert [(row[0], row[headings.index("Team")]) for row in rows] == [("No", "Lotus"), ("Yes", "Comet")]
    assert len(rows_of(answer.content, "People")) == 4
    assert not RoundOutcome.objects.exists()
    # Nobody ticked is an answer too, and so are ticks that are saved already.
    rubric.decide(hackathon.rounds.first(), hackathon.teams.all(), [hackathon.teams.get(name="Orbit")], by=admin_user)
    _, _, *rows = rows_of(file_of(client, hackathon, {"ticked": "", "only": ""}).content, "Teams")
    assert [row[0] for row in rows] == ["No"] * 5
    headings, *rows = rows_of(file_of(client, hackathon, {"ticked": ids(hackathon, "Orbit"), "only": ""}).content, "Teams")
    assert headings[0] == "Goes on" and [row[0] for row in rows] == ["No", "No", "Yes", "No", "No"]
    # What no page of ours sends changes nothing.
    headings, *rows = rows_of(file_of(client, hackathon, {"only": "x,-1,²"}).content, "Teams")
    assert len(rows) == 5


def test_the_file_is_for_admins_and_needs_a_next_round(hackathon, organiser, admin_user, client):
    first, final = hackathon.rounds.all()
    give_job(hackathon, organiser, "organiser", switches={"see_marks": True, "download": True})
    for person, round_, answer in ((organiser, first, 403), (admin_user, final, 404)):
        client.force_login(person)
        assert client.get(reverse("event_who_goes_on_file", args=[hackathon.slug, round_.pk])).status_code == answer
        assert client.post(reverse("event_who_goes_on_file", args=[hackathon.slug, round_.pk]), {"ticked": "1"}).status_code == answer
