"""The judging of an event, for those who run it: its rounds, each with a mark sheet, which judge marks which team, the marks,
and which teams go on to the next round."""

from collections import defaultdict
from copy import copy
from dataclasses import dataclass
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.text import get_text_list
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.models import EventJob
from access.rules import Rights, must
from access.selectors import event_for
from access.services import remove_job
from ops.confirm import typed_the_phrase
from ops.words import counted
from spreadsheets.writing import download
from teams.models import room_order, team_number_order, walking_order
from times.selectors import judges_with_two_at_once, queues

from . import allocation, rubric, services
from .exports import going_on_file
from .fairness import compare_judges, groups_apart
from .forms import AwayForm, ChangeMarksForm, RoundForm, SetUpForm, ShareOutForm, SheetsForm, mark_sheet, plain_number
from .going_on import Choice, choice_of
from .models import Assignment, Round, RoundOutcome
from .prizes import say_who_is_best
from .ready_made import lines_to_start_with, usual_lines, usual_rounds
from .selectors import (
    chosen_round, deciding_rounds, events_with_rounds_for, groups_in, judges_with, many_change_floors, ranking,
    rounds_with_counts, standings, what_is_missing, who_changes_floors,
)

# --- Rounds -----------------------------------------------------------------------------------------


def _may_add_a_round(event, rounds) -> bool:
    return event.has("rounds") or not rounds


@never_cache
@login_required
def rounds(request, slug):
    """The rounds of an event: when each one is, its mark sheet, and how many of those are in."""
    event = event_for(request.user, slug, block="judges")
    rights, rows = Rights(request.user, event), rounds_with_counts(event)
    if not rows and rights.can("edit_rounds"):
        return _set_up(request, event)
    if request.method == "POST":  # somebody else was quicker with the first page
        return redirect("event_rounds", slug)
    return render(request, "judging/rounds.html", {
        "event": event, "can": rights, "rounds": rows, "may_add": rights.can("edit_rounds") and _may_add_a_round(event, rows),
        "stops_teams": rubric.eliminating(event),
    })


def _set_up(request, event):
    """While there is no round yet: two questions, and their answers make the rounds and the mark sheets."""
    form = SetUpForm(request.POST if request.method == "POST" else None, event=event, others=events_with_rounds_for(event, request.user))
    if request.method != "POST" or not form.is_valid():
        return render(request, "judging/set_up.html", {"event": event, "form": form, "is_on": event.starts_at <= timezone.now()})
    looks_at, often = form.cleaned_data["looks_at"], form.cleaned_data.get("often")
    if looks_at == form.FILE:
        return redirect("rubric_import", event.slug)
    if looks_at == form.SAME:
        rounds = services.set_up_rounds(event, same_as=form.cleaned_data["source"])
    else:
        rounds = services.set_up_rounds(event, usual_rounds(event, often or 1), usual_lines(event) if looks_at == form.USUAL else ())
    if looks_at == form.OWN:
        return redirect(f"{reverse('event_round', args=[event.slug, rounds[0].pk])}?own=1")
    when = "now" if rounds[0].state == "open" else "as soon as the event starts"
    messages.success(request, f"Done. The judges can give marks {when}.")
    return redirect("event_rounds", event.slug)


@never_cache
@login_required
def round_page(request, slug, pk=None):
    """A round and its mark sheet, which nobody changes any more once marks are given (an admin can unlock it)."""
    event = event_for(request.user, slug, "edit_rounds", "judges")
    rights = Rights(request.user, event)
    if pk:
        round_ = get_object_or_404(Round, pk=pk, event=event)
    elif _may_add_a_round(event, event.rounds.all()):
        last = event.rounds.aggregate(last=Max("position"))["last"] or 0
        round_ = Round(event=event, position=last + 1, name=f"Round {last + 1}")
    else:
        raise Http404
    locked = pk is not None and rubric.is_locked(round_)
    if request.method == "POST" and request.POST.get("action") == "unlock" and locked:
        return _unlock(request, rights, round_)
    has_sheet = pk is not None and round_.criteria.exists()
    start = [] if has_sheet or "own" in request.GET else lines_to_start_with(round_)
    form = RoundForm(request.POST or None, instance=round_, for_judges=not locked, releases=rights.can("publish"))
    sheet = None if locked else mark_sheet(round_, request.POST or None, start)
    if request.method == "POST" and form.is_valid() and (sheet is None or sheet.is_valid()):
        try:
            services.save_round(form.save(commit=False), sheet)
        except IntegrityError:  # the button was pressed twice in the same moment
            messages.info(request, "This round is saved already.")
        else:
            messages.success(request, f"Saved {round_.name}.")
        return redirect("event_rounds", slug)
    return render(request, "judging/round.html", {
        "event": event, "can": rights, "round": round_, "form": form, "sheet": sheet, "locked": locked,
        "together": plain_number(round_.out_of if has_sheet else sum((line["max_marks"] for line in start), Decimal(0))), "start": start,
        "before": rubric.previous_round(round_), "may_delete": bool(pk) and not round_.assignments.exists(),
    })


def _unlock(request, rights, round_):
    if not rights.is_admin:
        raise PermissionDenied
    services.unlock_sheet(round_)
    messages.warning(request, f"The mark sheet of {round_.name} can be changed now. That also changes the marks that were given on it.")
    return redirect("event_round", round_.event.slug, round_.pk)


DOES = {  # {what the address says: (the right that it needs, what it does, what the next page says)}
    "open": ("edit_rounds", services.open_round_now, "{} is open. The judges can give marks now."),
    "close": ("edit_rounds", services.close_round_now, "{} is closed. The judges can't change their marks any more."),
    "publish": ("publish", services.show_marks, "Every team sees its own marks of {} now."),
    "unpublish": ("publish", services.hide_marks, "The teams don't see their marks of {} any more."),
}


@login_required
@require_POST
def round_do(request, slug, pk, action):
    """Open or close a round, or show or hide its marks, with one press."""
    if action not in DOES:
        raise Http404
    right, do, says = DOES[action]
    round_ = get_object_or_404(event_for(request.user, slug, right, "judges").rounds, pk=pk)
    do(round_)
    messages.success(request, says.format(round_.name))
    return redirect("event_rounds", slug)


@login_required
@require_POST
def round_delete(request, slug, pk):
    round_ = get_object_or_404(event_for(request.user, slug, "edit_rounds", "judges").rounds, pk=pk)
    if not services.delete_round(round_):
        messages.error(request, "The judges have teams in this round. Take those away first.")
        return redirect("event_round", slug, pk)
    messages.success(request, f"{round_.name} is deleted.")
    return redirect("event_rounds", slug)


@never_cache
@login_required
def mark_sheets(request, slug):
    """The few things that go for all the mark sheets. What most events do without is on a page of its own (rubric_views.py)."""
    event = event_for(request.user, slug, "edit_rounds", "judges")
    form = SheetsForm(request.POST or None, instance=copy(rubric.settings_for(event)))
    if request.method == "POST" and form.is_valid():
        services.save_settings(form.save(commit=False), form.weights())
        messages.success(request, "Saved.")
        return redirect("event_rounds", slug)
    return render(request, "judging/mark_sheets.html", {"event": event, "form": form})


# --- Who marks which team ---------------------------------------------------------------------------


@dataclass
class JudgeRow:
    """A judge on the page, with their teams in one round."""

    judge: EventJob
    sheets: list[Assignment]
    left: bool  # whether they still have teams to mark, although they are switched off

    @property
    def open(self) -> list[Assignment]:
        """The mark sheets that are not in yet, room by room."""
        return sorted((sheet for sheet in self.sheets if not sheet.is_submitted), key=lambda sheet: walking_order(sheet.team))

    @property
    def done(self) -> int:
        return len(self.sheets) - len(self.open)


@never_cache
@login_required
def judges(request, slug):
    """The judges, each with their teams in a round, and one button that shares the teams out."""
    event = event_for(request.user, slug, block="judges")
    rights, all_rounds = Rights(request.user, event), list(event.rounds.all())
    round_, working = chosen_round(all_rounds, request.GET.get("round")), event.jobs.judges().active().count()
    shown = {"event": event, "can": rights, "rounds": all_rounds, "round": round_, "teams": event.teams.count(), "judges": working}
    if not (round_ and working and shown["teams"]):
        return render(request, "judging/judges.html", shown)
    before = rubric.previous_round(round_)
    undecided = before if before and rubric.eliminating(event) and not before.outcomes.exists() else None
    teams, rows = 0 if undecided else rubric.eligible_teams(round_).count(), _judges_of(round_)
    behind = [row for row in rows if row.open] if round_.state == "closed" or any(row.done for row in rows) else []  # as it begins, that is everyone
    shown |= {"is_ready": True, "given": any(row.sheets for row in rows)}
    form = None if event.has("rooms") else ShareOutForm(  # with rooms, the judges get their teams in a plan: plan_views.py
        request.POST or None, round_=round_, judges=working, teams=teams, rounds=len(all_rounds), given=shown["given"])
    if request.method == "POST" and form:
        must(request.user, "edit_allocations", event)
        if form.is_valid():
            services.change_settings(event, **form.settings)
            _share_out(request, all_rounds if form.cleaned_data.get("every_round") else [round_], form.cleaned_data)
            return redirect(_judges_in(round_))
    return render(request, "judging/judges.html", {
        **shown, "form": form, "undecided": undecided, "teams": teams, "groups": _in_groups(round_, rows), "many": len(rows),
        "behind": sorted(behind, key=lambda row: -len(row.open)),
        "alone": [] if undecided else sorted(allocation.without_a_judge(round_), key=team_number_order),
        "clashes": judges_with_two_at_once(queues(event, round_)) if event.has("times") else [],
        "walking": many_change_floors(event) if event.has("rooms") else 0,
        "has_marks": rights.can("change_marks") and rights.can("edit_allocations") and Assignment.objects.filter(round__event=event).begun().exists(),
    })


def _judges_of(round_) -> list[JudgeRow]:
    """Everyone who judges at the event now, and whoever still has teams in this round."""
    sheets = defaultdict(list)
    for sheet in rubric.sheets_of(round_).select_related("team__room"):
        sheets[sheet.faculty_id].append(sheet)
    return [JudgeRow(judge, sorted(sheets[judge.pk], key=lambda sheet: team_number_order(sheet.team)),
                     left=not judge.is_active and round_ in allocation.still_to_mark(judge))
            for judge in round_.event.jobs.judges().select_related("person") if judge.is_active or judge.pk in sheets]


def _in_groups(round_, rows) -> list[tuple]:
    """[(a group whose judges mark all of its teams together, these judges)], with the rest of the judges under None at the end.
    Where the judges don't stay together it is only that: everyone, each with their own teams."""
    row_of, together, rest = {row.judge: row for row in rows if row.judge.is_active}, [], list(rows)
    for group in groups_in(round_, rubric.eligible_teams(round_)):
        theirs = [row_of[judge] for judge in group.judges if judge in row_of]
        if theirs and not group.stays_together:
            return [(None, rows)]
        if theirs:
            group.teams.sort(key=team_number_order)
            together.append((group, theirs))
            rest = [row for row in rest if row not in theirs]
    if not any(len(theirs) > 1 for _, theirs in together):
        return [(None, rows)]
    return together + ([(None, rest)] if rest else [])


def _judges_in(round_) -> str:
    return f"{reverse('event_judges', args=[round_.event.slug])}?round={round_.pk}"


@transaction.atomic
def _share_out(request, rounds, answers) -> None:
    if answers.get("afresh"):
        allocation.take_away(Assignment.objects.filter(round__in=rounds))
    shared = allocation.share_out(rounds, answers["per_team"], in_groups=answers["in_groups"])
    for refused in shared.refused:
        messages.warning(request, str(refused))
    if shared.short:
        messages.warning(request, f"Too few judges may mark {_names(shared.short)}: nobody marks a team that they guide or are in.")
    if idle := [judge for group in shared.idle for judge in group]:
        messages.warning(request, f"There are fewer teams than judges. {_names(idle)} got none.")
    if many := len(shared.again):
        messages.warning(request, f"{counted(many, 'team meets', 'teams meet')} a judge again: there are too few judges for other ones in every round.")
    if shared.given and answers["in_groups"]:
        messages.success(request, f"Done. The judges work in {len(shared.groups)} groups, each with about as many teams.")
    elif shared.given:
        messages.success(request, "Done. Every judge has about as many teams.")
    elif not shared.short:
        messages.info(request, "Nothing changed: every team has its judges already.")


def _names(things) -> str:
    return get_text_list([str(thing) for thing in things], "and")


@never_cache
@login_required
def judge(request, slug, pk):
    """Tick the teams that one judge marks in a round, or in all of them. Where there are rooms, the teams stand room by room."""
    event = event_for(request.user, slug, "edit_allocations", "judges")
    judge = get_object_or_404(event.jobs.judges().active().select_related("person"), pk=pk)
    all_rounds = list(event.rounds.all())
    round_ = chosen_round(all_rounds, request.GET.get("round"))
    if round_ is None:
        raise Http404
    teams = sorted(rubric.eligible_teams(round_).select_related("room"), key=team_number_order)
    given, others = defaultdict(dict), defaultdict(list)
    for assignment in Assignment.objects.filter(round__event=event).select_related("faculty__person"):
        if assignment.faculty_id == judge.pk:
            given[assignment.round_id][assignment.team_id] = assignment
        elif assignment.round_id == round_.pk and assignment.faculty.is_active:
            others[assignment.team_id].append(str(assignment.faculty))
    now = given[round_.pk]
    begun = set(round_.assignments.filter(faculty=judge).begun().values_list("team", flat=True))
    marked = {team: assignment for team, assignment in now.items() if team in begun}
    if request.method == "POST":
        ticked = [team for team in teams if str(team.pk) in request.POST.getlist("teams") or team.pk in marked]
        _set_teams(request, judge, all_rounds if request.POST.get("every_round") else [round_], ticked)
        return redirect(_judges_in(round_))
    rules, elsewhere = allocation.Rules(event), [set(given[other.pk]) for other in all_rounds if other != round_]
    return render(request, "judging/judge.html", {
        "event": event, "can": Rights(request.user, event), "judge": judge, "round": round_, "rounds": all_rounds, "back": _judges_in(round_),
        "has_teams_left": bool(allocation.still_to_mark(judge)),
        "every_round": (not rubric.settings_for(event).judges_change and all(teams in (set(), set(now)) for teams in elsewhere)
                        and (any(elsewhere) or not rubric.eliminating(event))),
        "rooms": _by_room([{"team": team, "ticked": team.pk in now, "marked": marked.get(team.pk), "closed": rules.why_never(judge, team),
                            "others": others[team.pk]} for team in teams]),
    })


def _by_room(rows) -> list[tuple]:
    """[(a room, the rows of its teams)], floor by floor, with the teams that have no room under None at the end."""
    rows_of = defaultdict(list)
    for row in rows:
        rows_of[row["team"].room].append(row)
    return sorted(rows_of.items(), key=lambda one: (one[0] is None, one[0] and room_order(one[0])))


def _set_teams(request, judge, rounds, teams) -> None:
    for round_ in rounds:
        if stay := allocation.set_teams(judge, round_, teams):
            messages.warning(request, f"{round_.name}: {_names(stay)} stayed, because this judge has given them marks there.")
    messages.success(request, f"Saved the teams of {judge}.")
    if where := who_changes_floors(judge.event).get(judge.person_id):
        messages.warning(request, where)


@never_cache
@login_required
def judge_away(request, slug, pk):
    """A judge can't come: who marks their teams instead? What they have begun with stays with them, and so do their marks."""
    event = event_for(request.user, slug, "edit_allocations", "judges")
    judge, rights = get_object_or_404(event.jobs.judges().select_related("person"), pk=pk), Rights(request.user, event)
    left = allocation.still_to_mark(judge)
    if not left:
        messages.info(request, f"{judge} has no teams left to mark.")
        return redirect("event_judges", slug)
    leaves, back = rights.can_give(EventJob.Job.JUDGE), _judges_in(next(iter(left)))
    form = AwayForm(request.POST or None, judge=judge, rounds=list(left), others=_who_could_take(judge, left),
                    in_a_group=all(judges_with(judge, round_, teams) for round_, teams in left.items()))
    if request.method == "POST" and form.is_valid():
        _pass_on(request, judge, *form.chosen(), leaves=leaves)
        return redirect(back)
    return render(request, "judging/judge_away.html", {
        "event": event, "judge": judge, "left": left.items(), "form": form, "leaves": leaves, "back": back})


def _who_could_take(judge, left) -> list[tuple]:
    """[(another judge who doesn't mark all of these teams already, how many teams they have in these rounds)]"""
    wanted, has = {(round_.pk, team.pk) for round_, teams in left.items() for team in teams}, defaultdict(set)
    for of, *sheet in Assignment.objects.filter(round__in=list(left)).values_list("faculty", "round", "team"):
        has[of].add(tuple(sheet))
    others = judge.event.jobs.judges().active().exclude(pk=judge.pk).select_related("person").order_by("person__full_name")
    return [(other, len({team for _, team in has[other.pk]})) for other in others if wanted - has[other.pk]]


@transaction.atomic
def _pass_on(request, judge, rounds, to, leaves: bool) -> None:
    shared = allocation.pass_on(judge, rounds, to)
    if shared.more:
        messages.success(request, f"Done. These judges have more teams now: {_names(f'{other} ({many})' for other, many in shared.more.most_common())}.")
    else:
        messages.success(request, f"Done. The other judges go on without {judge}.")
    if shared.short and to != []:
        messages.warning(request, f"Nobody else could take {_names(shared.short)}." if to is None else
                         f"{to[0]} could not take {_names(shared.short)}: they mark or guide {'it' if len(shared.short) == 1 else 'them'} already.")
    if shared.kept:
        messages.info(request, f"{judge} has begun with {_names(shared.kept)}. That stays, and {'they can still finish it' if judge.is_active else 'only a judge who is switched on can finish it'}.")
    elif not allocation.still_to_mark(judge):
        if not leaves:
            messages.info(request, f"{judge} is still on the list of judges. An admin can take them off.")
        elif remove_job(judge):
            messages.info(request, f"{judge} is no longer a judge here.")
        else:
            messages.info(request, f"{judge} can't give marks any more. The marks that they gave stay.")


@login_required
@require_POST
def sheet_delete(request, slug, pk):
    """Take one team away from a judge, with the marks that they gave it."""
    event = event_for(request.user, slug, "change_marks", "judges")
    must(request.user, "edit_allocations", event)
    sheet = get_object_or_404(Assignment.objects.select_related("round__event", "faculty__person", "team"), pk=pk, round__event=event)
    allocation.take_away(Assignment.objects.filter(pk=pk), with_marks=True)
    messages.success(request, f"{sheet.faculty.person.display_name} doesn't mark {sheet.team.name} any more.")
    return redirect(_judges_in(sheet.round))


@login_required
@require_POST
def judges_clear(request, slug):
    """Take all the teams away from all the judges. What someone has begun with stays."""
    event = event_for(request.user, slug, "edit_allocations", "judges")
    gone, kept = allocation.take_away(Assignment.objects.filter(round__event=event))
    messages.success(request, "The judges have no teams any more." if not kept else
                     f"Done. The {counted(kept, 'mark sheet')} that a judge has begun with stayed.")
    return redirect("event_judges", slug)


@never_cache
@login_required
def start_over(request, slug):
    """When it was only a try-out: takes away all the marks too, after typing a phrase. For whoever may change marks."""
    event = event_for(request.user, slug, "change_marks", "judges")
    must(request.user, "edit_allocations", event)
    if request.method == "POST" and typed_the_phrase(request):
        gone = services.start_over(event)
        messages.success(request, f"{counted(gone, 'mark sheet')} {'is' if gone == 1 else 'are'} gone, with the marks. The judges have no teams any more.")
        return redirect("event_judges", slug)
    sheets = Assignment.objects.filter(round__event=event)
    return render(request, "judging/start_over.html", {
        "event": event, "title": "Start the judging again", "back": reverse("event_judges", args=[slug]), "back_name": "Who marks which team",
        "sheets": sheets.count(), "begun": sheets.begun().count(), "went_on": RoundOutcome.objects.filter(round__event=event).exists()})


# --- The marks, and who goes on ---------------------------------------------------------------------


@never_cache
@login_required
def marks(request, slug):
    """The teams of a round, the best first, each with the mark sheets of its judges. Where all rounds count, there is also a
    page with all of them together, and it comes first."""
    event = event_for(request.user, slug, "see_marks", "judges")
    all_rounds, count = list(event.rounds.all()), deciding_rounds(event)
    asked = next((round_ for round_ in all_rounds if str(round_.pk) == request.GET.get("round")), None)
    shown = {"event": event, "can": Rights(request.user, event), "rounds": all_rounds, "all_count": len(count) > 1}
    if asked is None and len(count) > 1:
        shares, rows = {round_: round(rubric.shares(all_rounds)[round_.pk] * 100) for round_ in all_rounds}, ranking(event)
        say_who_is_best(event, rows)
        return render(request, "judging/marks_together.html", {
            **shown, "rows": [(row, [(round_, row.percents.get(round_.pk)) for round_ in all_rounds]) for row in rows],
            "missing": what_is_missing(all_rounds), "shares": shares if len(set(shares.values())) > 1 else {}})
    round_ = asked or (count or all_rounds or [None])[0]
    rows = standings(round_) if round_ else []
    say_who_is_best(event, rows)
    compared, apart = (compare_judges(round_, rows), groups_apart(round_, rows)) if round_ else ([], [])
    if not apart and all(one.more is None for one in compared):
        compared = []  # there is nothing to say about them yet
    return render(request, "judging/marks.html", {
        **shown, "round": round_, "rows": rows, "missing": what_is_missing([round_] if round_ else []),
        "compared": compared, "far": sum(one.is_far for one in compared), "apart": apart,
        "decided": bool(round_) and round_.outcomes.exists(),
        "next_round": rubric.next_round(round_) if round_ and count and rubric.eliminating(event) else None,
    })


@never_cache
@login_required
def change_marks(request, slug, pk):
    """Change the marks that a judge gave a team, or let the judge change them again. Either way the reason is kept."""
    event = event_for(request.user, slug, block="judges")
    assignment = get_object_or_404(
        Assignment.objects.select_related("round", "faculty__person", "team__room"), pk=pk, round__event=event)
    rights = Rights(request.user, event)
    can_change, can_reopen = rights.can("change_marks"), rights.can("reopen_marks")
    if not (can_change or can_reopen):
        raise PermissionDenied
    form = ChangeMarksForm(request.POST or None, criteria=assignment.round.criteria.all(),
                           scores={score.criterion_id: score for score in assignment.scores.all()}, assignment=assignment)
    if request.method == "POST":
        reopening = request.POST.get("action") == "reopen"
        must(request.user, "reopen_marks" if reopening else "change_marks", event)
        if form.is_valid():
            reason = form.cleaned_data["reason"]
            try:
                if reopening:
                    services.reopen_marks(assignment, request.user, reason)
                    messages.success(request, f"Reopened: {assignment.faculty} can change these marks again while the round is open.")
                else:
                    services.change_marks(assignment, request.user, form.ratings(), reason, form.cleaned_data["remarks"])
                    messages.success(request, "Marks changed. The reason is recorded and appears in the marks Excel.")
                return redirect("event_marks", slug)
            except ValidationError as why:
                form.add_error(None, why)
    return render(request, "judging/change_marks.html", {
        "event": event, "assignment": assignment, "form": form, "can_change": can_change, "can_reopen": can_reopen,
        "history": assignment.changes.select_related("changed_by"),
    })


def _to_choose_from(request, slug, pk) -> Choice:
    """The teams of a round, for an admin. There is nothing to choose after the last round, nor where every team is in every round."""
    event = event_for(request.user, slug, block="rounds")
    if not Rights(request.user, event).is_admin:
        raise PermissionDenied
    round_ = get_object_or_404(event.rounds, pk=pk)
    if rubric.next_round(round_) is None or not rubric.eliminating(event):
        raise Http404
    return choice_of(round_)


def _ids(texts) -> set[int]:
    """The numbers among these texts."""
    return {int(text) for text in texts if text.isdecimal()}


@never_cache
@login_required
def who_goes_on(request, slug, pk):
    """Tick the teams of a round that go on to the next one. The teams see it on their own page as soon as it is saved."""
    choice = _to_choose_from(request, slug, pk)
    round_, rows, following = choice.round, choice.rows, rubric.next_round(choice.round)
    if request.method == "POST":
        ticked = _ids(request.POST.getlist("advance"))
        teams = [row.team for row in rows if row.team.pk in ticked]
        if teams:
            rubric.decide(round_, [row.team for row in rows], teams, by=request.user)
            messages.success(request, f"{len(teams)} of {len(rows)} teams go on to {following.name}. The teams see it on their own page.")
            return redirect("event_who_goes_where", slug) if round_.event.has("rooms") else redirect(_judges_in(following))  # who marks them there?
        messages.error(request, "Tick the teams that go on first.")
    return render(request, "judging/who_goes_on.html", {
        "event": round_.event, "round": round_, "next_round": following, "choice": choice, "rows": rows, "missing": what_is_missing([round_])})


@never_cache
@login_required
def who_goes_on_file(request, slug, pk):
    """The same teams as an Excel file. The page sends along which teams are ticked and which ones it shows, and nothing of that is
    saved. Without these the file has all the teams, as it was decided."""
    choice = _to_choose_from(request, slug, pk)
    ticked, only = (_ids(request.POST[name].split(",")) if name in request.POST else None for name in ("ticked", "only"))
    return download(*going_on_file(choice, choice.ticked if ticked is None else ticked, request.user, only=only))
