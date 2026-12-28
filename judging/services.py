"""The rounds of an event and their mark sheets, opening and closing a round, showing the teams their marks, and the marks
themselves: given by a judge, changed or opened again by someone who may, with the reason on record."""

from copy import copy

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from events.models import Event
from ops.moments import to_five_minutes

from .allocation import take_away
from .models import STAR_SCALE, Assignment, Criterion, MarkChange, Round, RoundOutcome, Score
from .rubric import copy_rubric, look_again, set_total, settings_for
from .selectors import rounds_ahead


# --- Rounds and their mark sheets ---------------------------------------------


@transaction.atomic
def set_up_rounds(event, rounds=(), lines=(), *, same_as=None) -> list[Round]:
    """The first rounds of an event: [(a name, how much it counts)], each with the same lines on its mark sheet (the values of a
    Criterion), or else the same rounds as at another event. The first one opens by itself when the event starts. If somebody
    else was quicker, the rounds that they made stay as they are."""
    Event.objects.select_for_update(no_key=True).get(pk=event.pk)
    if event.rounds.exists():
        return list(event.rounds.all())
    if same_as:
        copy_rubric(same_as, event)
    for position, (name, weight) in enumerate(rounds if not same_as else (), start=1):
        round_ = Round.objects.create(event=event, name=name, position=position, weight=weight)
        Criterion.objects.bulk_create(Criterion(round=round_, position=n, **line) for n, line in enumerate(lines, start=1))
        set_total(round_)
    event.rounds.filter(pk=event.rounds.first().pk).update(opens_at=event.starts_at)
    return list(event.rounds.all())


@transaction.atomic
def set_up_like(event, old, how_far) -> None:
    """A new event has the rounds of another one, with their mark sheets. Each is open at the same time of the event as it was there,
    to the nearest five minutes, and closes with the event at the latest where it did so there. One that was only open before the event
    or after it, to try it out, has no time yet; but the first round opens with the event at the latest. When the teams see their marks is
    for somebody to choose again."""
    if not old.has("judges"):
        return
    copy_rubric(old, event)
    earlier = {round_.position: round_ for round_ in old.rounds.all()}
    for n, round_ in enumerate(event.rounds.all()):
        was, opens = earlier[round_.position], None
        if was.opens_at and old.starts_at <= was.opens_at < old.ends_at:
            far = how_far(was.opens_at)
            opens, closes = to_five_minutes(was.opens_at + far), was.closes_at and to_five_minutes(was.closes_at + far)
            if closes and was.closes_at <= old.ends_at:
                closes = min(closes, event.ends_at)
            round_.closes_at = closes if closes and closes > opens else None
        round_.opens_at = opens or (event.starts_at if n == 0 else None)
        round_.save(update_fields=["opens_at", "closes_at"])


@transaction.atomic
def save_round(round_, sheet=None) -> None:
    """Keep a round, and with it the lines of its mark sheet (a formset that was checked). The round is out of what they add up to."""
    round_.save()
    if sheet is not None:
        sheet.instance = round_
        sheet.save()
        set_total(round_)


def unlock_sheet(round_) -> None:
    """The lines can be changed although marks were given on them. Whoever changes a line changes those marks too."""
    round_.rubric_unlocked = True
    round_.save(update_fields=["rubric_unlocked"])


def delete_round(round_) -> bool:
    """False while judges have teams in this round: then it stays."""
    if round_.assignments.exists():
        return False
    round_.delete()
    look_again()
    return True


@transaction.atomic
def save_settings(settings, weights: dict) -> None:
    """Keep what goes for all the mark sheets of an event, and how much each of these rounds counts.
    weights: {round: a part of 1, or None when it counts as much as the others}."""
    settings.save()
    for round_, weight in weights.items():
        round_.weight = weight
        round_.save(update_fields=["weight"])
    look_again()


def change_settings(event, **to) -> None:
    """Change only these settings of an event, by their names."""
    settings = copy(settings_for(event))
    for name, value in to.items():
        setattr(settings, name, value)
    save_settings(settings, {})


# --- Opening a round, and showing its marks -------------------------------------


def open_round_now(round_):
    now = timezone.now()
    round_.opens_at = now
    if round_.closes_at and round_.closes_at <= now:
        round_.closes_at = None
    round_.save(update_fields=["opens_at", "closes_at"])


def close_round_now(round_):
    now = timezone.now()
    if not round_.opens_at or round_.opens_at >= now:
        round_.opens_at = now - timezone.timedelta(seconds=1)
    round_.closes_at = now
    round_.save(update_fields=["opens_at", "closes_at"])


@transaction.atomic
def move_rounds(event, by) -> bool:
    """The rounds move along with an event that is at another time now (home/moving.py), but not one in which a judge has begun."""
    moved = False
    for round_ in rounds_ahead(event):
        times = {name: at for name in ("opens_at", "closes_at", "release_marks_at") if (at := getattr(round_, name))}
        if times and (far := by(min(times.values()))):
            for name, at in times.items():
                setattr(round_, name, at + far)
            round_.save(update_fields=list(times))
            moved = True
    return moved


def start_over(event) -> int:
    """After a try-out: the judges have no teams any more, and every mark is gone, and which teams went on. Returns how many mark
    sheets that were."""
    RoundOutcome.objects.filter(round__event=event).delete()
    for round_ in event.rounds.all():
        hide_marks(round_)
    return take_away(Assignment.objects.filter(round__event=event), with_marks=True)[0]


def show_marks(round_):
    """Every team sees its own marks of this round from now on."""
    round_.results_published_at = timezone.now()
    round_.save(update_fields=["results_published_at"])


def hide_marks(round_):
    """No team sees its marks any more, also when they came by themselves at a time chosen before."""
    round_.results_published_at = None
    if round_.marks_released():
        round_.release_marks_at = None
    round_.save(update_fields=["results_published_at", "release_marks_at"])


class MarkingClosed(Exception):
    pass


def _check_ratings(assignment, ratings: dict):
    """Every rating a whole number of stars from 1 to 5 for a criterion of this round, whatever page or tool sent it.
    Marks are never taken from the page: Score works them out from the stars and the criterion's maximum."""
    for criterion, value in ratings.items():
        if criterion.round_id != assignment.round_id:
            raise ValidationError("That criterion belongs to another round.")
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= STAR_SCALE:
            raise ValidationError(f"{criterion.label}: choose from 1 to {STAR_SCALE} stars.")


def _put_ratings(assignment, ratings: dict) -> bool:
    """Store the stars given, and say whether any of them are new. A criterion left without stars keeps what it had (nothing,
    or marks typed in before star ratings): an unrated criterion never counts as zero."""
    given, is_new = {score.criterion_id: score for score in assignment.scores.all()}, False
    for criterion, value in ratings.items():
        score = given.get(criterion.pk) or Score(assignment=assignment)
        if value is None or score.rating == value:
            continue
        score.criterion, score.rating = criterion, value
        score.save()
        is_new = True
    return is_new


def unrated(assignment) -> list:
    """The round's criteria this marksheet has nothing for yet."""
    given = set(assignment.scores.values_list("criterion_id", flat=True))
    return [c for c in assignment.round.criteria.all() if c.pk not in given]


@transaction.atomic
def save_ratings(assignment, ratings: dict, remarks: str, submit: bool, extras: dict | None = None):
    """Faculty saving their own marksheet. ratings: {criterion: 1-5 stars or None}. extras: comments, red flags,
    self-score, recommendation and "advance anyway" from the marksheet. Submitting needs every criterion rated. The page sends
    the whole sheet along after every star, so only what is new is stored."""
    assignment = Assignment.objects.select_for_update().select_related("round").get(pk=assignment.pk)
    if assignment.is_submitted:
        raise MarkingClosed("These marks are already submitted. Ask an admin if something needs changing.")
    if not assignment.round.is_open():
        raise MarkingClosed(f"{assignment.round} is closed.")
    _check_ratings(assignment, ratings)
    is_new = _put_ratings(assignment, ratings)
    if submit:
        missing = unrated(assignment)
        if missing:
            raise ValidationError("Rate every criterion before submitting: " + ", ".join(c.label for c in missing) + ".")
        assignment.submitted_at = timezone.now()
    for key, value in {"remarks": remarks, **(extras or {})}.items():
        if value != getattr(assignment, key) and (value is not None or key == "self_score"):
            setattr(assignment, key, value)
            is_new = True
    if is_new or submit:
        assignment.save()
    return assignment


# --- Changing marks after the fact (admins, or organisers with the switch) -----------


def _marks_by_label(assignment):
    return {s.criterion.label: float(s.marks) for s in assignment.scores.select_related("criterion")}


@transaction.atomic
def change_marks(assignment, by, ratings: dict, reason: str, remarks=None):
    """Re-rate one allocation, recording who, when, why, and the marks before and after.
    ratings: {criterion: 1-5 stars or None}; None leaves that criterion as it was."""
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("Give a reason for changing these marks.")
    assignment = Assignment.objects.select_for_update().get(pk=assignment.pk)
    before = _marks_by_label(assignment)
    _check_ratings(assignment, ratings)
    _put_ratings(assignment, ratings)
    if remarks is not None:
        assignment.remarks = remarks
        assignment.save(update_fields=["remarks", "updated_at"])
    return MarkChange.objects.create(
        assignment=assignment, changed_by=by, reason=reason, before=before, after=_marks_by_label(assignment)
    )


@transaction.atomic
def reopen_marks(assignment, by, reason: str):
    """Let the faculty member edit a submitted marksheet again (while the round is open)."""
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("Give a reason for reopening.")
    assignment = Assignment.objects.select_for_update().get(pk=assignment.pk)
    if not assignment.submitted_at:
        raise ValidationError("These marks aren't submitted, so there's nothing to reopen.")
    assignment.submitted_at = None
    assignment.save(update_fields=["submitted_at", "updated_at"])
    marks = _marks_by_label(assignment)
    return MarkChange.objects.create(
        assignment=assignment, kind=MarkChange.Kind.REOPENED, changed_by=by, reason=reason, before=marks, after=marks
    )
