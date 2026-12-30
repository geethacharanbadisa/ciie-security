# ruff: noqa: F811  (fixtures imported from test_hackathon)
"""The mark sheets of an event as one file: download what is here, write other questions and options into it, or let an AI do that, and bring
it in. All of it comes in, or nothing.

tests/rubric_sample.json is such a file as this website made them until 2026, with other names for the same things. Its texts are made up.
"""

import json
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from access.services import change_job, give_job
from judging import rubric, rubric_changes, rubric_file
from judging.models import DEFAULT_BANDS, Round, Score
from judging.services import unlock_sheet
from ops.json_files import FileError
from tests.marking import give, give_marks, give_room, make_round, make_teams, typed_marks
from tests.reading import words
from tests.test_hackathon import hack, make_faculty, setup  # noqa: F401

SAMPLE = Path(__file__).with_name("rubric_sample.json")
STARS = ["Not at all", "A little", "Half of it", "Most of it", "All of it"]


def sample() -> dict:
    return json.loads(SAMPLE.read_text())


def one_round(*questions, **parts) -> dict:
    return {"rounds": [{"name": "Final", "questions": list(questions), **parts}]}


def bring_in(event, what) -> rubric_changes.Plan:
    return rubric_changes.bring_in(event, rubric_file.parse(json.dumps(what)))


def why_not(event, what) -> str:
    with pytest.raises(FileError) as caught:
        bring_in(event, what)
    return " ".join(caught.value.problems)


@pytest.fixture
def ideathon(make_event):
    return make_event(kind="ideathon", title="Idea Sprint")


def lines_of(round_) -> list[tuple]:
    return list(round_.criteria.values_list("label", "max_marks"))


def send(client, event, action="look", **how):
    return client.post(reverse("rubric_import", args=[event.slug]), {"action": action, **how})


# --- On the page ----------------------------------------------------------------------------------------


def test_get_the_sample_write_into_it_look_and_bring_it_in(client, ideathon, admin_user):
    event = ideathon
    client.force_login(admin_user)
    page = client.get(reverse("rubric_import", args=[event.slug])).content.decode()
    download = reverse("rubric_download", args=[event.slug])
    assert download in page and "the questions that judges usually answer" in page
    answer = client.get(download)
    assert answer["Content-Disposition"] == f'attachment; filename="{event.slug}-mark-sheets.json"'
    file = json.loads(answer.content)
    first, final = file["rounds"]
    assert first["questions"][0] == {
        "question": "The problem", "what_it_means": "Is it a real problem, and do they know who has it?", "marks": 10,
        "options": ["They can't say what the problem is", "It isn't clear who has this problem", "A real problem, but they guess who has it",
                    "A real problem, and they know who has it", "They talked to people who have it, and can show it"]}
    assert "What 1, 2, 3, 4 and 5 stars stand for" in file["how_to_fill_this_in"]["options"]

    first["questions"] = [{"question": "Does it work?", "marks": 20, "options": STARS}, {"question": "Is it new?", "marks": 5}]
    answer = send(client, event, file=SimpleUploadedFile("mine.json", json.dumps(file).encode()))
    page = words(answer.content.decode())
    assert "This is what the file changes. Nothing has changed yet." in page and "First look A new round · 25 marks" in page
    assert "Does it work? 20 1 Not at all 2 A little 3 Half of it 4 Most of it 5 All of it Is it new? 5" in page and not event.rounds.exists()

    answer = send(client, event, "bring-in", text=answer.context["text"])
    assert answer["Location"] == reverse("event_rounds", args=[event.slug])
    first, final = event.rounds.all()
    assert lines_of(first) == [("Does it work?", 20), ("Is it new?", 5)] and first.total_marks == 25 and final.criteria.count() == 5
    assert [line.options for line in first.criteria.all()] == [STARS, []]
    assert (first.opens_at, final.opens_at) == (event.starts_at, None)  # the first round begins with the event, as if they had set it up by hand


def test_what_was_pasted_stays_on_the_page_until_it_works(client, hack, admin_user):
    client.force_login(admin_user)
    answer = send(client, hack, text='{"rounds": [{"name": "Round 1" "questions": []}]}')
    page = answer.content.decode()
    assert "This doesn&#x27;t work yet:" in page or "This doesn't work yet:" in page
    assert "a comma is missing there" in page and answer.context["text"] in page.replace("&quot;", '"')
    assert "a comma is missing there" in answer.context["for_an_ai"]  # whoever copies the words again tells the AI too
    assert "Choose the file first" in send(client, hack).content.decode()


def test_the_words_for_an_ai_hold_an_example_that_works(hack, make_event):
    said = rubric_file.words_for_an_ai(hack)
    assert 'My event has these rounds: Round 1 and Round 2.' in said and "The website said this" not in said
    example = said.partition("before the colons:")[2].partition("How to do it:")[0]
    [round_] = rubric_file.parse(example)["rounds"]
    assert round_["name"] == "Round 1" and [len(line["options"]) for line in round_["questions"]] == [5, 5]
    session = make_event(title="Quiz", blocks=["names", "teams", "judges"])
    assert 'My event has one round, with the name "Judging".' in rubric_file.words_for_an_ai(session)


def test_organisers_who_change_the_rounds_bring_in_files_too(client, setup, organiser, make_person):
    event, (job, _) = setup["event"], give_job(setup["event"], organiser, "organiser")
    client.force_login(organiser)
    page = client.get(reverse("event_rounds", args=[event.slug])).content.decode()
    assert reverse("rubric_import", args=[event.slug]) in page
    for name in ("rubric_import", "rubric_download", "rubric_settings", "event_mark_sheets"):
        assert client.get(reverse(name, args=[event.slug])).status_code == 200
    change_job(job, switches={"edit_rounds": False})
    volunteer = make_person(full_name="Vol Example")
    give_job(event, volunteer, "volunteer")
    for person in (organiser, volunteer):
        client.force_login(person)
        assert reverse("rubric_import", args=[event.slug]) not in client.get(reverse("event_home", args=[event.slug])).content.decode()
        for name in ("rubric_import", "rubric_download"):
            assert client.get(reverse(name, args=[event.slug])).status_code == 403
        assert send(client, event, "bring-in", text=SAMPLE.read_text()).status_code == 403


# --- What a file can look like -----------------------------------------------------------------------------


def test_a_file_from_before_brings_in_everything(client, hack, admin_user):
    client.force_login(admin_user)
    times = [(round_.opens_at, round_.closes_at) for round_ in hack.rounds.all()]
    page = words(send(client, hack, text=SAMPLE.read_text()).content.decode())
    assert "Sample round one Takes the place of Round 1 · 100 marks · Counts 20 of 100" in page and "Sample round three A new round" in page
    assert "To go on: 50 marks, and at least Fair at Sample criterion A" in page and "Bright from 80% (Sample meaning for the top band)" in page
    send(client, hack, "bring-in", text=SAMPLE.read_text())
    one, two, three = hack.rounds.prefetch_related("criteria")
    assert [round_.name for round_ in (one, two, three)] == ["Sample round one", "Sample round two", "Sample round three"]
    assert [(round_.opens_at, round_.closes_at) for round_ in (one, two)] == times and (three.opens_at, three.position) == (None, 3)
    assert [(line.label, line.max_marks, line.tag, line.strong_text) for line in one.criteria.all()] == [
        ("Sample criterion A", 60, "S1", "Sample strong A"), ("Sample criterion B", 40, "", "Sample strong B")]
    assert (one.key_criterion.label, one.key_min_band, one.min_total, one.allow_override) == ("Sample criterion A", "Fair", 50, False)
    assert (two.key_criterion, two.min_total, two.allow_override) == (None, 60, True) and three.min_total is None
    assert [round_.weight for round_ in (one, two, three)] == [Decimal("0.20"), Decimal("0.30"), Decimal("0.50")]
    assert one.comment_prompts == ["Sample prompt: a good point", "Sample prompt: a next step"] and one.focus == "Sample focus one"
    settings = rubric.settings_for(hack)
    assert settings.guidance.startswith("Sample guidance") and settings.self_score_max == 20 and settings.all_rounds_count
    assert settings.red_flags == ["Sample flag one.", "Sample flag two."] and settings.recommendations == ["Sample: keep going", "Sample: try again"]
    assert [band["name"] for band in rubric.bands(hack)] == ["Bright", "Fair", "Dim"] and rubric.band_for(hack, 45, 60) == "Fair"


def test_the_download_brings_the_same_to_another_event(hack, make_event):
    bring_in(hack, sample())
    line = hack.rounds.first().criteria.first()
    line.options, line.description = ["", "A little", "", "", "All of it"], "Two\r\nlines"
    line.save()
    file = rubric_file.for_download(hack)
    assert not rubric_changes.plan(hack, rubric_file.parse(json.dumps(file))).changes  # here everything is as in the file
    other = make_event(title="Second Hack", kind="hackathon")
    bring_in(other, file)
    assert rubric_file.for_download(other) == file and file["rounds"][0]["questions"][0]["tag"] == "S1"


def test_the_sample_only_has_what_the_event_needs(hack, make_event):
    """At a hackathon every team is in every round. At an ideathon only some go on, and the last round decides."""
    here, usual = (rubric_file.for_download(event) for event in (hack, make_event(title="Hack Two", kind="hackathon")))
    assert [line["question"] for line in here["rounds"][0]["questions"]] == ["Idea", "Demo"] and "counts_percent" not in here["rounds"][0]
    assert [round_["counts_percent"] for round_ in usual["rounds"]] == [25, 35, 40] and "to_go_on" not in usual["rounds"][0]
    ideas = rubric_file.for_download(make_event(title="Ideas", kind="ideathon"))
    assert [round_["name"] for round_ in ideas["rounds"]] == ["First look", "Final"]
    assert "to_go_on" in ideas["rounds"][0] and not {"counts_percent", "tag"} & {*ideas["rounds"][0], *ideas["how_to_fill_this_in"]}


@pytest.mark.parametrize("what", [
    [{"question": "Is it new?", "options": STARS}, {"question": "Does it work?", "marks": 20}],
    {"questions": [{"name": "Is it new?", "choices": dict(enumerate(STARS, start=1))}, {"criterion": "Does it work?", "max_marks": "20 marks"}]},
    {"rounds": {"Final": {"questions": {"Is it new?": STARS, "Does it work?": {"points": 20}}}}},
    [{"round": "Final", "criteria": [{"label": "Is it new?", "options": [{"stars": n, "means": text} for n, text in enumerate(STARS, start=1)]},
                                     {"title": "Does it work?", "max": 20, "options": None}]}],
    {"rounds": {"name": "Final", "questions": [{"question": "Is it new?", "options": {text: n for n, text in enumerate(STARS, start=1)}},
                                               {"question": "Does it work?", "marks": 20}]}},
])
def test_a_file_can_be_written_in_more_than_one_way(make_event, what):
    event = make_event(kind="ideathon", title="Idea Sprint")
    round_ = make_round(event, "Final", ("Old", 5))
    bring_in(event, what)
    assert lines_of(round_) == [("Is it new?", 10), ("Does it work?", 20)] and round_.criteria.first().options == STARS


@pytest.mark.parametrize("options, stars", [
    (["No", "Yes"], ["No", "", "", "", "Yes"]), (["No", "Partly", "Yes"], ["No", "", "Partly", "", "Yes"]),
    (["No", "Hardly", "Mostly", "Yes"], ["No", "Hardly", "", "Mostly", "Yes"]), ({"1 star": "No", "4 stars": "Yes"}, ["No", "", "", "Yes", ""]),
    (["", "", ""], []), ([], []), (None, []),
])
def test_fewer_options_are_spread_over_the_stars(make_event, options, stars):
    event = make_event(kind="ideathon", title="Idea Sprint")
    bring_in(event, one_round({"question": "Is it new?", "options": options}))
    assert event.rounds.get().criteria.get().options == stars


@pytest.mark.parametrize("what, says", [
    ({"event": "Hack"}, 'There are no "rounds" with "questions" in it.'),
    (one_round(), "Final: it has no questions."),
    (one_round({"marks": 10}), 'Round 1 (Final), question 1: there is no question in it.'),
    (one_round({"question": "Is it new?", "marks": "many"}), "question 1 (Is it new?), marks: it should be a number from 0.5 to 1000."),
    (one_round("Is it new?", "is it new?"), 'two questions have the name "is it new?"'),
    (one_round({"question": "Is it new?", "options": ["Yes"]}), "one alone is no choice"),
    (one_round({"question": "Is it new?", "options": [*STARS, "More"]}), "options: there are 6, and 5 is the most."),
    (one_round({"question": "Is it new?", "options": [{"text": "No", "marks": 0}, {"text": "Yes", "marks": 5}]}), "can't have marks of their own"),
    (one_round({"question": "Is it new?", "marks": 45}, total=50), "the questions are worth 45 marks together, but the file says 50."),
    (one_round("Is it new?", to_go_on={"marks": 60}), "a team needs 60 marks, but the questions are worth 10 together"),
    (one_round("Is it new?", to_go_on={"question": "Other", "at_least": "Strong"}), '"Other" is none of its questions.'),
    (one_round("Is it new?", to_go_on={"question": "Is it new?", "at_least": "Shiny"}), '"Shiny" is none of the names_for_marks.'),
    (one_round("Is it new?", to_go_on={"question": "Is it new?"}), "question and at_least only mean something together."),
    ({"rounds": [], "names_for_marks": [{"name": "Good", "from_percent": 50}, {"name": "Bad", "from_percent": 0, "to_percent": 60}]}, "for the same marks"),
    ({"rounds": [], "names_for_marks": [{"name": "Good"}]}, "it needs a name and from_percent."),
    ({"rounds": [], "own_marks_out_of": "lots"}, "own_marks_out_of: it should be a number from 1 to 1000."),
])
def test_what_does_not_work_says_so_and_changes_nothing(make_event, what, says):
    event = make_event(kind="ideathon", title="Idea Sprint")
    assert says in why_not(event, what) and not event.rounds.exists()


def test_names_that_nobody_knows_are_told_and_left_out(client, hack, admin_user):
    client.force_login(admin_user)
    page = send(client, hack, text=json.dumps(one_round({"question": "Is it new?", "difficulty": 3}))).content.decode()
    assert "The website doesn&#x27;t know &quot;difficulty&quot;, so what stands there is left out." in page and "Bring it in" in page


# --- What it does to what is here ------------------------------------------------------------------------------


def test_what_a_file_leaves_out_stays(hack):
    settings = rubric.settings_for(hack)
    settings.guidance, settings.red_flags = "Be kind.", ["No user tested"]
    settings.save()
    first, second = hack.rounds.all()
    first.criteria.filter(label="Idea").update(description="Is it new?", options=STARS)
    first.focus, first.comment_prompts = "The idea", ["What is good?"]
    first.save()
    idea = first.criteria.get(label="Idea")
    found = bring_in(hack, {"rounds": [{"name": "round 1", "questions": [{"question": "idea", "marks": 30}, "Team"]}], "red_flags": []})
    first.refresh_from_db()
    # The question kept what the file doesn't speak of, and with it its place in the history. Another one came, and one went.
    idea.refresh_from_db()
    assert lines_of(first) == [("idea", 30), ("Team", 10)] and (idea.description, idea.options, idea.max_marks) == ("Is it new?", STARS, 30)
    assert (first.name, first.focus, first.comment_prompts, first.total_marks) == ("round 1", "The idea", ["What is good?"], 40)
    assert (rubric.settings_for(hack).guidance, rubric.settings_for(hack).red_flags) == ("Be kind.", [])
    assert lines_of(second) == [("Pitch", 5)] and found.warnings == ["Round 2 is not in the file, and stays as it is."]


def test_a_round_takes_the_place_of_the_one_with_its_name(make_event):
    event = make_event(kind="ideathon", title="Idea Sprint")
    first, second = make_round(event, "First look", ("A", 1)), make_round(event, "Second look", ("B", 1))
    bring_in(event, {"rounds": [{"name": "Second look", "questions": ["C"]}, {"name": "Final", "questions": ["D"]}]})
    assert lines_of(first) == [("A", 1)] and lines_of(second) == [("C", 10)] and [round_.name for round_ in event.rounds.all()][2:] == ["Final"]
    # In a file with all the rounds, one that has another name now is known by how far down the list it stands.
    bring_in(event, {"rounds": [{"name": "Ideas", "questions": ["A"]}, {"name": "Second look"}, {"name": "Final"}]})
    assert [round_.name for round_ in event.rounds.all()] == ["Ideas", "Second look", "Final"] and lines_of(second) == [("C", 10)]
    assert "it doesn't say for which round" in why_not(event, [{"question": "Is it new?"}])


def test_an_event_with_one_round_gets_no_second(make_event):
    event = make_event(title="Quiz", blocks=["names", "teams", "judges"])
    assert "This event has only one round." in why_not(event, {"rounds": [{"questions": ["A"]}, {"questions": ["B"]}]})
    bring_in(event, ["Is it new?"])
    bring_in(event, one_round("Does it work?"))
    assert [(round_.name, lines_of(round_)) for round_ in event.rounds.all()] == [("Final", [("Does it work?", 10)])]


def test_what_a_team_needs_to_go_on_goes_with_its_question(make_event):
    event = make_event(kind="ideathon", title="Idea Sprint")
    rule = {"marks": 5, "question": "is it new?", "at_least": "strong", "a_judge_may_ask": True}
    bring_in(event, one_round("Is it new?", "Does it work?", to_go_on=rule))
    round_ = event.rounds.get()
    assert (round_.key_criterion.label, round_.key_min_band, round_.min_total, round_.allow_override) == ("Is it new?", "Strong", 5, True)
    bring_in(event, one_round("Does it work?"))
    round_.refresh_from_db()
    assert (round_.key_criterion, round_.key_min_band, round_.min_total) == (None, "", 5)


def test_how_much_the_rounds_count(hack):
    def counts(*numbers):
        return {"rounds": [{"name": f"Round {n}", "counts_percent": number} for n, number in enumerate(numbers, start=1)]}

    def weights():
        return [round_.weight for round_ in hack.rounds.all()]

    assert "Together the rounds have to count 100 (counts_percent). With this file they count 90." in why_not(hack, counts(40, 50))
    assert "Round 2 has no number." in why_not(hack, counts(40)) and weights() == [None, None]
    bring_in(hack, counts(40, 60))
    assert weights() == [Decimal("0.40"), Decimal("0.60")]
    assert "With this file they count 110." in why_not(hack, counts(50))  # the other one stays, and counts
    bring_in(hack, counts(0.3, 0.7))
    assert weights() == [Decimal("0.30"), Decimal("0.70")]
    assert "Round 3 has no number." in why_not(hack, {"rounds": [{"name": "Round 3", "questions": ["A"]}]})
    hack.rounds.create(name="Round 3", position=3)
    bring_in(hack, counts(33.33, 33.33, 33.33))  # the same for all of them
    assert weights() == [None, None, None]
    assert "there are 2 numbers for 1 round" in why_not(hack, {"rounds": [{"questions": ["A"]}], "round_weights": [0.5, 0.5]})


def test_the_names_for_marks_that_every_event_has_stay_unseen(hack):
    """The judges only see them once somebody has chosen them, and bringing back the ones in the sample is no choice."""
    bring_in(hack, rubric_file.for_download(hack))
    assert rubric.settings_for(hack).bands == DEFAULT_BANDS and not rubric.names_bands(hack)
    bring_in(hack, {"rounds": [], "names_for_marks": {"Great": 50, "Not yet": 0}})
    assert rubric.names_bands(hack) and [band["name"] for band in rubric.bands(hack)] == ["Great", "Not yet"]
    bring_in(hack, {"rounds": [], "names_for_marks": []})
    assert not rubric.names_bands(hack)


# --- Once there are marks -------------------------------------------------------------------------------------------


def test_a_round_with_marks_stays_and_then_nothing_comes_in(client, setup, admin_user):
    event, (round1, round2), judge = setup["event"], setup["rounds"], setup["faculty"][0]
    give_room(round1, judge, setup["rooms"][0])
    idea, demo = round1.criteria.all()
    typed_marks(judge.assignments.first(), {idea: 5, demo: 10}, "", False)
    client.force_login(admin_user)
    for action in ("look", "bring-in"):
        page = send(client, event, action, text=SAMPLE.read_text()).content.decode()
        assert "There are marks in Round 1 already, so its mark sheet has to stay." in page and "Bring it in</button>" not in page
    round2.refresh_from_db()
    assert round2.name == "Round 2" and lines_of(round2) == [("Pitch", 5)] and not rubric.settings_for(event).guidance and event.rounds.count() == 2
    # A file with everything as it is comes in, also with another name for that round, and so does one that leaves the round out.
    file = rubric_file.for_download(event)
    file["rounds"][0]["name"], file["rounds"][1]["questions"] = "Ideas", ["Pitch", "Slides"]
    bring_in(event, file)
    assert [round_.name for round_ in event.rounds.all()] == ["Ideas", "Round 2"] and round2.criteria.count() == 2
    bring_in(event, {"rounds": [{"name": "Round 2", "questions": ["Pitch"]}]})
    assert round2.criteria.count() == 1 and Score.objects.count() == 2


def test_an_unlocked_round_can_change_but_keeps_every_question_with_marks(ideathon, judge_at):
    round_ = make_round(ideathon, "Final", ("Idea", 10), ("Team", 10))
    [sheet] = give(judge_at(ideathon), round_, *make_teams(ideathon, "Rocket"))
    give_marks(sheet, 4)
    unlock_sheet(round_)
    assert 'the judges gave marks for "Team" already, so it has to stay.' in why_not(ideathon, one_round("Idea"))
    bring_in(ideathon, one_round({"question": "Idea", "marks": 20, "options": STARS}, "Team", "Pitch"))
    assert lines_of(round_) == [("Idea", 20), ("Team", 10), ("Pitch", 10)] and round_.criteria.first().options == STARS
    assert [score.marks for score in sheet.scores.order_by("criterion__position")] == [16, 8]  # still 4 stars of 5


# --- The judge ------------------------------------------------------------------------------------------------------------


def test_the_judge_sees_what_each_star_stands_for_and_taps_it(client, ideathon, judge_at):
    judge, round_ = judge_at(ideathon), make_round(ideathon, "Final", ("Idea", 10), ("Team", 10))
    [sheet] = give(judge, round_, *make_teams(ideathon, "Rocket"))
    client.force_login(judge.person)
    page_url = reverse("judge_sheet", args=[sheet.pk])
    assert "data-words" not in client.get(page_url).content.decode()  # nothing to fold away
    round_.criteria.filter(label="Idea").update(options=["Not at all", "", "Half of it", "", "All of it"])
    page = client.get(page_url).content.decode()
    idea = round_.criteria.get(label="Idea")
    assert "data-words" in page and page.count('class="star-options"') == 1 and page.count("data-star=") == 3
    assert f'for="id_c_{idea.pk}_3" data-star="3"' in page and f'id="id_c_{idea.pk}_3"' in page and "Half of it" in page


def test_guidance_and_band_meanings_show_on_the_mark_sheet(client, setup):
    event, judge = setup["event"], setup["faculty"][0]
    bring_in(event, sample())
    give_room(event.rounds.first(), judge, setup["rooms"][0])
    client.force_login(judge.person)
    page = client.get(reverse("judge_sheet", args=[judge.assignments.first().pk])).content.decode()
    assert 'data-testid="marksheet-guidance"' in page and "Sample guidance for judges" in page
    assert "Sample meaning for the top band" in page
    assert "/ 60<" in page  # max marks shown plainly, not as 6E+1


def test_rubric_settings_form_keeps_meanings_and_allows_no_self_score(client, hack, admin_user):
    bring_in(hack, sample())
    before = rubric.band_rows(hack)
    client.force_login(admin_user)
    data = {"bands": "Bright 80\nFair 50\nDim 0", "red_flags": "", "self_score_max": "", "recommendations": ""}
    assert client.post(reverse("rubric_settings", args=[hack.slug]), data).status_code == 302
    rubric.look_again()
    assert rubric.settings_for(hack).self_score_max is None and rubric.band_rows(hack) == before


def test_rounds_can_be_copied_with_their_options(hack, make_event):
    hack.rounds.first().criteria.filter(label="Idea").update(options=STARS)
    other = make_event(title="Second Hack", kind="hackathon")
    rubric.copy_rubric(hack, other)
    assert Round.objects.get(event=other, position=1).criteria.first().options == STARS
