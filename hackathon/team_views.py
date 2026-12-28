"""The teams and the rooms of a hackathon: both lists, changing or deleting one, who is in no team yet, and rooms for all teams at
once. Every organiser can open them; each change needs a right of its own (access/parts.py).

The teams and rooms of the other kinds of event are in teams/manage_views.py.
"""

from copy import copy

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Prefetch
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.rules import Rights, is_admin
from access.selectors import event_for
from attendance.services import AttendanceError, delete_room
from judging import allocation
from judging.rooms import apply_plan, move_group, plan_rooms, save_team, why_not_move
from judging.selectors import chosen_round
from ops.words import counted
from registrations.selectors import everyone_at
from teams import services
from teams.models import Team
from teams.selectors import locked_reason, made_up_teams, not_in_a_team, rules_of, size_limits, teams_in_order, teams_with_people

from .forms import HackathonRoomForm, HackathonTeamForm
from .pages import ForTicked, Row, address, hackathon_for, one_of, show, show_form, show_list, the_one, ticked


def _to_the_rest(slug) -> str:
    """The part of the Teams page that lists who is in no team."""
    return reverse("hackathon_manage_teams", args=[slug]) + "#not-in-a-team"


# --- Teams ----------------------------------------------------------------------------------------------


@never_cache
@login_required
def teams(request, slug):
    event = event_for(request.user, slug, block="teams")
    if not event.is_hackathon:
        return redirect("event_teams", slug)
    rights, (low, high) = Rights(request.user, event), size_limits(event)
    can_edit, rows = rights.can("edit_teams"), []
    for team in teams_with_people(event):
        members = team.members.all()
        rows.append({
            "team": team, "size": len(members), "edit": address(event, "team_edit", team.pk) if can_edit else None,
            "members": ", ".join(("★ " if m.is_leader else "") + m.registration.person.display_name for m in members) or "no members yet",
        })
    actions = [("room", "Move to a room", "")] if event.has("rooms") else []
    actions += [("delete", "Delete", "Delete the N ticked teams? Their members go to Not in a team.")]
    rooms_to_choose = list(event.rooms.all()) if event.has("rooms") else None
    return show(
        request, "hackathon/teams.html", event, "teams", title="Teams", rows=rows, can_edit=can_edit, low=low, high=high,
        free=list(not_in_a_team(event)), teams_for_choice=[(row["team"], row["size"]) for row in rows],
        locked_reason=locked_reason(event), rules=rules_of(event),
        bulk=ForTicked(address(event, "teams_bulk"), actions, rooms=rooms_to_choose) if can_edit else None,
        add_url=address(event, "team_add") if can_edit else "",
        import_url=f"{reverse('upload_start', args=[slug])}?kind=teams" if event.has("excel") and rights.can("import") else "",
    )


@never_cache
@login_required
def add_to_team(request, slug):
    """Students who are in no team yet: into a team or a new one, the ticked ones of the Teams page or one at a time."""
    event = hackathon_for(request, slug, "edit_teams", "teams")
    chosen = ticked(request, not_in_a_team(event), "r")
    if request.method == "POST":
        try:
            team = services.add_to_team(event, chosen, one_of(event.teams, request.POST.get("team")), request.POST.get("new_name", ""))
        except services.TeamError as why:
            messages.error(request, str(why))
            if request.POST.get("back") == "one" and chosen:
                return redirect(reverse("hackathon_add_to_team", args=[slug]) + "?" + "&".join(f"r={place.pk}" for place in chosen))
        else:
            messages.success(request, f"Added {', '.join(place.person.display_name for place in chosen)} to {team.name}.")
        return redirect(_to_the_rest(slug))
    if not chosen:
        messages.info(request, "Those students are already in teams.")
        return redirect("hackathon_manage_teams", slug)
    low, high = size_limits(event)
    return show(request, "hackathon/add_to_team.html", event, "teams", regs=chosen, low=low, high=high,
                teams_for_choice=[(team, team.size) for team in teams_in_order(event)])


@login_required
@require_POST
def teams_lock(request, slug):
    """An admin says whether students can make their own teams. They can't any more once faculty are allocated, whatever is said
    here."""
    event = hackathon_for(request, slug, block="teams")
    if not is_admin(request.user):
        raise PermissionDenied
    rules = services.set_rules(event, people_make_teams=request.POST.get("open") == "1")
    messages.success(request, "Students can form their own teams again." if rules.people_make_teams
                     else "Teams are locked: students can no longer create teams or change their members.")
    return redirect("hackathon_manage_teams", slug)


@never_cache
@login_required
def one_person_teams(request, slug):
    """An admin takes the teams of one apart that older Excel sheets made up, named after their only member. The page shows first
    what would happen: a team with allocations, marks or attendance stays."""
    event = hackathon_for(request, slug, block="teams")
    if not is_admin(request.user):
        raise PermissionDenied
    if request.method == "POST":
        if not request.POST.get("confirm"):
            messages.error(request, "Tick the box to confirm.")
            return redirect("hackathon_one_person_teams", slug)
        moved, kept = services.dissolve_made_up_teams(event)
        messages.success(request, f"{counted(moved, 'student')} moved to Not in a team; their made-up teams were deleted."
                         + (f" {counted(len(kept), 'team')} kept (allocations, marks or attendance)." if kept else ""))
        return redirect(_to_the_rest(slug))
    move, kept = made_up_teams(event)
    return show(request, "hackathon/one_person_teams.html", event, "teams", move=move, kept=kept)


@never_cache
@login_required
def team_edit(request, slug, pk=None):
    event = hackathon_for(request, slug, "edit_teams", "teams")
    team = get_object_or_404(event.teams, pk=pk) if pk else None
    if team and request.POST.get("member_action"):
        return _change_members(request, team)
    form = HackathonTeamForm(request.POST or None, instance=copy(team), event=event)
    if request.method == "POST" and form.is_valid():
        try:
            saved = save_team(form.save(commit=False), by=request.user)
        except services.TeamError as why:
            form.add_error(why.box, str(why))
        else:
            if saved.mentor_id and saved.assignments.filter(faculty__person_id=saved.mentor_id).exists():
                messages.warning(request, f"{saved.mentor} mentors this team but is allocated to judge it. Remove that allocation.")
            messages.success(request, f"Saved {saved.name}.")
            return redirect("hackathon_manage_team_edit", slug, saved.pk)
    return show_form(
        request, event, "teams", f"Edit {team.name}" if team else "Add a team", [form], back=address(event, "teams"),
        template="hackathon/team.html", delete_url=address(event, "team_delete", team.pk) if team else "",
        team=team, members=list(team.members.select_related("registration__person")) if team else [],
        free=not_in_a_team(event) if team else [],
    )


def _change_members(request, team):
    action = request.POST["member_action"]
    member = one_of(team.members.select_related("team", "registration__person"), request.POST.get("member"))
    if action == "add":
        _add_member(request, team)
    elif member is None:
        messages.info(request, "They aren't in this team any more.")
    elif action == "leader":
        services.make_leader(member)
        messages.success(request, f"{member.registration.person.display_name} is now the team leader.")
    else:
        services.leave(member.registration)
        messages.success(request, "Member removed from the team.")
    return redirect("hackathon_manage_team_edit", team.event.slug, team.pk)


def _add_member(request, team) -> None:
    place = the_one(everyone_at(team.event), request.POST.get("registration"))
    try:
        services.join(place, team)
    except services.TeamError as why:
        messages.error(request, str(why))
    else:
        messages.success(request, f"{place.person.display_name} added.")


@login_required
@require_POST
def team_delete(request, slug, pk):
    event = hackathon_for(request, slug, "edit_teams", "teams")
    team = get_object_or_404(event.teams, pk=pk)
    gone, _ = services.delete_teams([team])
    if not gone:
        messages.error(request, f"{team.name} has faculty allocated. Remove those allocations first.")
        return redirect("hackathon_manage_team_edit", slug, pk)
    messages.success(request, "Team deleted. Its members are now without a team.")
    return redirect("hackathon_manage_teams", slug)


@login_required
@require_POST
def teams_bulk(request, slug):
    event = hackathon_for(request, slug, "edit_teams", "teams")
    chosen, action = ticked(request, event.teams), request.POST.get("do")
    if not chosen:
        messages.error(request, "Tick at least one team.")
    elif action == "delete":
        gone, kept = services.delete_teams(chosen)
        messages.success(request, f"{counted(len(gone), 'team')} deleted. Their students are under Not in a team.")
        for team in kept:
            messages.warning(request, f"{team.name} has faculty allocated, so it was kept. Remove its allocations first.")
    elif action == "room":
        _move(request, chosen, one_of(event.rooms, request.POST.get("room")))
    else:
        raise Http404
    return redirect("hackathon_manage_teams", slug)


def _move(request, chosen, room) -> None:
    if room is None:
        messages.error(request, "Choose a room.")
    elif reasons := why_not_move(chosen, room):
        for why in reasons:
            messages.error(request, why)
    else:
        services.move_to_room(chosen, room)
        messages.success(request, f"{counted(len(chosen), 'team')} moved to {room.name}.")


# --- Rooms ----------------------------------------------------------------------------------------------


@never_cache
@login_required
def rooms(request, slug):
    event = event_for(request.user, slug, block="rooms")
    if not event.is_hackathon:
        return redirect("event_rooms", slug)
    can_edit = Rights(request.user, event).can("edit_teams")
    rows = [Row([room.name, f"{room.many} / {room.capacity or 'no max set'}"], edit=address(event, "room_edit", room.pk) if can_edit else None)
            for room in event.rooms.annotate(many=Count("teams")).order_by("block", "floor", "name")]
    return show_list(request, event, "rooms", "Rooms", ["Room", "Teams / max capacity"], rows,
                     add_url=address(event, "room_add") if can_edit else "", add_label="Add a room",
                     intro="Give each room's number (like L502: block L, floor 5, room 02) and how many teams fit. "
                           "Rooms can also come from Excel, with a room number column and a capacity column.")


@never_cache
@login_required
def room_edit(request, slug, pk=None):
    event = hackathon_for(request, slug, "edit_teams", "rooms")
    room = get_object_or_404(event.rooms, pk=pk) if pk else None
    form = HackathonRoomForm(request.POST or None, instance=room, event=event)
    if request.method == "POST" and form.is_valid():
        try:
            services.save_room(form.save(commit=False))
        except services.TeamError as why:
            form.add_error(why.box, str(why))
        else:
            messages.success(request, "Room saved.")
            return redirect("hackathon_manage_rooms", slug)
    return show_form(request, event, "rooms", f"Edit {room.name}" if room else "Add a room", [form], back=address(event, "rooms"),
                     delete_url=address(event, "room_delete", room.pk) if room else "")


@login_required
@require_POST
def room_delete(request, slug, pk):
    event = hackathon_for(request, slug, "edit_teams", "rooms")
    try:
        delete_room(get_object_or_404(event.rooms, pk=pk))
    except AttendanceError as why:
        messages.error(request, str(why))
        return redirect("hackathon_manage_room_edit", slug, pk)
    messages.success(request, "Room deleted. Its teams now have no room.")
    return redirect("hackathon_manage_rooms", slug)


@never_cache
@login_required
def rooms_plan(request, slug):
    """Rooms for all the teams of a round at once: first the plan, and nothing is saved until somebody says so. A faculty member's
    teams can also move to another room together."""
    if request.method == "POST":
        return _change_rooms(request, hackathon_for(request, slug, "edit_teams", "rooms"))
    event = hackathon_for(request, slug, block="rooms")
    rounds, rooms = list(event.rounds.all()), event.rooms.prefetch_related(Prefetch("teams", Team.objects.order_by("name")))
    round_ = chosen_round(rounds, request.GET.get("round"))
    return render(request, "hackathon/rooms_plan.html", {
        "event": event, "round": round_, "rounds": rounds, "plan": plan_rooms(round_) if round_ else None,
        "rooms": rooms, "current": [(room, room.teams.all()) for room in rooms],
        "can_edit": Rights(request.user, event).can("edit_teams"), "conflicts": allocation.two_rooms(event),
        "faculty": event.jobs.judges().filter(assignments__round=round_).distinct().select_related("person") if round_ else [],
    })


def _change_rooms(request, event):
    round_ = the_one(event.rounds, request.POST.get("round"))
    try:
        if request.POST.get("action") == "apply":
            messages.success(request, f"Rooms assigned: {apply_plan(round_)} team(s) moved. Each faculty member's teams are in one room.")
        elif request.POST.get("action") == "move_group":
            room = the_one(event.rooms, request.POST.get("room"))
            group = move_group(round_, the_one(event.jobs.judges(), request.POST.get("faculty")), room)
            messages.success(request, f"Moved {group.size} team(s) of {group.who()} to {room.name}.")
    except ValidationError as why:
        for reason in why.messages:
            messages.error(request, reason)
    return redirect(f"{reverse('hackathon_rooms_plan', args=[event.slug])}?round={round_.pk}")
