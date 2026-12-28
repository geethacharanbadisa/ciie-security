# ruff: noqa: F811  (fixtures imported from test_hackathon)
from datetime import datetime
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from access.services import give_job
from home.exports import build_export
from judging import rubric
from judging.models import Assignment, Criterion, Round, RoundOutcome, RubricSettings, Score
from tests.excel import rows_of
from tests.marking import give_room, make_round, score_of, typed_marks
from tests.reading import words
from tests.test_hackathon import hack, setup  # noqa: F401


def change_settings(event, **to):
    """What goes for all the mark sheets of an event. Until somebody says otherwise, every team of a hackathon is in every round."""
    rubric.settings_for(event)  # makes them
    RubricSettings.objects.filter(event=event).update(**to)
    rubric.look_again()


def ask_in_words(event, *questions):
    """The judges answer these in words, in every round."""
    event.rounds.update(comment_prompts=list(questions))


def submit(assignment, marks, **extras):
    typed_marks(assignment, marks, "", True, extras or None)


# --- Builder ---------------------------------------------------------------------------------------


def test_a_mark_sheet_says_what_is_strong_and_asks_for_words(client, hack, admin_user):
    client.force_login(admin_user)
    client.post(reverse("event_round_add", args=[hack.slug]), {
        "name": "Round 3", "answers": "One strength\nOne test", "line-TOTAL_FORMS": "2", "line-INITIAL_FORMS": "0",
        "line-0-label": "Problem", "line-0-max_marks": "30", "line-0-strong_text": "Clear evidence", "line-0-weak_text": "No evidence",
        "line-1-label": "Evidence", "line-1-max_marks": "40"})
    round3 = hack.rounds.get(name="Round 3")
    problem = round3.criteria.get(label="Problem")
    assert (problem.strong_text, problem.weak_text) == ("Clear evidence", "No evidence")
    assert round3.comment_prompts == ["One strength", "One test"] and round3.total_marks == round3.out_of == 70  # nobody types that


def test_a_round_can_go_until_judges_have_teams_in_it(client, setup, admin_user):
    event, (first, second) = setup["event"], setup["rounds"]
    give_room(first, setup["faculty"][0], setup["rooms"][0])
    client.force_login(admin_user)
    refused = client.post(reverse("event_round_delete", args=[event.slug, first.pk]), follow=True)
    assert "The judges have teams in this round. Take those away first." in words(refused.content.decode())
    gone = client.post(reverse("event_round_delete", args=[event.slug, second.pk]), follow=True)
    assert "Round 2 is deleted." in words(gone.content.decode()) and list(event.rounds.all()) == [first]


def test_the_list_of_rounds_goes_by_the_clock_in_india(client, hack, admin_user):
    at = lambda hour: datetime(2027, 1, 30, hour, tzinfo=timezone.get_default_timezone())
    make_round(hack, "Afternoon", opens_at=at(15), closes_at=at(17))
    client.force_login(admin_user)
    page = client.get(reverse("event_rounds", args=[hack.slug])).content.decode()
    assert "Sat 30 Jan, 3:00 PM – 5:00 PM" in page


def test_default_bands_and_band_labels(hack):
    assert [b["name"] for b in rubric.bands(hack)] == ["Strong", "Adequate", "Weak", "Missing"]
    assert rubric.band_for(hack, Decimal("26"), Decimal("30")) == "Strong"  # 87%
    assert rubric.band_for(hack, 18, 30) == "Adequate"  # 60%
    assert rubric.band_for(hack, 10, 30) == "Weak"
    assert rubric.band_for(hack, 0, 30) == "Missing"
    assert rubric.band_for(hack, None, 30) == ""


def test_names_for_marks_and_how_much_each_round_counts(client, setup, admin_user):
    event = setup["event"]
    first, second = setup["rounds"]
    client.force_login(admin_user)
    client.post(reverse("rubric_settings", args=[event.slug]), {
        "bands": "Top 80\nLow 0", "red_flags": "Copied idea", "self_score_max": "50", "recommendations": "Pursue as a startup"})
    rubric.look_again()
    assert [band["name"] for band in rubric.bands(event)] == ["Top", "Low"] and rubric.settings_for(event).red_flags == ["Copied idea"]
    url, together = reverse("event_mark_sheets", args=[event.slug]), {"all_rounds_count": "True"}
    page = client.post(url, {**together, f"share_{first.pk}": "50", f"share_{second.pk}": "40"}).content.decode()
    assert "Together the rounds have to count 100. They count 90 now." in page
    client.post(url, {**together, f"share_{first.pk}": "40", f"share_{second.pk}": "60"})
    first.refresh_from_db()
    assert first.weight == Decimal("0.40") and list(rubric.shares(event.rounds.all()).values()) == [Decimal("0.40"), Decimal("0.60")]


@pytest.mark.parametrize("may", [False, True])
def test_the_rounds_lead_to_the_settings_only_for_who_may_open_them(client, hack, make_person, may):
    person, settings_page = make_person(), reverse("event_mark_sheets", args=[hack.slug])
    give_job(hack, person, "organiser", switches={"edit_rounds": True, "manage_fields": may})
    client.force_login(person)
    page = client.get(reverse("event_rounds", args=[hack.slug])).content.decode()
    assert (settings_page in page) == (client.get(settings_page).status_code == 200) == may


def test_copy_rubric_from_another_hackathon(setup, make_event):
    source = setup["event"]
    settings_row = rubric.settings_for(source)
    settings_row.red_flags = ["No user tested"]
    settings_row.save()
    target = make_event(title="Second Hack", kind="hackathon")
    assert rubric.copy_rubric(source, target) == 2
    copied = Round.objects.get(event=target, position=1)
    assert list(copied.criteria.values_list("label", "max_marks")) == [("Idea", 10), ("Demo", 20)]
    assert rubric.settings_for(target).red_flags == ["No user tested"]


@pytest.mark.parametrize("unlocked", [False, True])
def test_copying_a_rubric_leaves_a_round_with_marks_alone(client, setup, make_event, admin_user, unlocked):
    event, round1, judge = setup["event"], setup["rounds"][0], setup["faculty"][0]
    give_room(round1, judge, setup["rooms"][0])
    idea, demo = round1.criteria.all()
    typed_marks(judge.assignments.first(), {idea: 5, demo: 9}, "", False)
    Round.objects.filter(pk=round1.pk).update(rubric_unlocked=unlocked)
    other = make_event(title="Second Hack", kind="hackathon")
    for position in (1, 2):
        Criterion.objects.create(round=Round.objects.create(event=other, name=f"New {position}", position=position), label="Courage", max_marks=7)

    client.force_login(admin_user)
    page = client.post(reverse("rubric_settings", args=[event.slug]), {"action": "copy", "source": other.pk}, follow=True)
    assert "The rounds and mark sheets are the same as at Second Hack now. 1 round here stayed the same, because there are marks." in words(page.content.decode())
    names = {r.position: (r.name, [c.label for c in r.criteria.all()]) for r in event.rounds.all()}
    assert names == {1: (round1.name, ["Idea", "Demo"]), 2: ("New 2", ["Courage"])}


# --- Marksheet -------------------------------------------------------------------------------------


def test_marksheet_checks_range_and_carries_prompts_flags_self_score(client, setup):
    event = setup["event"]
    a = setup["faculty"][0]
    round1 = setup["rounds"][0]
    change_settings(event, red_flags=["Copied idea", "No users met"], self_score_max=50, recommendations=["Pursue as a startup"])
    ask_in_words(event, "One strength to tell the team", "One thing the team must test next")
    give_room(round1, a, setup["rooms"][0])
    assignment = a.assignments.get(team__name="Alpha")
    idea, demo = round1.criteria.all()
    client.force_login(a.person)
    url = reverse("judge_sheet", args=[assignment.pk])
    page = client.get(url).content.decode()
    assert "One strength to tell the team" in page and "Copied idea" in page and "out of 50" in page
    assert "What do you recommend?" not in page  # only in the last round
    too_high = client.post(url, {f"c_{idea.pk}": "6", f"c_{demo.pk}": "5", "save": "1"})
    assert too_high.status_code == 200 and not Score.objects.filter(assignment=assignment).exists()
    client.post(url, {f"c_{idea.pk}": "5", f"c_{demo.pk}": "4", "comment_0": "Great problem", "comment_1": "Test pricing",
                      "red_flags": ["No users met"], "self_score": "40", "submit": "1"})
    assignment.refresh_from_db()
    assert assignment.is_submitted and assignment.total() == 26  # 5 stars of 10 + 4 stars of 20
    assert assignment.comments == {"One strength to tell the team": "Great problem", "One thing the team must test next": "Test pricing"}
    assert assignment.red_flags == ["No users met"] and assignment.self_score == 40
    assert rubric.band_for(event, 9, idea.max_marks) == "Strong"


def test_what_to_recommend_is_asked_in_the_last_round(client, setup):
    (first, last), judge = setup["rounds"], setup["faculty"][0]
    change_settings(setup["event"], recommendations=["Pursue as a startup", "Pivot to a new problem"])
    event_rounds = setup["event"].rounds
    event_rounds.update(opens_at=first.opens_at, closes_at=first.closes_at)
    client.force_login(judge.person)
    for round_, asked in ((first, False), (last, True)):
        give_room(round_, judge, setup["rooms"][0])
        page = client.get(reverse("judge_sheet", args=[judge.assignments.filter(round=round_).first().pk])).content.decode()
        assert ("What do you recommend?" in page) == ("Pivot to a new problem" in page) == asked


# --- Scores and advancement ------------------------------------------------------------------------


def test_team_score_averages_two_judges(setup):
    a, b, _ = setup["faculty"]
    round1 = setup["rounds"][0]
    idea, demo = round1.criteria.all()
    for f in (a, b):
        give_room(round1, f, setup["rooms"][0])
    submit(a.assignments.get(team__name="Alpha"), {idea: 8, demo: 12})
    submit(b.assignments.get(team__name="Alpha"), {idea: 6, demo: 16})
    score = score_of(round1, setup["teams"]["Alpha"])
    assert score["total"] == 21 and score["judges"] == 2
    assert score["criteria"] == {idea.pk: 7, demo.pk: 14}
    assert rubric.percent(round1, score["total"]) == 70


def test_advancement_rule_with_key_criterion_band_and_override(client, setup, admin_user):
    event = setup["event"]
    change_settings(event, eliminate_teams=True)
    a = setup["faculty"][0]
    round1, round2 = setup["rounds"]
    idea, demo = round1.criteria.all()
    round1.min_total, round1.key_criterion, round1.key_min_band, round1.allow_override = 15, idea, "Adequate", True
    round1.save()
    give_room(round1, a, setup["rooms"][0])
    alpha, beta = setup["teams"]["Alpha"], setup["teams"]["Beta"]
    submit(a.assignments.get(team=alpha), {idea: 7, demo: 15})
    submit(a.assignments.get(team=beta), {idea: 3, demo: 19}, advance_anyway=True)  # total 22 but Idea is Weak
    assert rubric.meets_rule(round1, score_of(round1, alpha)) == (True, [])
    meets, why = rubric.meets_rule(round1, score_of(round1, beta))
    assert not meets and "Idea is Weak, needs at least Adequate" in why[0]
    client.force_login(admin_user)
    url = reverse("event_who_goes_on", args=[event.slug, round1.pk])
    page = client.get(url).content.decode()
    assert "Alpha" in page and "Beta" in page and "A judge says: let them go on" in page
    client.post(url, {"advance": [alpha.pk]})
    assert RoundOutcome.objects.get(round=round1, team=alpha).advanced
    assert not RoundOutcome.objects.get(round=round1, team=beta).advanced
    assert rubric.eligible_team_ids(round2) == {alpha.pk}


def test_only_advanced_teams_reach_the_next_round(client, setup, admin_user, make_person):
    event = setup["event"]
    change_settings(event, eliminate_teams=True)
    a = setup["faculty"][0]
    round1, round2 = setup["rounds"]
    alpha, beta = setup["teams"]["Alpha"], setup["teams"]["Beta"]
    give_room(round1, a, setup["rooms"][0])
    for team in (alpha, beta):
        RoundOutcome.objects.create(round=round1, team=team, advanced=team == alpha, decided_by=admin_user)
    made, refused = give_room(round2, a, setup["rooms"][0])
    assert made == 1 and [str(one) for one in refused] == ["Dr. A does not get Beta: it did not go on to Round 2."]
    assert list(Assignment.objects.filter(round=round2).values_list("team__name", flat=True)) == ["Alpha"]
    # A leftover allocation for a team that did not go on is hidden from the faculty member.
    stale = Assignment.objects.create(round=round2, faculty=a, team=beta)
    client.force_login(a.person)
    assert client.get(reverse("judge_sheet", args=[stale.pk])).status_code == 404
    page = client.get(reverse("judge_teams", args=[event.slug])).content.decode()
    assert reverse("judge_sheet", args=[stale.pk]) not in page
    # The floor list for round 2 leaves Beta out.
    from hackathon.by_floor import floors

    data, _ = floors(event, round2)
    names = [t["team"].name for _, rooms in data for r in rooms for t in r["teams"]]
    assert "Alpha" in names and "Beta" not in names
    # Students see the outcome.
    for team, text in ((alpha, "Your team goes on to Round 2."), (beta, "Your team doesn't go on.")):
        student = team.members.first().registration.person
        client.force_login(student)
        assert text in client.get(reverse("own_team", args=[event.slug])).content.decode()


# --- Final marks Excel -----------------------------------------------------------------------------


def test_final_sheet_weighted_total_rank_and_round_sheets(setup, admin_user):
    event = setup["event"]
    change_settings(event, eliminate_teams=True)
    a = setup["faculty"][0]
    round1, round2 = setup["rounds"]
    round2.total_marks = 5
    round2.save()
    idea, demo = round1.criteria.all()
    pitch = round2.criteria.get()
    change_settings(event, red_flags=["Copied idea"], self_score_max=50, recommendations=["Pursue as a startup"])
    ask_in_words(event, "One strength to tell the team", "One thing the team must test next")
    give_room(round1, a, setup["rooms"][0])
    alpha, beta = setup["teams"]["Alpha"], setup["teams"]["Beta"]
    submit(a.assignments.get(team=alpha), {idea: 9, demo: 18}, self_score=Decimal(40),
           comments={"One strength to tell the team": "Clear", "One thing the team must test next": "Price"})
    submit(a.assignments.get(team=beta), {idea: 5, demo: 10}, red_flags=["Copied idea"])
    for team in (alpha, beta):
        RoundOutcome.objects.create(round=round1, team=team, advanced=team == alpha, decided_by=admin_user)
    Round.objects.filter(pk=round2.pk).update(opens_at=round1.opens_at, closes_at=round1.closes_at)
    round2.refresh_from_db()
    give_room(round2, a, setup["rooms"][0])
    submit(a.assignments.get(round=round2, team=alpha), {pitch: 4}, recommendation="Pursue as a startup")
    _, content = build_export(event, "marks", admin_user)
    final = rows_of(content, "Final")
    header = final[0]
    assert header[:7] == ("Team no", "Team", "Project title", "Category", "Members", "Members' KL IDs", "Room")
    rows = {r[1]: r for r in final[1:]}
    # Alpha: Round 1 = 27/30 = 90, Round 2 = 4/5 = 80; weights default to half each with two rounds.
    assert rows["Alpha"][header.index("Round 1 (out of 100)")] == 90
    assert rows["Alpha"][header.index("Round 2 (out of 100)")] == 80
    assert rows["Alpha"][header.index("Weighted total (out of 100)")] == 85
    assert rows["Alpha"][header.index("Rank")] == 1 and rows["Beta"][header.index("Rank")] == 2
    assert rows["Alpha"][header.index("Furthest round reached")] == "Round 2"
    assert rows["Beta"][header.index("Furthest round reached")] == "Round 1"
    assert rows["Beta"][header.index("Weighted total (out of 100)")] is None
    assert rows["Alpha"][header.index("Self-score gap (faculty % minus self-score %)")] == 10  # 90 - 80
    assert rows["Alpha"][header.index("Recommendation")] == "Pursue as a startup"
    assert rows["Beta"][header.index("Red flags")] == 1
    r1 = rows_of(content, "R1 Round 1")
    h = r1[0]
    for col in ("Idea (/10)", "Idea band", "Total", "One strength to tell the team", "Red flags", "Self-score", "Evaluator",
                "Employee ID", "Submitted at"):
        assert col in h
    alpha_row = next(r for r in r1[1:] if r[1] == "Alpha")
    assert alpha_row[h.index("Idea band")] == "Strong" and alpha_row[h.index("One strength to tell the team")] == "Clear"
    rub = rows_of(content, "Rubric")
    assert (None, "Idea", None, 10) == rub[2][:4] and any(r[0] == "Strong" and r[1] == 85 for r in rub)


def test_volunteers_cannot_download_marks(client, setup, make_person):
    volunteer = make_person(full_name="Vol One")
    give_job(setup["event"], volunteer, "volunteer")
    client.force_login(volunteer)
    assert client.get(reverse("event_export", args=[setup["event"].slug, "marks"])).status_code == 403


def test_without_elimination_every_team_goes_through_every_round(client, setup, admin_user):
    event = setup["event"]
    a = setup["faculty"][0]
    round1, round2 = setup["rounds"]
    alpha, beta = setup["teams"]["Alpha"], setup["teams"]["Beta"]
    give_room(round1, a, setup["rooms"][0])
    RoundOutcome.objects.create(round=round1, team=beta, advanced=False, decided_by=admin_user)  # an old decision
    assert not rubric.eliminating(event) and rubric.eligible_team_ids(round2) is None
    Round.objects.filter(pk=round2.pk).update(opens_at=round1.opens_at, closes_at=round1.closes_at)
    round2.refresh_from_db()
    made, _ = give_room(round2, a, setup["rooms"][0])
    assert made == 2  # Beta too
    client.force_login(admin_user)
    url = reverse("event_who_goes_on", args=[event.slug, round1.pk])
    assert client.get(url).status_code == client.post(url, {"advance": [alpha.pk]}).status_code == 404
    assert not RoundOutcome.objects.filter(round=round1, team=alpha).exists()
    for page in ("event_home", "event_rounds", "event_marks"):
        assert url not in client.get(reverse(page, args=[event.slug])).content.decode()
    student = beta.members.first().registration.person
    client.force_login(student)
    assert "doesn't go on" not in client.get(reverse("own_team", args=[event.slug])).content.decode()
    # Once only some teams go on, the decisions count again.
    client.force_login(admin_user)
    client.post(reverse("event_mark_sheets", args=[event.slug]), {"eliminate_teams": "on", "all_rounds_count": "True"})
    rubric.look_again()
    assert client.get(url).status_code == 200
    assert rubric.eliminating(event) and beta.pk not in rubric.eligible_team_ids(round2)
