"""The overview of a hackathon, which shows how far everything is, and the buttons on it."""

from collections import defaultdict
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.text import capfirst
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.models import EventJob
from access.rules import Rights, is_admin
from access.selectors import event_for, requests_to_answer
from access.services import give_job
from judging import allocation, rubric, services as marking
from judging.models import Assignment
from judging.rooms import put_in_room, why_not_move
from people.finder import find
from spreadsheets.writing import download
from teams.selectors import not_in_a_team
from uploads.forms import UploadForm

from . import services
from .exports import credentials_file
from .forms import AllocateForm, CredentialsForm, MoveTeamForm, RandomForm
from .pages import hackathon_for


@never_cache
@login_required
def dashboard(request, slug):
    event = event_for(request.user, slug)
    if not event.is_hackathon:
        return redirect("event_home", slug)
    rooms = list(event.rooms.annotate(team_count=Count("teams")).order_by("block", "floor", "name"))
    teams = event.teams.select_related("room", "mentor").annotate(size=Count("members", distinct=True)).order_by("room__name", "name")
    sheets = list(Assignment.objects.filter(round__event=event).select_related("faculty__person", "team__room", "round")
                  .order_by("faculty__person__full_name"))
    judges = event.jobs.judges().select_related("person").annotate(
        total=Count("assignments"), done=Count("assignments", filter=Q(assignments__submitted_at__isnull=False)))
    passwords_end = timezone.localtime(max(event.ends_at, timezone.now()) + timedelta(days=2))
    return render(request, "hackathon/dashboard.html", {
        "event": event, "is_admin": is_admin(request.user), "can": Rights(request.user, event), "eliminating": rubric.eliminating(event),
        "students": event.registrations.with_a_place().count(), "without_team": not_in_a_team(event).count(),
        "teams": teams, "teams_without_room": teams.filter(room=None).count(), "rooms": rooms,
        "faculty": judges.order_by("person__full_name"), "organisers": event.jobs.organisers().select_related("person"),
        "rounds": _who_marks_where(event, rooms, sheets), "allocated": len(sheets), "submitted": sum(1 for sheet in sheets if sheet.submitted_at),
        "warnings": allocation.two_rooms(event) + allocation.not_theirs_any_more(event),
        "pending_requests": requests_to_answer(request.user).waiting().count(),
        "upload_form": UploadForm(), "allocate_form": AllocateForm(event=event), "random_form": RandomForm(event=event),
        "credentials_form": CredentialsForm(initial={"expires_at": passwords_end.strftime("%Y-%m-%dT%H:%M")}),
    })


def _who_marks_where(event, rooms, sheets) -> list[tuple]:
    """For each round: [(a room, [(who judges there, [how many of their teams they are done with, how many they have])])], and
    the same for the teams that have no room."""
    found = defaultdict(lambda: defaultdict(dict))  # round, room, judge
    for sheet in sheets:
        done_and_all = found[sheet.round_id][sheet.team.room_id].setdefault(sheet.faculty, [0, 0])
        done_and_all[0] += bool(sheet.submitted_at)
        done_and_all[1] += 1

    def judges_in(round_, room_id):
        return sorted(found[round_.pk][room_id].items(), key=lambda pair: pair[0].person.display_name)

    return [(round_, [(room, judges_in(round_, room.pk)) for room in rooms], judges_in(round_, None))
            for round_ in event.rounds.prefetch_related("criteria")]


# --- The buttons on it ----------------------------------------------------------------------------------


@login_required
@require_POST
def allocate(request, slug):
    """One faculty member marks every team of a room in a round, or none of them any more."""
    event = hackathon_for(request, slug, "edit_allocations", "judges")
    form = AllocateForm(request.POST, event=event)
    if not form.is_valid():
        messages.error(request, "Choose a round, a faculty member and a room.")
        return redirect("hackathon_dashboard", slug)
    round_, judge, room = (form.cleaned_data[box] for box in ("round", "faculty", "room"))
    if request.POST.get("action") == "remove":
        removed, kept = allocation.take_away(round_.assignments.filter(faculty=judge, team__room=room))
        messages.success(request, f"Removed {judge} from {room.name} in {round_} ({removed} team(s)).")
        if kept:
            messages.warning(request, f"{kept} allocation(s) already have marks, so they were kept. An admin can remove them.")
    elif not (teams := list(room.teams.select_related("room"))):
        messages.warning(request, f"{room.name} has no teams yet. Allocate again after adding them.")
    else:
        try:
            made, refused = allocation.give_teams(round_, [judge], teams)
        except allocation.AllocationError as why:
            messages.error(request, str(why))
        else:
            messages.success(request, f"{judge} judges {room.name} in {round_}: {made} new team(s).")
            for one in refused:
                messages.warning(request, str(one))
    return redirect("hackathon_dashboard", slug)


ROUND_ACTIONS = {  # {the word in the address: (the right that it needs, what it does, what the page says then)}
    "open": ("edit_rounds", marking.open_round_now, "{} is open for marking now."),
    "close": ("edit_rounds", marking.close_round_now, "{} is closed. Faculty can no longer change marks."),
    "publish": ("publish", marking.show_marks, "Results for {} published: each team sees its own marks."),
    "unpublish": ("publish", marking.hide_marks, "Results for {} hidden again."),
}


@login_required
@require_POST
def round_action(request, slug, pk, action):
    if action not in ROUND_ACTIONS:
        raise Http404
    right, do, said = ROUND_ACTIONS[action]
    round_ = get_object_or_404(hackathon_for(request, slug, right, "judges").rounds, pk=pk)
    do(round_)
    messages.success(request, said.format(round_))
    return redirect("hackathon_dashboard", slug)


@login_required
@require_POST
def move_team(request, slug, pk):
    event = hackathon_for(request, slug, "edit_teams", "rooms")
    team, form = get_object_or_404(event.teams, pk=pk), MoveTeamForm(request.POST, event=event)
    if form.is_valid():
        room = form.cleaned_data["room"]
        reasons = why_not_move([team], room) if room and room.pk != team.room_id else []
        for why in reasons:
            messages.error(request, f"{team.name} not moved: {why}")
        if not reasons:
            put_in_room(team, room)
            messages.success(request, f"{team.name} is now in {room.name if room else 'no room'}.")
    return redirect("hackathon_dashboard", slug)


@login_required
@require_POST
def logins(request, slug):
    """An Excel file with a new temporary password for everyone who marks or mentors here and, for an admin, everyone who helps."""
    event = hackathon_for(request, slug, "make_logins", "judges")
    form = CredentialsForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Choose who gets passwords and when they stop working.")
    elif form.cleaned_data["expires_at"] <= timezone.now():
        messages.error(request, "Choose an expiry time in the future.")
    elif issued := services.issue_credentials(event, form.cleaned_data["expires_at"], form.cleaned_data["which"], by=request.user):
        return download(*credentials_file(event, issued, request.user))
    else:
        messages.info(request, "Everyone already has a password. Choose \"Everyone\" to make new temporary ones.")
    return redirect("hackathon_dashboard", slug)


@login_required
@require_POST
def add_faculty(request, slug):
    """Someone who has an account already judges here from now on. They are found by their email or employee ID."""
    event = hackathon_for(request, slug, "add_judges", "judges")
    typed = request.POST.get("who", "").strip()
    match = find(email=typed) if "@" in typed else find(employee_id=typed, login_id=typed)
    if match.person:
        _, is_new_here = give_job(event, match.person, EventJob.Job.JUDGE, by=request.user)
        messages.success(request, f"{match.person.display_name} {'added to' if is_new_here else 'is already on'} this event's faculty.")
    elif match.problem:
        messages.error(request, f"{capfirst(match.problem)}.")
    else:
        messages.error(request, f"Nobody on the portal matches \"{typed}\". Upload them in the faculty Excel, or ask them to register as faculty.")
    return redirect("hackathon_dashboard", slug)
