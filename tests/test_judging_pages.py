"""The pages of judging: the rounds, each with a mark sheet, which judge marks which team, and the marks. (The rules for who may mark
whom are in test_allocation.py, and what a hackathon needs besides is in test_rubric.py and test_faculty_flow.py.)"""

import re
from datetime import timedelta
from decimal import Decimal

import pytest
from django.db.models import Min
from django.urls import reverse
from django.utils import timezone

from access.models import EventJob
from access.services import change_job, give_job
from events.models import Event
from judging import rubric
from judging.allocation import share_out
from judging.models import Assignment, Round, RubricSettings
from judging.selectors import groups_in
from judging.services import hide_marks, save_ratings, set_up_rounds, show_marks
from registrations.services import register
from teams.models import Room, TeamMember
from teams.services import move_to_room, set_mentor
from tests.marking import give, give_marks, make_round, make_teams, score_of
from tests.reading import main_words, words
from times.models import TeamTime

pytestmark = pytest.mark.django_db
Job = EventJob.Job


@pytest.fixture
def ideathon(make_event, organiser):
    event = make_event(kind="ideathon", title="Idea Sprint")
    give_job(event, organiser, Job.ORGANISER)
    return event


@pytest.fixture
def boss(client, admin_user):
    client.force_login(admin_user)
    return admin_user


def address(name, event, *args) -> str:
    return reverse(f"event_{name}", args=[event.slug, *args])


def page_of(client, name, event, *args) -> str:
    answer = client.get(address(name, event, *args))
    assert answer.status_code == 200, (name, answer.status_code)
    return answer.content.decode()


def sheet(*lines, old=(), **boxes) -> dict:
    """What the page of a round sends. lines: (what they look at, out of). old: the saved lines among them, that come first."""
    data = {"name": "Final", "line-TOTAL_FORMS": len(lines), "line-INITIAL_FORMS": len(old), "line-MIN_NUM_FORMS": 0, "line-MAX_NUM_FORMS": 1000}
    for number, (label, marks) in enumerate(lines):
        data |= {f"line-{number}-label": label, f"line-{number}-max_marks": marks}
    for number, line in enumerate(old):
        data[f"line-{number}-id"] = line.pk
    return data | boxes


def listed(client, event, round_) -> str:
    """The words of the page Who marks which team, for this round."""
    return main_words(client.get(address("judges", event), {"round": round_.pk}))


def teams_of(judge) -> list[str]:
    return sorted(judge.assignments.values_list("team__name", flat=True))


def lines_of(round_) -> list[tuple[str, int]]:
    return [(line.label, int(line.max_marks)) for line in round_.criteria.all()]


# --- Setting it up ------------------------------------------------------------------------------------


USUAL = [("The problem", 10), ("The idea", 10), ("Can it work", 10), ("What it changes", 10), ("How they show it", 10)]


def set_up(client, event, **answers):
    return client.post(address("rounds", event), answers)


def asked(client, event) -> set[str]:
    """The questions on the page that sets the judging up, for whoever is signed in."""
    return set(client.get(address("rounds", event)).context["form"].fields)


def test_two_questions_set_the_judging_up(client, ideathon, boss):
    page = page_of(client, "rounds", ideathon)
    assert "Set up the judging" in page and "The problem, the idea, can it work, what it changes and how they show it, each out of 10." in page
    assert set_up(client, ideathon, looks_at="usual", often=2)["Location"] == address("rounds", ideathon)
    first, final = ideathon.rounds.all()
    assert (first.name, final.name) == ("First look", "Final") and lines_of(first) == lines_of(final) == USUAL
    assert first.total_marks == 50 and first.criteria.first().description == "Is it a real problem, and do they know who has it?"
    assert (first.opens_at, first.closes_at, final.opens_at) == (ideathon.starts_at, None, None)
    page = page_of(client, "rounds", ideathon)
    assert "Done. The judges can give marks as soon as the event starts." in page and "What it changes 10" in words(page)
    assert not {"rubric", "criteria", "criterion", "faculty"} & set(words(page).lower().split())


def test_once_is_one_round_and_it_can_begin_at_once(client, ideathon, boss):
    ideathon.starts_at = timezone.now() - timedelta(minutes=5)
    ideathon.save()
    set_up(client, ideathon, looks_at="usual", often=1)
    assert [round_.name for round_ in ideathon.rounds.all()] == ["Judging"] and ideathon.rounds.get().is_open()
    assert "Done. The judges can give marks now." in page_of(client, "rounds", ideathon)


def test_whoever_is_slower_changes_nothing(client, ideathon, boss):
    for answer in ({"looks_at": "usual", "often": 1}, {"looks_at": "usual", "often": 2}):
        assert set_up(client, ideathon, **answer)["Location"] == address("rounds", ideathon)
    assert ideathon.rounds.count() == 1
    # In the very same moment: neither has seen the other one.
    set_up_rounds(ideathon, [("First look", None), ("Final", None)])
    assert ideathon.rounds.count() == 1


def test_a_pitching_day_has_other_usual_things(client, make_event, boss):
    event = make_event(kind="pitching", title="Pitch Night")
    set_up(client, event, looks_at="usual", often=1)
    assert [label for label, _ in lines_of(event.rounds.get())] == ["The problem", "The solution", "Who pays for it", "The team", "The pitch"]


def test_an_own_list_and_the_same_one_in_the_final(client, ideathon, boss):
    own = set_up(client, ideathon, looks_at="own", often=2)["Location"]
    first, final = ideathon.rounds.all()
    assert own == f"{address('round', ideathon, first.pk)}?own=1" and not first.criteria.exists()
    page = client.get(own).content.decode()
    assert page.count("data-line>") == 4 and "The problem" not in page  # three empty lines, and the one that "Add a line" copies
    client.post(own, sheet(("Idea", 10), ("Pitch", 15), ("", 10), name="First look", **{"line-0-strong_text": "Wow"}))
    first.refresh_from_db()
    assert lines_of(first) == [("Idea", 10), ("Pitch", 15)] and first.total_marks == 25  # nobody types what they add up to
    # The sheet of the final starts with the same lines, and they are saved as they are.
    page = page_of(client, "round", ideathon, final.pk)
    assert "These lines are the same as in First look." in words(page) and 'value="Pitch"' in page and "Wow" in page
    client.post(address("round", ideathon, final.pk), sheet(("Idea", 10), ("Pitch", 20), ("Slides", 5), **{"line-2-DELETE": "on"}))
    assert lines_of(final) == [("Idea", 10), ("Pitch", 20)]


def test_an_organiser_sets_the_judging_up_too(client, ideathon, organiser):
    client.force_login(organiser)
    assert asked(client, ideathon) == {"looks_at", "often"}
    set_up(client, ideathon, looks_at="own", often=2)
    assert ideathon.rounds.count() == 2 and not ideathon.rounds.exclude(criteria=None).exists()
    page = page_of(client, "round", ideathon, ideathon.rounds.first().pk)
    assert "These lines are the usual ones." in words(page) and 'value="The problem"' in page and "Together 50 marks" in words(page)
    assert "They talked to people who have it, and can show it" in page  # what 5 stars stand for


def test_the_questions_can_come_from_a_file(client, ideathon, boss):
    assert "Our own questions from a file" in page_of(client, "rounds", ideathon)
    assert set_up(client, ideathon, looks_at="file")["Location"] == reverse("rubric_import", args=[ideathon.slug])
    assert not ideathon.rounds.exists()  # the file makes them


def test_without_the_switch_for_rounds_there_is_nothing_to_set_up(client, ideathon, organiser):
    change_job(ideathon.jobs.organisers().get(), switches={"edit_rounds": False})
    client.force_login(organiser)
    assert "No round yet" in page_of(client, "rounds", ideathon)
    set_up(client, ideathon, looks_at="usual", often=1)
    assert not ideathon.rounds.exists()


def test_answers_that_are_missing(client, ideathon, make_event, boss):
    make_round(make_event(kind="pitching", title="Pitch to win"))
    for wrong, says in (({"looks_at": "same"}, "Choose the event."), ({"looks_at": "same", "source": 0}, "Select a valid choice."),
                        ({"looks_at": "usual"}, "Choose one."), ({"often": 1}, "This field is required.")):
        answer = set_up(client, ideathon, **wrong)
        assert answer.status_code == 200 and says in answer.content.decode() and not ideathon.rounds.exists()


def test_the_rounds_of_another_event_can_be_used_again(client, make_event, ideathon, boss, organiser):
    assert "source" not in asked(client, ideathon) and "The same as at another event" not in page_of(client, "rounds", ideathon)
    old = make_event(kind="pitching", title="Pitch to win")
    make_round(old, "Heats", ("Pitch", 30)), make_round(old, "Final", ("Pitch", 40))
    draft = make_event(kind="pitching", title="Secret draft", status=Event.Status.DRAFT)
    make_round(draft, "Final", ("Secret", 30))
    assert "Pitch to win" in page_of(client, "rounds", ideathon) and "Secret draft" in page_of(client, "rounds", ideathon)  # an admin

    client.force_login(organiser)
    page = page_of(client, "rounds", ideathon)
    assert "Pitch to win" in page and "Secret draft" not in page
    set_up(client, ideathon, looks_at="same", source=draft.pk)
    assert not ideathon.rounds.exists()
    assert set_up(client, ideathon, looks_at="same", source=old.pk)["Location"] == address("rounds", ideathon)
    assert [(round_.name, lines_of(round_), round_.opens_at) for round_ in ideathon.rounds.all()] == [
        ("Heats", [("Pitch", 30)], ideathon.starts_at), ("Final", [("Pitch", 40)], None)]


def test_an_event_without_more_rounds_has_one(client, make_event, boss):
    event, two, one = (make_event(kind=kind, title=title, **more) for kind, title, more in (
        ("session", "Quiz", {"blocks": ["names", "teams", "judges"]}), ("ideathon", "Two rounds", {}), ("ideathon", "One round", {})))
    make_round(two, "First look"), make_round(two), make_round(one)
    page = page_of(client, "rounds", event)
    assert asked(client, event) == {"looks_at", "source"} and "One round" in page and "Two rounds" not in page
    set_up(client, event, looks_at="usual")
    assert event.rounds.get().name == "Judging" and "Add a round" not in page_of(client, "rounds", event)
    assert client.get(address("round_add", event)).status_code == 404


# --- Rounds and their mark sheets ---------------------------------------------------------------------


def test_one_more_round_starts_with_the_lines_of_the_last(client, ideathon, boss):
    make_round(ideathon, "First look", ("Idea", 20))
    page = page_of(client, "round_add", ideathon)
    assert 'value="Round 2"' in page and 'value="Idea"' in page and 'value="20"' in page and "Together 20 marks" in words(page)
    client.post(address("round_add", ideathon), sheet(("Idea", 20), ("Pitch", 15)))
    assert lines_of(ideathon.rounds.last()) == [("Idea", 20), ("Pitch", 15)] and "No time yet" in page_of(client, "rounds", ideathon)


def test_a_mark_sheet_keeps_its_order(client, ideathon, boss):
    """New lines come last, and a line can be taken away."""
    round_ = make_round(ideathon, "Final", ("Idea", 10), ("Team", 10))
    idea, team = round_.criteria.all()
    client.post(address("round", ideathon, round_.pk),
                sheet(("Idea", 20), ("Team", 10), ("Pitch", 5), ("Slides", 5), old=[idea, team], **{"line-1-DELETE": "on"}))
    round_.refresh_from_db()
    assert lines_of(round_) == [("Idea", 20), ("Pitch", 5), ("Slides", 5)] and round_.total_marks == 30


def test_a_round_that_is_filled_in_wrongly_says_so_and_keeps_what_was_typed(client, ideathon, boss):
    now = timezone.localtime().replace(second=0, microsecond=0)
    box = "%Y-%m-%dT%H:%M"
    answer = client.post(address("round_add", ideathon), sheet(
        ("Idea", 0), opens_at=now.strftime(box), closes_at=(now - timedelta(hours=1)).strftime(box)))
    page = answer.content.decode()
    assert answer.status_code == 200 and not ideathon.rounds.exists()
    assert "The round has to close after it opens." in page and 'value="Idea"' in page


def test_pressing_save_twice_makes_one_round(client, ideathon, boss, monkeypatch):
    add, all_rounds = address("round_add", ideathon), address("rounds", ideathon)
    assert client.post(add, sheet(("Idea", 10)))["Location"] == all_rounds
    assert "There is a round with this name already." in client.post(add, sheet(("Idea", 10), name="final")).content.decode()
    assert ideathon.rounds.count() == 1
    # In the very same moment: neither has seen the other one, and the database keeps the second out.
    monkeypatch.setattr("judging.forms.RoundForm.clean_name", lambda form: form.cleaned_data["name"])
    monkeypatch.setattr("judging.manage_views.Max", lambda place: Min(place) - 1)
    assert client.post(add, sheet(("Idea", 10)))["Location"] == all_rounds
    assert ideathon.rounds.count() == 1 and "This round is saved already." in page_of(client, "rounds", ideathon)


def test_an_organiser_makes_the_mark_sheet_and_says_what_each_star_stands_for(client, ideathon, organiser):
    round_ = make_round(ideathon)
    client.force_login(organiser)
    stars = {"line-0-star_1": "No idea yet", "line-0-star_5": "New to all of us"}
    client.post(address("round", ideathon, round_.pk), sheet(("Idea", 20), old=[round_.criteria.get()], **stars))
    assert lines_of(round_) == [("Idea", 20)] and round_.criteria.get().options == ["No idea yet", "", "", "", "New to all of us"]
    page = page_of(client, "round", ideathon, round_.pk)
    assert "No idea yet" in page and "A strong team" not in page  # it says the same as 5 stars, and only older sheets have it
    client.post(address("round", ideathon, round_.pk), sheet(("Idea", 20), old=[round_.criteria.get()]))
    assert round_.criteria.get().options == []
    change_job(ideathon.jobs.organisers().get(), switches={"edit_rounds": False})
    assert client.get(address("round", ideathon, round_.pk)).status_code == 403


def test_a_mark_sheet_with_marks_on_it_is_locked(client, ideathon, boss, judge_at):
    round_, line = make_round(ideathon), None
    give_marks(*give(judge_at(ideathon), round_, *make_teams(ideathon, "Rocket")))
    line, edit = round_.criteria.get(), address("round", ideathon, round_.pk)
    page = page_of(client, "round", ideathon, round_.pk)
    assert "The judges have given marks on it" in page and "data-line" not in page and "Delete this round" not in page
    client.post(edit, sheet(("Other", 50), old=[line], name="The final"))
    round_.refresh_from_db()
    assert (round_.name, lines_of(round_)) == ("The final", [("Idea", 10)])  # the name isn't part of the sheet
    client.post(edit, {"action": "unlock"})
    client.post(edit, sheet(("The idea", 20), old=[line]))
    assert lines_of(round_) == [("The idea", 20)]


def test_only_an_admin_unlocks_a_mark_sheet(client, ideathon, organiser, judge_at):
    round_ = make_round(ideathon)
    give_marks(*give(judge_at(ideathon), round_, *make_teams(ideathon, "Rocket")))
    client.force_login(organiser)
    assert "Change the mark sheet anyway" not in page_of(client, "round", ideathon, round_.pk)
    assert client.post(address("round", ideathon, round_.pk), {"action": "unlock"}).status_code == 403


def test_a_new_mark_sheet_asks_only_what_was_put_on_it(ideathon, make_event):
    """No questions in words, no marks that a team gives itself and nothing to recommend. At a hackathon every team is in every round."""
    for event, some_go_on in ((ideathon, True), (make_event(kind="hackathon", title="Hack"), False)):
        settings = rubric.settings_for(event)
        assert make_round(event).comment_prompts == [] and (settings.self_score_max, settings.recommendations) == (None, [])
        assert (settings.eliminate_teams, settings.all_rounds_count) == (some_go_on, not some_go_on)


def test_a_hackathon_can_have_three_rounds_and_the_later_ones_count_more(client, make_event, boss):
    hack = make_event(kind="hackathon", title="Hack")
    assert "The later ones count more: 25, 35 and 40 out of 100." in page_of(client, "rounds", hack)
    set_up(client, hack, looks_at="usual", often=3)
    assert [(round_.name, round_.weight) for round_ in hack.rounds.all()] == [
        ("Round 1", Decimal("0.25")), ("Round 2", Decimal("0.35")), ("Round 3", Decimal("0.40"))]
    assert [label for label, _ in lines_of(hack.rounds.last())] == ["The problem", "The solution", "What works", "What it changes", "How they show it"]
    two = make_event(kind="hackathon", title="Two rounds")
    set_up(client, two, looks_at="usual", often=2)
    assert [round_.weight for round_ in two.rounds.all()] == [None, None]  # both count the same


def test_open_and_close_a_round_and_show_its_marks(client, ideathon, boss, judge_at):
    round_ = make_round(ideathon, opens_at=None, closes_at=None)
    judge, team = judge_at(ideathon), make_teams(ideathon, "Rocket")[0]
    given, = give(judge, round_, team)
    act = lambda what: client.post(address("round_do", ideathon, round_.pk, what))  # noqa: E731
    assert act("open")["Location"] == address("rounds", ideathon)  # and not the hackathon's Overview
    assert "Open now" in page_of(client, "rounds", ideathon) and "0 of 1 mark sheets are in" in page_of(client, "rounds", ideathon)
    give_marks(given)
    act("close"), act("publish")
    page = page_of(client, "rounds", ideathon)
    assert "1 of 1 mark sheets are in" in page and "The teams see their marks." in page
    act("unpublish")
    assert "The teams don't see their marks." in page_of(client, "rounds", ideathon)


def test_hidden_marks_stay_hidden_though_a_time_was_chosen(ideathon):
    """The marks came by themselves at that time. Taking them back takes the time away too, or they would be back at once."""
    past, later = timezone.now() - timedelta(hours=1), timezone.now() + timedelta(days=1)
    round_ = make_round(ideathon, release_marks_at=past)
    assert round_.marks_released()
    hide_marks(round_)
    assert not Round.objects.get().marks_released() and Round.objects.get().release_marks_at is None
    round_.release_marks_at = later
    show_marks(round_)
    hide_marks(round_)
    assert Round.objects.get().release_marks_at == later  # a time that is still to come stays


# --- Who marks which team -----------------------------------------------------------------------------


def test_what_is_missing_first(client, ideathon, boss, judge_at):
    says = lambda: words(page_of(client, "judges", ideathon))  # noqa: E731
    assert "First the teams" in says()
    make_teams(ideathon, "Rocket", "Comet")
    assert "First the judges" in says()
    judge_at(ideathon)
    assert "First a round" in says()
    make_round(ideathon)
    assert "2 of 2 teams have no judge in Final: Comet, Rocket." in says() and "No teams yet" in says()


def test_a_judge_who_is_switched_off_gets_no_teams(client, ideathon, boss, judge_at):
    on, off = judge_at(ideathon, "Prof. On"), judge_at(ideathon, "Prof. Off")
    change_job(off, is_active=False)
    teams, round_ = make_teams(ideathon, "Rocket", "Comet"), make_round(ideathon)
    page = client.post(address("judges", ideathon), {"per_team": 1}, follow=True).content.decode()
    assert on.assignments.count() == 2 and not off.assignments.exists()
    assert "Every team has a judge in Final." in page and "Every judge has about as many teams." in page
    assert client.get(address("judge", ideathon, off.pk)).status_code == 404
    # A team that only someone who is switched off marks counts as one without a judge.
    Assignment.objects.all().delete()
    give(off, round_, *teams)
    assert "2 of 2 teams have no judge" in page_of(client, "judges", ideathon)


def test_the_teams_of_one_judge(client, ideathon, boss, judge_at):
    asha, ravi = judge_at(ideathon, "Prof. Asha"), judge_at(ideathon, "Prof. Ravi")
    rocket, comet, orbit = make_teams(ideathon, "Rocket", "Comet", "Orbit")
    first, final = make_round(ideathon, "First look"), make_round(ideathon, "Final")
    give(ravi, first, rocket)
    page_address = address("judge", ideathon, asha.pk)
    page = client.get(f"{page_address}?round={first.pk}").content.decode()
    assert "The teams of Prof. Asha" in page and "Also: Prof. Ravi" in page
    client.post(f"{page_address}?round={first.pk}", {"teams": [rocket.pk, comet.pk], "every_round": "1"})
    theirs = lambda round_: sorted(asha.assignments.filter(round=round_).values_list("team__name", flat=True))  # noqa: E731
    assert theirs(first) == theirs(final) == ["Comet", "Rocket"]
    client.post(f"{page_address}?round={final.pk}", {"teams": [orbit.pk]})
    assert theirs(first) == ["Comet", "Rocket"] and theirs(final) == ["Orbit"]
    assert "2 teams: Comet, Rocket" in listed(client, ideathon, first) and "1 team: Orbit" in listed(client, ideathon, final)


def test_a_team_with_marks_stays_with_its_judge(client, ideathon, boss, organiser, judge_at):
    judge, (rocket, comet), round_ = judge_at(ideathon), make_teams(ideathon, "Rocket", "Comet"), make_round(ideathon)
    marked, _ = give(judge, round_, rocket, comet)
    give_marks(marked, submit=False)
    page_address = address("judge", ideathon, judge.pk)
    client.post(page_address, {"teams": []})
    assert [a.team for a in judge.assignments.all()] == [rocket] and marked.scores.exists()

    take_away = address("judge_sheet_delete", ideathon, marked.pk)
    assert take_away in client.get(page_address).content.decode()
    client.force_login(organiser)  # who may not change marks
    assert take_away not in client.get(page_address).content.decode()
    client.post(take_away)
    assert judge.assignments.filter(team=rocket).exists()
    client.force_login(boss)
    client.post(take_away)
    assert not judge.assignments.filter(team=rocket).exists()


def test_the_same_teams_in_every_round_is_for_events_where_all_stay_in(client, ideathon, boss, judge_at):
    asha, [rocket, comet] = judge_at(ideathon, "Prof. Asha"), make_teams(ideathon, "Rocket", "Comet")
    first, final = make_round(ideathon, "First look"), make_round(ideathon, "Final")
    offered = lambda: client.get(address("judge", ideathon, asha.pk), {"round": first.pk}).context["every_round"]  # noqa: E731
    assert not offered()  # only some teams go on to the final
    RubricSettings.objects.update_or_create(event=ideathon, defaults={"eliminate_teams": False})
    assert offered()
    give(asha, first, rocket)
    assert offered()
    give(asha, final, comet)
    assert not offered()  # the two rounds have different teams


def test_who_may_choose_the_teams(client, ideathon, organiser, judge_at, make_person):
    judge, team, round_ = judge_at(ideathon), make_teams(ideathon, "Rocket")[0], make_round(ideathon)
    pages = [address("judges", ideathon), address("judge", ideathon, judge.pk)]
    for person in (judge.person, make_person()):
        client.force_login(person)
        assert [client.get(page).status_code for page in pages] == [403, 403]
    change_job(ideathon.jobs.organisers().get(), switches={"edit_allocations": False})
    client.force_login(organiser)
    page = client.get(pages[0]).content.decode()
    assert "Share the teams out" not in page and "Choose teams" not in page and "Prof. One" in page
    assert client.post(pages[0], {"per_team": 1}).status_code == 403 and client.get(pages[1]).status_code == 403
    change_job(ideathon.jobs.organisers().get(), switches={"edit_allocations": True})
    client.post(pages[1], {"teams": [team.pk]})
    assert round_.assignments.get().faculty == judge


# --- Sharing the teams out ------------------------------------------------------------------------------


@pytest.fixture
def four_judges(ideathon, judge_at):
    """Four judges, eight teams and two rounds, after the first of which only some teams go on."""
    judges = [judge_at(ideathon, f"Prof. {name}") for name in ("Asha", "Meena", "Ravi", "Zoya")]
    make_teams(ideathon, *(f"Team {letter}" for letter in "ABCDEFGH"))
    make_round(ideathon, "First look")
    make_round(ideathon, "Final")
    return judges


def questions(client, event, round_=None) -> dict:
    """{the name of a question about sharing out: what is filled in at first}"""
    form = client.get(address("judges", event), {"round": round_.pk} if round_ else {}).context["form"]
    return {name: form[name].value() or False for name in form.fields}


def share_out_there(client, event, **answers) -> str:
    """What the next page says after someone shared the teams out."""
    return words(client.post(address("judges", event), {"judges_change": False, **answers}, follow=True).content.decode())


def test_the_questions_that_matter_here(client, ideathon, boss, judge_at, make_event, four_judges):
    first, final = ideathon.rounds.all()
    assert questions(client, ideathon, first) == {"per_team": 2, "in_groups": False, "judges_change": False, "every_round": False}
    assert questions(client, ideathon, final) == {"per_team": 4, "in_groups": False, "judges_change": False, "every_round": False}
    said = words(page_of(client, "judges", ideathon))
    assert "1 2 teams each 2 4 teams each 3 6 teams each All 4 8 teams each" in said and "It is fairest" not in said
    RubricSettings.objects.update_or_create(event=ideathon, defaults={"eliminate_teams": False})
    assert questions(client, ideathon, final) == {"per_team": 2, "in_groups": False, "judges_change": False, "every_round": True}

    pitching = make_event(kind="pitching", title="Pitch Night")  # where the teams come one after another
    judges = [judge_at(pitching, f"Prof. {name}") for name in ("Asha", "Meena")]
    make_teams(pitching, "Rocket", "Comet", "Orbit")
    round_ = make_round(pitching)
    assert questions(client, pitching) == {"per_team": 2}  # two judges make no two groups
    said = words(page_of(client, "judges", pitching))
    assert "1 About 2 teams each All 2 3 teams each" in said
    judges += [judge_at(pitching, f"Prof. {name}") for name in ("Ravi", "Zoya")]
    give(judges[0], round_, pitching.teams.first())
    assert questions(client, pitching) == {"per_team": 2, "in_groups": True, "afresh": False}


def test_judges_who_stay_together(client, ideathon, boss, four_judges):
    first = ideathon.rounds.first()
    assert "The judges work in 2 groups, each with about as many teams." in share_out_there(client, ideathon, per_team=2, in_groups=True)
    said = listed(client, ideathon, first)
    assert "The judges in First look (4) Group 1 4 teams: Team" in said and "Group 2 4 teams: Team" in said and "Group 3" not in said
    assert sorted(len(group.judges) for group in groups_in(first)) == [2, 2]
    assert all(said.count(f"Team {letter}") == 1 for letter in "ABCDEFGH")  # each one is named once, with its group
    # One judge gets a team of the other group: from now on they all have their own list again.
    judge = four_judges[0]
    give(judge, first, ideathon.teams.exclude(assignments__faculty=judge).first())
    said = listed(client, ideathon, first)
    assert "Group 1" not in said and "Prof. Asha Faculty" in said and "5 teams: Team" in said


def test_other_judges_in_every_round(client, ideathon, boss, four_judges):
    first, final = ideathon.rounds.all()
    share_out_there(client, ideathon, per_team=2, in_groups=True, judges_change=True, every_round="on")
    for team in ideathon.teams.all():
        marked = [set(round_.assignments.filter(team=team).values_list("faculty", flat=True)) for round_ in (first, final)]
        assert list(map(len, marked)) == [2, 2] and marked[0].isdisjoint(marked[1])
    # The page remembers the answers, but how many judges look at the few teams of a final is another question.
    assert questions(client, ideathon, first) | {"per_team": 2, "judges_change": True} == questions(client, ideathon, first)
    assert questions(client, ideathon, final)["per_team"] == 4
    share_out_there(client, ideathon, per_team=3, judges_change=True)
    assert questions(client, ideathon, first)["per_team"] == 3
    said = words(client.post(f"{address('judges', ideathon)}?round={final.pk}", {"per_team": 4, "judges_change": True}, follow=True).content.decode())
    assert "8 teams meet a judge again: there are too few judges for other ones in every round." in said
    assert questions(client, ideathon, first)["per_team"] == 3
    # Whoever chooses the teams of one judge by hand does that for one round.
    assert not client.get(address("judge", ideathon, four_judges[0].pk), {"round": first.pk}).context["every_round"]


def test_start_again(client, ideathon, boss, four_judges):
    first = ideathon.rounds.first()
    share_out_there(client, ideathon, per_team=2, in_groups=True)
    begun = first.assignments.first()
    give_marks(begun, submit=False)
    assert "Nothing changed: every team has its judges already." in share_out_there(client, ideathon, per_team=1)
    assert first.assignments.count() == 16
    share_out_there(client, ideathon, per_team=1, afresh="on")
    assert first.assignments.count() == 8 and first.assignments.filter(pk=begun.pk).exists()


def test_too_many_judges_and_too_few(client, ideathon, boss, judge_at, four_judges):
    first, asha = ideathon.rounds.first(), four_judges[0]
    ideathon.teams.exclude(name="Team A").delete()
    said = share_out_there(client, ideathon, per_team=2, in_groups=True)
    assert "There are fewer teams than judges. Prof." in said and "got none." in said
    first.assignments.all().delete()
    ideathon.jobs.judges().exclude(pk=asha.pk).delete()
    ideathon.teams.update(mentor=asha.person)
    said = share_out_there(client, ideathon, per_team=1)
    assert "Too few judges may mark Team A: nobody marks a team that they guide or are in." in said and "Done." not in said


def test_the_judges_of_a_final(client, ideathon, boss, four_judges):
    first, final = ideathon.rounds.all()
    said = listed(client, ideathon, final)
    assert "After First look an admin decides which teams go on to Final." in said and "have no judge" not in said
    assert "It is fairest when all the judges look at every team" in said and "teams each" not in said
    rubric.decide(first, ideathon.teams.all(), ideathon.teams.filter(name__in=["Team A", "Team B", "Team C"]), by=boss)
    said = listed(client, ideathon, final)
    assert "3 of 3 teams have no judge in Final: Team A, Team B, Team C." in said and "All 4 3 teams each" in said
    client.post(f"{address('judges', ideathon)}?round={final.pk}", {"per_team": 4, "judges_change": False})
    assert "All together 3 teams: Team A, Team B, Team C Prof. Asha" in listed(client, ideathon, final) and final.assignments.count() == 12


def test_the_page_says_which_judge_is_behind(client, ideathon, judge_at, boss):
    asha, ravi, [rocket, comet] = judge_at(ideathon, "Prof. Asha"), judge_at(ideathon, "Prof. Ravi"), make_teams(ideathon, "Rocket", "Comet")
    judge_at(ideathon, "Prof. Zoya")  # without a team
    later = timezone.now() + timedelta(hours=1)
    round_ = make_round(ideathon, opens_at=later, closes_at=None)
    first, _ = give(asha, round_, rocket, comet)
    give(ravi, round_, rocket)
    assert "mark sheets are in" not in listed(client, ideathon, round_)
    round_.opens_at = later - timedelta(hours=2)
    round_.save()
    assert "Not done yet" not in listed(client, ideathon, round_)  # nobody can be done so soon
    give_marks(first)
    said = listed(client, ideathon, round_)
    assert "1 of 2 mark sheets are in" in said and "0 of 1 mark sheets are in" in said and said.count("mark sheets are in") == 2
    assert "Not done yet (2) Prof. Asha Comet 1 left Prof. Ravi Rocket 1 left" in said
    round_.closes_at = timezone.now()
    round_.save()
    assert "Did not finish (2) Prof. Asha Comet 1 left" in listed(client, ideathon, round_)


def test_whoever_is_not_done_stands_with_the_rooms_to_look_in(client, make_event, judge_at, boss):
    hack = make_event(kind="hackathon", title="Hack", teams=(1, 3))
    upstairs, here = [Room.objects.create(event=hack, name=name) for name in ("L503", "L402")]
    rocket, comet, lotus, nova = make_teams(hack, "Rocket", "Comet", "Lotus", "Nova")
    move_to_room([rocket, lotus], upstairs)
    move_to_room([comet], here)
    done, one_left, behind = [judge_at(hack, name) for name in ("Prof. Done", "Prof. Nearly", "Prof. Behind")]
    round_ = make_round(hack)
    for sheet in (*give(done, round_, rocket, comet), give(one_left, round_, rocket, comet)[0]):
        give_marks(sheet)
    give(behind, round_, rocket, comet, lotus, nova)
    said = listed(client, hack, round_)
    assert said[said.index("Not done yet"):said.index("Share the teams out")].split() == (
        "Not done yet (2) Prof. Behind L402: Comet L503: Lotus, Rocket Nova 4 left Prof. Nearly L402: Comet 1 left").split()


def test_a_judge_with_two_teams_at_once(client, make_event, judge_at, boss):
    event = make_event(kind="pitching", title="Pitch Night")
    asha, ravi, [rocket, comet, orbit] = judge_at(event, "Prof. Asha"), judge_at(event, "Prof. Ravi"), make_teams(event, "Rocket", "Comet", "Orbit")
    round_ = make_round(event)
    for team in (rocket, comet, orbit):
        TeamTime.objects.create(team=team, round=round_, starts_at=event.starts_at, minutes=10, place=f"Room {team.name}")
    give(asha, round_, rocket, comet)
    assert "Prof. Asha has two teams at once: Comet and Rocket, at" in listed(client, event, round_)
    assert "more judge" not in listed(client, event, round_)
    give(ravi, round_, comet, orbit)
    assert "1 more judge has that too. See the times" in listed(client, event, round_)


# --- A judge who can't come -----------------------------------------------------------------------------


@pytest.fixture
def away(client, ideathon, judge_at):
    """Prof. Asha marks three teams, and has begun with the first of them. Prof. Ravi and Prof. Meena mark one each."""
    judges = [judge_at(ideathon, name) for name in ("Prof. Asha", "Prof. Ravi", "Prof. Meena")]
    rocket, comet, orbit = make_teams(ideathon, "Rocket", "Comet", "Orbit")
    round_ = make_round(ideathon)
    give(judges[0], round_, rocket, comet, orbit)
    give(judges[1], round_, comet)
    give(judges[2], round_, orbit)
    return judges


def leaves(client, judge, **answers) -> str:
    """What the next page says when this judge can't come."""
    return words(client.post(address("judge_away", judge.event, judge.pk), {"to": "shared", **answers}, follow=True).content.decode())


def test_the_others_share_the_teams_of_a_judge_who_cannot_come(client, ideathon, boss, away):
    asha, ravi, meena = away
    assert address("judge_away", ideathon, asha.pk) in page_of(client, "judge", ideathon, asha.pk)
    page = client.get(address("judge_away", ideathon, asha.pk))
    assert "Prof. Asha can't come? They still have these teams to mark. Final Comet, Orbit, Rocket" in main_words(page)
    assert "when" not in page.context["form"].fields and page.context["form"]["to"].value() == "shared"
    said = leaves(client, asha)
    assert "These judges have more teams now: Prof." in said and "Prof. Asha is no longer a judge here." in said
    assert ideathon.jobs.judges().count() == 2 and Assignment.objects.count() == 5 and "Every team has a judge" in said


def test_one_judge_gets_all_the_teams_or_nobody_does(client, ideathon, boss, away):
    asha, ravi, meena = away
    said = leaves(client, asha, to=ravi.pk)
    assert "more teams now: Prof. Ravi (2)." in said and "Prof. Ravi could not take Comet: they mark or guide it already." in said
    assert teams_of(ravi) == ["Comet", "Orbit", "Rocket"]
    said = leaves(client, ravi, to="nobody")
    assert "The other judges go on without Prof. Ravi." in said and "2 of 3 teams have no judge in Final: Comet, Rocket." in said
    assert teams_of(meena) == ["Orbit"] and list(ideathon.jobs.judges()) == [meena]


def test_nobody_else_is_there(client, ideathon, boss, away):
    asha, ravi, meena = away
    for other in (ravi, meena):
        change_job(other, is_active=False)
    page = client.get(address("judge_away", ideathon, asha.pk))
    assert [value for value, _ in page.context["form"].fields["to"].choices] == ["nobody"]
    assert "The other judges go on without Prof. Asha." in leaves(client, asha, to="nobody")
    # The teams of those who are switched off need someone too.
    change_job(ravi, is_active=True)
    assert f"{address('judge_away', ideathon, meena.pk)}\">Who marks their teams?" in page_of(client, "judges", ideathon)
    leaves(client, meena)
    assert teams_of(ravi) == ["Comet", "Orbit"] and list(ideathon.jobs.judges()) == [ravi]


def test_what_a_judge_has_begun_with_stays_theirs(client, ideathon, boss, away):
    asha = away[0]
    begun = asha.assignments.get(team__name="Rocket")
    give_marks(begun, submit=False)
    said = leaves(client, asha)
    assert "Prof. Asha has begun with Rocket. That stays, and they can still finish it." in said and "is no longer a judge" not in said
    asha.refresh_from_db()
    assert asha.is_active and teams_of(asha) == ["Rocket"]
    # Nothing is left that they could pass on. Once their marks are in, they can leave, and the marks stay.
    assert "Prof. Asha has no teams left to mark." in client.get(address("judge_away", ideathon, asha.pk), follow=True).content.decode()
    give_marks(begun)
    give(asha, begun.round, ideathon.teams.get(name="Comet"))  # which all the others have by now
    assert client.get(address("judge_away", ideathon, asha.pk)).context["form"]["to"].value() == "nobody"
    assert "Prof. Asha can't give marks any more. The marks that they gave stay." in leaves(client, asha, to="nobody")
    asha.refresh_from_db()
    assert not asha.is_active and begun.scores.exists()


def test_a_judge_who_misses_one_round(client, ideathon, boss, away):
    asha, ravi, meena = away
    final, more = ideathon.rounds.get(), make_round(ideathon, "Show", opens_at=None, closes_at=None)
    give(asha, more, ideathon.teams.first())
    form = client.get(address("judge_away", ideathon, asha.pk)).context["form"]
    assert [label for _, label in form.fields["when"].choices] == ["In every round", "Only in Final", "Only in Show"]
    said = leaves(client, asha, when=more.pk)
    assert "is no longer a judge" not in said and not more.assignments.filter(faculty=asha).exists()
    assert ideathon.jobs.judges().active().count() == 3 and final.assignments.filter(faculty=asha).count() == 3


def test_a_group_goes_on_without_one_of_them(client, ideathon, boss, four_judges):
    first = ideathon.rounds.first()
    share_out_there(client, ideathon, per_team=2, in_groups=True)
    form = client.get(address("judge_away", ideathon, four_judges[0].pk)).context["form"]
    assert form["to"].value() == "nobody" and len(form.others) == 2  # the other one of the group has these teams already
    leaves(client, four_judges[0], to="nobody")
    assert sorted(len(group.judges) for group in groups_in(first)) == [1, 2]


def test_who_may_say_that_a_judge_cannot_come(client, ideathon, organiser, away, make_event):
    asha, ravi, meena = away
    client.force_login(asha.person)
    assert client.get(address("judge_away", ideathon, asha.pk)).status_code == 403
    client.force_login(organiser)  # who may not add judges
    said = leaves(client, asha)
    assert "Prof. Asha is still on the list of judges. An admin can take them off." in said and not teams_of(asha)
    change_job(ideathon.jobs.organisers().get(), switches={"add_judges": True})
    assert "Prof. Ravi is no longer a judge here." in leaves(client, ravi)
    change_job(ideathon.jobs.organisers().get(), switches={"edit_allocations": False})
    assert client.post(address("judge_away", ideathon, meena.pk), {"to": "shared"}).status_code == 403


def test_judges_see_who_looks_at_the_same_teams(client, ideathon, away):
    asha, ravi, meena = away
    mine = lambda judge: (client.force_login(judge.person), main_words(client.get(reverse("judge_teams", args=[ideathon.slug]))))[1]  # noqa: E731
    assert "together with Prof. Asha." in mine(ravi) and "together with" not in mine(asha)
    give(meena, ideathon.rounds.get(), ideathon.teams.get(name="Comet"))
    assert "You look at them together with Prof. Asha and Prof. Meena." in mine(ravi)
    change_job(asha, is_active=False)
    assert "You look at them together with Prof. Meena." in mine(ravi)


# --- What the others see ------------------------------------------------------------------------------


def test_a_judge_marks_their_teams(client, ideathon, judge_at):
    judge, (rocket, comet), round_ = judge_at(ideathon), make_teams(ideathon, "Rocket", "Comet"), make_round(ideathon, "Final", ("Idea", 10), ("Pitch", 20))
    mine, = give(judge, round_, rocket)
    theirs, = give(judge_at(ideathon, "Prof. Two"), round_, comet)
    client.force_login(judge.person)
    page = client.get(reverse("judge_teams", args=[ideathon.slug])).content.decode()
    assert "Rocket" in page and "Comet" not in page and "Room" not in page
    sheet_address = reverse("judge_sheet", args=[mine.pk])
    page = client.get(sheet_address).content.decode()
    assert "Idea" in page and "Pitch" in page and "Room" not in page and "rubric" not in page.lower()
    assert client.get(reverse("judge_sheet", args=[theirs.pk])).status_code in (403, 404)
    save_ratings(mine, {line: 4 for line in round_.criteria.all()}, "", submit=True)
    assert score_of(round_, rocket)["total"] == Decimal(24)


def test_the_teams_of_a_judge_stand_room_by_room(client, make_event, judge_at):
    """And where all of them sit in one room, the page says so once."""
    event = make_event(kind="hackathon")
    judge, round_, teams = judge_at(event), make_round(event), make_teams(event, "Rocket", "Comet", "Nova")
    first, second = (Room.objects.create(event=event, name=name) for name in ("L301", "L302"))
    move_to_room(teams[:1], first)
    move_to_room(teams[1:], second)
    give(judge, round_, *teams)
    client.force_login(judge.person)
    page = lambda: main_words(client.get(reverse("judge_teams", args=[event.slug])))  # noqa: E731
    said = page().partition("All your teams")[2]
    assert [name for name in re.findall("L301|L302|Rocket|Comet|Nova", said)] == ["L301", "Rocket", "L302", "Comet", "Nova"]
    assert "Your teams are in" not in page()
    move_to_room(teams, second)
    assert "Your teams are in L302" in page() and page().count("L302") == 1 and "L301" not in page()


def test_a_team_sees_its_marks_when_they_are_shown(client, ideathon, judge_at, make_person):
    student, (team,), round_ = make_person(full_name="Asha Rao"), make_teams(ideathon, "Rocket"), make_round(ideathon)
    TeamMember.objects.create(team=team, registration=register(event=ideathon, person=student)[0], is_leader=True)
    judge = judge_at(ideathon, "Prof. Secret")
    give_marks(*give(judge, round_, team))
    client.force_login(student)
    my_team = lambda: client.get(reverse("own_team", args=[ideathon.slug])).content.decode()  # noqa: E731
    page = my_team()
    assert "<title>My team" in page and "Room" not in page and "Mentor" not in page
    assert "The judges have marked your team." in page and "round-marks" not in page and "Prof. Secret" not in page
    show_marks(round_)
    page = my_team()
    assert "Idea 8 / 10 Together 8 / 10" in words(page) and "Prof. Secret" not in page


def test_a_judge_is_told_when_a_round_has_no_time_yet(client, ideathon, judge_at):
    judge, team = judge_at(ideathon), make_teams(ideathon, "Rocket")
    later = make_round(ideathon, "Final", opens_at=None, closes_at=None)
    over = make_round(ideathon, "First look", closes_at=timezone.now() - timedelta(minutes=1))
    sheets = give(judge, later, *team) + give(judge, over, *team)
    client.force_login(judge.person)
    teams = [words(client.get(f"{reverse('judge_teams', args=[ideathon.slug])}?round={round_.pk}").content.decode()) for round_ in (later, over)]
    assert "Final has no time yet. The organisers still have to open it." in teams[0] and "First look is closed." in teams[1]
    said = [client.get(reverse("judge_sheet", args=[sheet.pk])).content.decode() for sheet in sheets]
    assert "Final has no time yet." in said[0] and "First look is closed." in said[1]


def test_bands_show_once_an_admin_has_chosen_them(client, ideathon, judge_at):
    judge = judge_at(ideathon)
    client.force_login(judge.person)
    [sheet] = give(judge, make_round(ideathon), *make_teams(ideathon, "Rocket"))
    assert "marksheet-bands" not in client.get(reverse("judge_sheet", args=[sheet.pk])).content.decode()
    settings = rubric.settings_for(ideathon)
    settings.bands = [{"name": "Wow", "min": 50}, {"name": "Keep going", "min": 0}]
    settings.save()
    page = client.get(reverse("judge_sheet", args=[sheet.pk])).content.decode()
    assert "marksheet-bands" in page and "Wow" in page


# --- The marks, and who goes on -------------------------------------------------------------------------


@pytest.fixture
def two_rounds(ideathon, judge_at):
    """A first round that two judges marked, and a final without a time: Lotus 9, Rocket 7, Comet 7, and Nova without marks."""
    asha, ravi = judge_at(ideathon, "Prof. Asha"), judge_at(ideathon, "Prof. Ravi")
    first = make_round(ideathon, "First look")
    make_round(ideathon, "Final", opens_at=None, closes_at=None)
    lotus, rocket, comet, nova = make_teams(ideathon, "Lotus", "Rocket", "Comet", "Nova")
    for judge, stars in ((asha, (4, 3, 3)), (ravi, (5, 4, 4))):
        for sheet, given in zip(give(judge, first, lotus, rocket, comet), stars):
            give_marks(sheet, given)
    give(ravi, first, nova)
    return ideathon


def order(client, event, **query) -> list[tuple]:
    """[(place, team, marks)], as the marks page has them."""
    rows = client.get(address("marks", event), query).context["rows"]
    return [(row.place, row.team.name, row.score and int(row.score["total"])) for row in rows]


def test_the_marks_have_the_best_team_first(client, two_rounds, boss):
    assert order(client, two_rounds) == [(1, "Lotus", 9), (2, "Comet", 7), (2, "Rocket", 7), (0, "Nova", None)]
    page = page_of(client, "marks", two_rounds)
    said = words(page)
    assert "1 mark sheet of First look is not in yet, so the order can still change." in said and "Still missing: Prof. Ravi" in said
    assert "Marks Prof. Asha Prof. Ravi Idea / 10 8 10 Together 8 10" in said  # what each judge gave
    assert "Choose who goes on to Final" in said and not {"rubric", "criterion", "faculty"} & set(said.lower().split())
    assert order(client, two_rounds, round=two_rounds.rounds.last().pk) == [(0, name, None) for name in ("Comet", "Lotus", "Nova", "Rocket")]


def test_the_marks_show_what_else_a_mark_sheet_asked(client, two_rounds, boss):
    """Only where a judge filled it in, and next to what each of them gave."""
    assert not {"Red flags", "Recommended", "Let them go on anyway"} & set(re.findall(r'<th scope="row">([^<]+)</th>', page_of(client, "marks", two_rounds)))
    Assignment.objects.filter(team__name="Lotus", faculty__person__full_name="Prof. Ravi").update(
        red_flags=["No tests", "Copied"], recommendation="Go on", advance_anyway=True, self_score=Decimal("7.50"))
    said = words(page_of(client, "marks", two_rounds))
    assert "Red flags – No tests, Copied The team's own score – 7.5 Recommended – Go on Let them go on anyway – Yes" in said
    assert said.count("Red flags") == 1


def test_marks_that_are_not_handed_in_dont_count(client, two_rounds, boss):
    give_marks(Assignment.objects.get(team__name="Nova"), 5, submit=False)
    assert order(client, two_rounds)[-1] == (0, "Nova", None)
    assert "Together 10 missing" in words(page_of(client, "marks", two_rounds))


def test_the_marks_page_before_there_are_any(client, ideathon, boss):
    assert "This event has no round yet" in page_of(client, "marks", ideathon)
    make_round(ideathon)
    assert "There is no team in Final." in page_of(client, "marks", ideathon)


def test_an_admin_chooses_who_goes_on(client, two_rounds, boss, make_person):
    first, final = two_rounds.rounds.all()
    people = {}
    for team in two_rounds.teams.all():
        people[team.name] = make_person()
        TeamMember.objects.create(team=team, registration=register(event=two_rounds, person=people[team.name])[0], is_leader=True)
    share_out([final], 1)
    page = client.get(address("who_goes_on", two_rounds, first.pk))
    assert [row.ticked for row in page.context["rows"]] == [False] * 4  # nobody goes on by themselves
    assert "Tick the teams that go on first." in client.post(address("who_goes_on", two_rounds, first.pk)).content.decode()
    assert not first.outcomes.exists()

    going_on = [team.pk for team in two_rounds.teams.filter(name__in=("Lotus", "Comet"))]
    answer = client.post(address("who_goes_on", two_rounds, first.pk), {"advance": going_on}, follow=True)
    said = words(answer.content.decode())
    assert "2 of 4 teams go on to Final." in said and "Every team has a judge in Final." in said  # that is what comes next
    said = words(page_of(client, "rounds", two_rounds))
    assert "2 of 4 teams go on." in said and "Change who goes on" in said
    assert set(first.outcomes.filter(advanced=True).values_list("team", flat=True)) == set(going_on)
    # From here on the final is only about these two teams.
    assert [name for _, name, _ in order(client, two_rounds, round=final.pk)] == ["Comet", "Lotus"]
    assert "2 teams go on" not in words(client.get(address("judges", two_rounds), {"round": final.pk}).content.decode())
    shown = client.get(address("judges", two_rounds), {"round": final.pk}).context["groups"]
    assert {sheet.team.name for _, rows in shown for row in rows for sheet in row.sheets} == {"Lotus", "Comet"}
    row = next(one for one in client.get(address("rounds", two_rounds)).context["rounds"] if one == final)
    assert (row.sheets, row.handed_in) == (2, 0)

    mine = {}
    for name, person in people.items():
        client.force_login(person)
        mine[name] = words(client.get(reverse("own_team", args=[two_rounds.slug])).content.decode())
    assert "Your team goes on to Final." in mine["Lotus"] and "Final Time to be announced" in mine["Lotus"]
    assert "Your team doesn't go on." in mine["Rocket"] and "Final" not in mine["Rocket"]


def test_a_team_reads_the_answer_first_until_the_next_round_is_over(client, two_rounds, admin_user, make_person):
    """And so does its mentor, who sees no marks."""
    first, final = two_rounds.rounds.all()
    lotus, nova = (two_rounds.teams.get(name=name) for name in ("Lotus", "Nova"))
    asha, ravi, mentor = make_person(full_name="Asha"), make_person(full_name="Ravi"), make_person(full_name="Dr. Meena")
    for team, person in ((lotus, asha), (nova, ravi)):
        TeamMember.objects.create(team=team, registration=register(event=two_rounds, person=person)[0], is_leader=True)
        set_mentor(team, mentor)

    def said(person, name="own_team") -> str:
        client.force_login(person)
        return main_words(client.get(reverse(name, args=[] if name == "my_events" else [two_rounds.slug])))

    assert "goes on" not in said(asha) + said(asha, "my_events") + said(mentor, "mentor_teams").lower()
    rubric.decide(first, [lotus, nova], [lotus], by=admin_user)
    page = said(asha)
    assert page.index("Your team goes on to Final Time to be announced") < page.index("Rounds First look")
    assert "Your team goes on to Final" in said(asha, "my_events")
    page = said(ravi)
    assert page.index("Your team doesn't go on First look was its last round.") < page.index("Rounds First look") and "Your team doesn't go on" in said(ravi, "my_events")
    page = said(mentor, "mentor_teams")
    assert "Lotus Goes on to Final" in page and "Nova Doesn't go on" in page
    final.opens_at, final.closes_at = timezone.now() - timedelta(hours=1), timezone.now()
    final.save()
    assert "goes on to Final" not in said(asha, "my_events") and "Goes on" not in said(mentor, "mentor_teams")
    assert said(asha).count("Your team goes on to Final") == 1  # with the round, where it stays


def test_a_team_that_is_out_stays_out_of_every_later_round(two_rounds, admin_user):
    """Also before anybody has decided who goes on to the last one."""
    first, final = two_rounds.rounds.all()
    last = make_round(two_rounds, "Last of all", opens_at=None, closes_at=None)
    rocket = two_rounds.teams.get(name="Rocket")
    assert rubric.eligible_teams(last).count() == 4
    rubric.decide(first, two_rounds.teams.all(), [rocket], by=admin_user)
    assert [*rubric.eligible_teams(final)] == [*rubric.eligible_teams(last)] == [rocket]


def test_a_round_with_a_rule_has_the_teams_that_meet_it_ticked(client, two_rounds, boss):
    first = two_rounds.rounds.first()
    first.min_total = 8
    first.save()
    rows = client.get(address("who_goes_on", two_rounds, first.pk)).context["rows"]
    assert [(row.team.name, row.ticked) for row in rows] == [("Lotus", True), ("Comet", False), ("Rocket", False), ("Nova", False)]


def test_who_goes_on_is_for_admins_and_needs_a_next_round(client, two_rounds, boss, organiser, make_event):
    first, final = two_rounds.rounds.all()
    assert client.get(address("who_goes_on", two_rounds, final.pk)).status_code == 404  # nothing comes after it
    settings = rubric.settings_for(two_rounds)
    settings.eliminate_teams = False
    settings.save()
    assert client.get(address("who_goes_on", two_rounds, first.pk)).status_code == 404  # every team is in every round
    client.force_login(organiser)
    assert client.get(address("who_goes_on", two_rounds, first.pk)).status_code == 403


def test_what_goes_for_all_the_mark_sheets(client, ideathon, make_event, boss, judge_at):
    page = page_of(client, "mark_sheets", ideathon)
    assert "A note for the judges" in page and "Only some teams go on" in page and 'name="bands"' not in page
    answer = client.post(address("mark_sheets", ideathon), {"guidance": "Be kind."})
    assert answer["Location"] == address("rounds", ideathon)
    settings = rubric.settings_for(ideathon)
    settings.refresh_from_db()
    assert (settings.guidance, settings.eliminate_teams) == ("Be kind.", False)
    everything = reverse("rubric_settings", args=[ideathon.slug])
    assert f'href="{everything}"' in page and "Names for good and bad marks" in client.get(everything).content.decode()
    answer = client.post(everything, {"bands": "Good 60\nWeak 0", "red_flags": "Copied from somewhere"})
    assert answer["Location"] == address("mark_sheets", ideathon)
    settings.refresh_from_db()
    assert (settings.red_flags, settings.guidance) == (["Copied from somewhere"], "Be kind.")
    one_round = make_event(kind="pitching", blocks=["teams", "names", "judges"])
    assert "Only some teams go on" not in page_of(client, "mark_sheets", one_round)


def test_an_event_without_judges_has_no_such_pages(client, make_event, boss):
    event = make_event(kind="session", title="Git in two hours")
    for name in ("rounds", "round_add", "judges", "marks", "mark_sheets"):
        assert client.get(address(name, event)).status_code == 404, name


