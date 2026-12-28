"""The rounds, the mark sheets and the marks came out of the hackathon app. Nothing that was there before is lost, and the history of
the marks goes on: the database is taken back to the version before, filled in the old way, and brought forward again."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.contrib.contenttypes.models import ContentType
from django.utils import timezone

from judging.models import Assignment, Round, RubricSettings, Score
from tests.old_portal import OldPortal, moved_together


class JudgingAmongTheHackathons(OldPortal):
    def event(self, slug, kind):
        now = timezone.now()
        return self.table("events.Event").create(
            title=slug, slug=slug, kind=self.table("events.EventKind").get(slug=kind), starts_at=now, ends_at=now + timedelta(hours=5), status="published")


def marks(old):
    """What a judge gave a team for the one line of the mark sheet: four of five stars, 8 of 10 marks."""
    event = old.event("hack", "hackathon")
    round_ = old.table("hackathon.Round").create(event=event, name="Final", position=1, opens_at=timezone.now())
    line = old.table("hackathon.Criterion").create(round=round_, label="Idea", max_marks=10)
    judge = old.table("access.EventJob").create(event=event, person=old.person("Dr. Judge"), job="judge")
    sheet = old.table("hackathon.Assignment").create(round=round_, faculty=judge, team=old.table("teams.Team").create(event=event, name="Comets"))
    score = old.table("hackathon.Score").create(assignment=sheet, criterion=line, rating=4, marks=8)
    kinds_of_rows = dict(old.table("contenttypes.ContentType").filter(app_label="hackathon").values_list("model", "pk"))
    return SimpleNamespace(score=score, kinds_of_rows=kinds_of_rows)


def rounds_of_hackathons(old):
    """One whose three rounds say nothing about their questions or how much they count, and one where both were chosen."""
    rounds = old.table("hackathon.Round")
    three, chosen = old.event("three", "hackathon"), old.event("chosen", "hackathon")
    for position in (1, 2, 3):
        rounds.create(event=three, name=f"Round {position}", position=position)
        rounds.create(event=chosen, name=f"Round {position}", position=position, weight="0.5" if position == 3 else "0.25", comment_prompts=["Would you fund it?"])


def settings(old):
    for kind in ("hackathon", "ideathon"):
        old.table("hackathon.RubricSettings").create(event=old.event(kind, kind))


@pytest.fixture(scope="module")
def moved(django_db_setup, django_db_blocker):
    before = {"judging": None, "hackathon": "0026_teams_and_rooms_moved_out"}
    with moved_together(django_db_blocker, JudgingAmongTheHackathons, before, [marks, rounds_of_hackathons, settings]) as filled:
        yield filled


def test_marks_from_before_are_still_there_and_their_history_goes_on(moved, db):
    was = moved["marks"]
    score = Score.objects.get(pk=was.score.pk)
    assert str(score.assignment) == "Final: Dr. Judge judges Comets" and str(score) == "Idea: 8.00"
    score.rating = 2
    score.save()
    assert list(score.events.order_by("pgh_id").values_list("pgh_label", "rating", "marks")) == [("insert", 4, 8), ("update", 2, 4)]
    # What the admin pages noted about a row, and who may change it, hang on the kind of row it is.
    ContentType.objects.clear_cache()
    for model in (Round, Assignment, Score):
        assert ContentType.objects.get_for_model(model).pk == was.kinds_of_rows[model._meta.model_name]


def test_all_rounds_count_at_the_hackathons_from_before(moved, db):
    """And at the other events, the last round decided who is filled in as the winner."""
    assert dict(RubricSettings.objects.values_list("event__slug", "all_rounds_count")) == {"hackathon": True, "ideathon": False}


def test_what_the_rounds_of_a_hackathon_had_without_a_choice_is_written_down(moved, db):
    """The two questions in words, and how much each of three rounds counts. What somebody chose stays as it is."""
    kept = lambda slug: list(Round.objects.filter(event__slug=slug).order_by("position").values_list("weight", "comment_prompts"))  # noqa: E731
    asked = ["One strength to tell the team", "One thing the team must test next"]
    assert [(str(weight), questions) for weight, questions in kept("three")] == [("0.25", asked), ("0.35", asked), ("0.40", asked)]
    assert [(str(weight), questions) for weight, questions in kept("chosen")] == [(part, ["Would you fund it?"]) for part in ("0.25", "0.25", "0.50")]
    assert kept("hack") == [(None, asked)]
