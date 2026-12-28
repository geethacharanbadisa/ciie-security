"""The judging of a hackathon: its rounds with their rubric, which faculty mark which teams, all the marks, and which teams go on to
the next round. Every organiser can open the rounds and the allocations; each change needs a right of its own (access/parts.py).

The same pages of the other kinds of event are in judging/manage_views.py.
"""

from collections import defaultdict
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.rules import Rights, is_admin
from access.selectors import event_for
from judging import allocation, rubric, services
from judging.models import Assignment, Round
from ops.confirm import typed_the_phrase
from ops.moments import in_words
from ops.words import counted
from teams.models import team_number_order

from .forms import CriterionFormSet, RandomForm, RoundForm
from .pages import Row, address, hackathon_for, one_of, show, show_form, show_list, ticked

# --- Rounds and rubric ----------------------------------------------------------------------------------


@never_cache
@login_required
def rounds(request, slug):
    event = event_for(request.user, slug, block="judges")
    if not event.is_hackathon:
        return redirect("event_rounds", slug)
    rights = Rights(request.user, event)
    can_edit, can_settings = rights.can("edit_rounds"), rights.can("manage_fields")
    rows = [
        Row([round_.name, in_words(round_.opens_at) if round_.opens_at else "—", in_words(round_.closes_at) if round_.closes_at else "—",
             round_.state, ", ".join(f"{c.label} /{c.max_marks.normalize():f}" for c in round_.criteria.all()) or "no rubric yet"],
            edit=address(event, "round_edit", round_.pk) if can_edit else None)
        for round_ in event.rounds.prefetch_related("criteria")
    ]
    return show_list(request, event, "rounds", "Rounds and rubric", ["Round", "Opens", "Closes", "State", "Rubric"], rows,
                     add_url=address(event, "round_add") if can_edit else "", add_label="Add a round",
                     intro="Each round's criteria, descriptors and advancement rule are on its page. Bands, red flags, weights and "
                           f"recommendations: {'use the Rubric settings button.' if can_settings else 'see Rubric settings.'}",
                     extra_url=reverse("rubric_settings", args=[slug]) if can_settings else "", extra_label="Rubric settings")


@never_cache
@login_required
def round_edit(request, slug, pk=None):
    """A round and its rubric, which nobody changes any more once marks are given (an admin can unlock it)."""
    event = event_for(request.user, slug, "edit_rounds", "judges")
    if not event.is_hackathon:
        return redirect("event_round", slug, pk) if pk else redirect("event_round_add", slug)
    round_ = get_object_or_404(event.rounds, pk=pk) if pk else None
    if round_ and request.POST.get("action") == "unlock":
        return _unlock(request, round_)
    rights = Rights(request.user, event)
    can_rubric, locked = rights.can("manage_fields"), round_ is not None and rubric.is_locked(round_)
    for_rubric = can_rubric and not locked
    form = RoundForm(request.POST or None, instance=round_, event=event, for_rubric=for_rubric, releases=rights.can("publish"),
                     initial=None if round_ else {"position": event.rounds.count() + 1})
    formset = CriterionFormSet(request.POST if request.method == "POST" and for_rubric else None, instance=round_ or Round(event=event), prefix="c")
    if not for_rubric:
        for box in [box for criterion in formset for box in criterion.fields.values()]:
            box.disabled = True
    if request.method == "POST" and form.is_valid() and (not for_rubric or formset.is_valid()):
        saved = form.save(commit=False)
        try:
            services.save_round(saved, formset if for_rubric else None, total_by_hand=True)
        except IntegrityError:
            form.add_error("position", "Another round already has this number.")
        else:
            messages.success(request, f"Saved {saved.name}.")
            for problem in filter(None, (rubric.total_problem(saved), rubric.weights_problem(event))):
                messages.warning(request, problem)
            return redirect("hackathon_manage_rounds", slug)
    return show_form(request, event, "rounds", f"Edit {round_.name}" if round_ else "Add a round", [form], back=address(event, "rounds"),
                     template="hackathon/round.html", delete_url=address(event, "round_delete", round_.pk) if round_ else "",
                     formset=formset, locked=locked, can_rubric=can_rubric, round_total=round_.total_marks if round_ else 100)


def _unlock(request, round_):
    if not is_admin(request.user):
        raise PermissionDenied
    if request.POST.get("confirm") == "1":
        services.unlock_sheet(round_)
        messages.warning(request, f"The rubric for {round_.name} is unlocked. Changing it changes how existing marks read.")
    else:
        messages.error(request, "Tick the box to confirm unlocking a rubric that already has marks.")
    return redirect("hackathon_manage_round_edit", round_.event.slug, round_.pk)


@login_required
@require_POST
def round_delete(request, slug, pk):
    event = hackathon_for(request, slug, "edit_rounds", "judges")
    if not services.delete_round(get_object_or_404(event.rounds, pk=pk)):
        messages.error(request, "Faculty are allocated in this round. Remove the allocations first.")
        return redirect("hackathon_manage_round_edit", slug, pk)
    messages.success(request, "Round deleted.")
    return redirect("hackathon_manage_rounds", slug)


# --- Which faculty mark which teams ---------------------------------------------------------------------


@never_cache
@login_required
def allocations(request, slug):
    event = event_for(request.user, slug, block="judges")
    if not event.is_hackathon:
        return redirect("event_judges", slug)
    can_edit = Rights(request.user, event).can("edit_allocations")
    sheets = (Assignment.objects.filter(round__event=event).select_related("round", "team__room", "faculty__person")
              .annotate(marks=Count("scores")).order_by("round__position", "team__room__name", "faculty__person__full_name", "team__name"))
    rows = [
        Row([sheet.round.name, sheet.team.room.name if sheet.team.room else "—", sheet.faculty.person.display_name, sheet.team.name,
             sheet.get_source_display(), "Submitted" if sheet.submitted_at else "Has marks" if sheet.marks else "No marks yet"],
            delete=address(event, "allocation_delete", sheet.pk) if can_edit else None)
        for sheet in sheets
    ]
    return show_list(request, event, "allocations", "Allocations", ["Round", "Room", "Faculty", "Team", "How", "Marks"], rows,
                     intro="Allocate automatically (juries, and how many teams each), or pick faculty and their teams yourself. "
                           "Remove single allocations in the list below.",
                     danger_url=address(event, "allocations_clear") if can_edit and rows else "", danger_label="Remove all allocations",
                     **(_ways_to_allocate(event) if can_edit else {}))


def _ways_to_allocate(event) -> dict:
    """What stands above the list for whoever may change it: by chance, or by hand from the teams of each room."""
    in_room, rounds = defaultdict(list), list(event.rounds.all())
    for team in sorted(event.teams.select_related("room"), key=team_number_order):
        in_room[team.room].append(team)
    return {
        "top_template": "hackathon/_allocate_teams.html", "alloc_rounds": rounds,
        "random_form": RandomForm(event=event, initial={"every_round": True, "round": rounds[0] if rounds else None}),
        "alloc_faculty": list(event.jobs.judges().active().select_related("person")),
        "alloc_rooms": sorted(in_room.items(), key=lambda pair: (pair[0] is None, pair[0].name if pair[0] else "")),
    }


@login_required
@require_POST
def allocate_teams(request, slug):
    """By hand: every ticked faculty member judges every ticked team, all of them in one room, in one round or in every round."""
    event = hackathon_for(request, slug, "edit_allocations", "judges")
    judges = ticked(request, event.jobs.judges().active().select_related("person"), "faculty")
    teams = ticked(request, event.teams.select_related("room"), "teams")
    every_round, round_ = request.POST.get("rounds") == "all", one_of(event.rounds, request.POST.get("round"))
    if round_ is None and not every_round:
        messages.error(request, "Choose a round.")
        return redirect("hackathon_manage_allocations", slug)
    made, refused = 0, []
    try:
        with transaction.atomic():  # every round or none
            for one in event.rounds.all() if every_round else [round_]:
                given, not_given = allocation.give_teams(one, judges, teams)
                made += given
                refused += [f"{one}: {why}" if every_round else str(why) for why in not_given]
    except allocation.AllocationError as why:
        messages.error(request, f"Nothing was allocated. {why}" if every_round else str(why))
        return redirect("hackathon_manage_allocations", slug)
    where = "every round (the same jury and room)" if every_round else str(round_)
    messages.success(request, f"{counted(made, 'allocation')} made in {where}: {len(judges)} faculty × {counted(len(teams), 'team')}.")
    for why in refused:
        messages.warning(request, why)
    return redirect("hackathon_manage_allocations", slug)


@login_required
@require_POST
def random_allocate(request, slug):
    """By chance: the faculty in juries, and the teams shared out among them. Or the same as in another round."""
    event = hackathon_for(request, slug, "edit_allocations", "judges")
    form = RandomForm(request.POST, event=event)
    if not form.is_valid():
        messages.error(request, "Choose a round and how many faculty per team.")
        return redirect("hackathon_dashboard", slug)
    wanted = form.cleaned_data
    round_, copy_from = wanted["round"], wanted["copy_from"]
    if copy_from == round_:
        messages.error(request, "Choose a different round to copy from.")
        return redirect("hackathon_dashboard", slug)
    back = "hackathon_manage_allocations" if request.POST.get("back") == "allocations" else "hackathon_dashboard"
    judges = event.jobs.judges().active().count()
    if not judges:
        messages.error(request, "Add faculty first.")
        return redirect(back, slug)
    if copy_from:
        messages.success(request, f"{allocation.copy_teams(copy_from, round_)} allocation(s) made in {round_}.")
    else:
        others = list(event.rounds.exclude(pk=round_.pk)) if wanted["every_round"] else []
        shared = allocation.share_out([round_, *others], min(wanted["per_team"], judges), in_groups=True, most=wanted["teams_per_jury"],
                                      again=not wanted["only_unallocated"])
        where = "every round (the same juries and teams)" if wanted["every_round"] else str(round_)
        messages.success(request, f"{shared.given} allocation(s) made in {where}.")
        for note in _what_to_know(shared, wanted):
            messages.warning(request, note)
    if back == "hackathon_manage_allocations":
        return redirect(back, slug)
    messages.info(request, "Next: assign rooms.")
    return redirect(f"{reverse('hackathon_rooms_plan', args=[slug])}?round={round_.pk}")


def _what_to_know(shared, wanted) -> list[str]:
    """What an organiser should know after the teams were shared out among the juries."""
    juries, size, most = len(shared.groups), wanted["per_team"], wanted["teams_per_jury"]
    notes, bigger = [], [jury for jury in shared.groups if len(jury) > size]
    if not shared.given and not shared.short:
        notes.append("Every team already has faculty in this round.")
    if bigger:
        notes.append(f"{sum(map(len, shared.groups))} faculty don't split evenly into juries of {size}, so "
                     f"{counted(len(bigger), 'jury has', 'juries have')} {max(map(len, bigger))}.")
    if shared.idle:
        notes.append(f"{counted(len(shared.idle), 'jury', 'juries')} got no teams: there are enough juries already.")
    if shared.short:
        why = f"{counted(juries, 'jury', 'juries')} × {most} teams isn't enough" if most else "nobody may judge them"
        notes.append(f"{len(shared.short)} team(s) not allocated: {why}. Left: {', '.join(team.name for team in shared.short)}.")
    return notes + [str(refused) for refused in shared.refused]


@login_required
@require_POST
def allocation_delete(request, slug, pk):
    event = hackathon_for(request, slug, "edit_allocations", "judges")
    sheet = Assignment.objects.filter(pk=pk, round__event=event)
    if not sheet:
        raise Http404
    removed, _ = allocation.take_away(sheet, with_marks=Rights(request.user, event).can("change_marks"))
    if removed:
        messages.success(request, "Allocation removed.")
    else:
        messages.error(request, "This allocation has marks. Only someone allowed to change marks can remove it.")
    return redirect("hackathon_manage_allocations", slug)


@never_cache
@login_required
def allocations_clear(request, slug):
    """Take away every allocation of the event, after typing a phrase. Those with marks stay, unless someone who may change marks
    says otherwise."""
    event = hackathon_for(request, slug, "edit_allocations", "judges")
    can_marks, sheets = Rights(request.user, event).can("change_marks"), Assignment.objects.filter(round__event=event)
    if request.method == "POST" and typed_the_phrase(request):
        removed, kept = allocation.take_away(sheets, with_marks=can_marks and request.POST.get("include_marked") == "1")
        messages.success(request, f"{counted(removed, 'allocation')} removed." + (f" {kept} with marks were kept." if kept else ""))
        return redirect("hackathon_manage_allocations", slug)
    begun = sheets.begun().count()
    return show(request, "hackathon/clear_allocations.html", event, "allocations", title="Remove all allocations",
                back=address(event, "allocations"), marked=begun, unmarked=sheets.count() - begun, can_marks=can_marks)


# --- The marks, and who goes on -------------------------------------------------------------------------


@never_cache
@login_required
def marks(request, slug):
    """Every mark of every faculty member, each with a link to change it."""
    event = event_for(request.user, slug, "see_marks", "judges")
    if not event.is_hackathon:
        return redirect("event_marks", slug)
    rounds = []
    for round_ in event.rounds.prefetch_related("criteria"):
        criteria, rows = list(round_.criteria.all()), []
        sheets = round_.assignments.select_related("faculty__person", "team__room").prefetch_related("scores")
        for sheet in sheets.order_by("team__room__name", "team__name", "faculty__person__full_name"):
            given = {score.criterion_id: score.marks for score in sheet.scores.all()}
            rows.append((sheet, [given.get(criterion.pk) for criterion in criteria], sum(given.values(), Decimal(0)) if given else None))
        rounds.append((round_, criteria, rows))
    return render(request, "hackathon/marks.html", {"event": event, "rounds": rounds, "can": Rights(request.user, event)})


@never_cache
@login_required
def advance_teams(request, slug, pk):
    """An admin says which teams go on from a round. The page shows the score of each and what the rule of the round says, and has
    ticked those already."""
    event = event_for(request.user, slug, block="rounds")
    if not event.is_hackathon:
        return redirect("event_who_goes_on", slug, pk)
    if not is_admin(request.user):
        raise PermissionDenied
    round_, eliminating = get_object_or_404(event.rounds, pk=pk), rubric.eliminating(event)
    marked = rubric.eligible_teams(round_).filter(assignments__round=round_).distinct().order_by("name")
    if request.method == "POST":
        if not eliminating:
            messages.error(request, "Teams aren't eliminated at this event: every team goes through every round. "
                                    "Turn elimination on in Rubric settings first.")
        elif not request.POST.get("confirm"):
            messages.error(request, "Tick the box to confirm the teams that go on.")
        else:
            teams, chosen = list(marked), set(request.POST.getlist("advance"))
            going_on = [team for team in teams if str(team.pk) in chosen]
            rubric.decide(round_, teams, going_on, by=request.user)
            messages.success(request, f"{len(going_on)} of {len(teams)} teams go on from {round_.name}.")
        return redirect("hackathon_advance", slug, pk)
    rows = sorted((_how_a_team_did(round_, team) for team in marked), key=lambda row: -(row["score"]["total"] if row["score"] else -1))
    sheets = round_.assignments.aggregate(all=Count("pk"), submitted=Count("submitted_at"))
    return render(request, "hackathon/advance.html", {
        "event": event, "round": round_, "rows": rows, "next_round": rubric.next_round(round_), "submitted": sheets["submitted"],
        "total": sheets["all"], "eliminating": eliminating,
    })


def _how_a_team_did(round_, team) -> dict:
    score, decided, key = rubric.team_score(round_, team), rubric.outcome(round_, team), round_.key_criterion
    meets, why = rubric.meets_rule(round_, score)
    return {
        "team": team, "score": score, "meets": meets, "why": why, "override": bool(score and score["override"]), "decided": decided,
        "checked": decided.advanced if decided else meets,
        "key_band": rubric.band_for(round_.event, score["criteria"].get(key.pk), key.max_marks) if score and key else "",
    }
