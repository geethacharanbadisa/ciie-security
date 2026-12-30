"""What happens in the rooms, floor by floor: which teams and judges are in each, whether the judges are here, and how far the
marking is. Volunteers see only the rooms that they look after, and nobody sees marks here: only whose are in and whose are missing.

Who of the students came is in the module attendance.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.text import capfirst
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.models import EventJob
from access.parts import RUN_EVENT
from access.rules import Rights, must
from access.selectors import event_for, volunteer_rooms
from attendance.selectors import open_links
from events.models import Event
from helpdesk.selectors import ANSWERS
from judging.models import Assignment
from judging.selectors import chosen_round
from people.navigation import next_page
from programme.selectors import today_at
from spreadsheets.writing import download
from teams.models import room_order
from teams.selectors import floor_name

from . import services
from .by_floor import floors
from .exports import floors_file, judges_here_file
from .models import Attendance


def _with_rooms(slug):
    """An event with rooms. Volunteers come here too, so each page asks for the right that it needs."""
    return get_object_or_404(Event.objects.with_block("rooms"), slug=slug)


def _the_one(rows, number):
    """The row with this number, as a box says it."""
    if not (number and number.isdecimal()):
        raise Http404
    return get_object_or_404(rows, pk=number)


# --- The rooms ------------------------------------------------------------------------------------------


def _on_the_page(request, event) -> dict:
    """The rooms that this person sees, for the round and the floor that they chose."""
    rights, rounds = Rights(request.user, event), list(event.rounds.all())
    round_, theirs = chosen_round(rounds, request.GET.get("round")), volunteer_rooms(rights)  # None: every room
    rooms = sorted(event.rooms.all() if theirs is None else event.rooms.filter(pk__in=theirs), key=room_order)
    every_floor = list(dict.fromkeys(room.on_floor for room in rooms))
    chosen = next((one for one in every_floor if one == (request.GET.get("block", ""), request.GET.get("floor", ""))), None)
    by_floor, without_a_room = floors(event, round_, chosen, room_ids=theirs)
    return {
        "event": event, "round": round_, "rounds": rounds, "floors": by_floor, "chosen": chosen, "mine": theirs is not None,
        "every_floor": [(capfirst(floor_name(one, rooms)), *one, one == chosen) for one in every_floor],
        "without_a_room": without_a_room if theirs is None and chosen is None else [],
        "open_links": open_links(request.user, event), "is_organiser": rights.can(RUN_EVENT), "can_floors": rights.can("see_floors"),
        "can_note_judges": rights.can("judge_attendance"), "can_progress": rights.can("see_progress"),
        "sees_every_call": event.has("help") and rights.can(ANSWERS),
    }


def _show(request, event):
    page = _on_the_page(request, event)
    if request.GET.get("print"):
        return render(request, "hackathon/floors_print.html", {**page, "printed_at": timezone.now()})
    return render(request, "hackathon/floors.html", {**page, "today": today_at(event, only_news=True) if page["mine"] else None})


@never_cache
@login_required
def by_floor(request, slug):
    return _show(request, event_for(request.user, slug, "see_floors", "rooms"))


@login_required
def by_floor_export(request, slug):
    event = event_for(request.user, slug, "see_floors", "rooms")
    page = _on_the_page(request, event)
    return download(*floors_file(event, page["floors"], with_progress=page["can_progress"]))


@never_cache
@login_required
def volunteer_today(request, slug):
    """Where a volunteer starts: the rooms that they look after."""
    event = _with_rooms(slug)
    rights = Rights(request.user, event)
    if not rights.is_admin and EventJob.Job.VOLUNTEER not in rights.jobs:
        raise PermissionDenied
    if rights.can(RUN_EVENT):
        return redirect("hackathon_floors", slug)  # organisers see every room
    return _show(request, event)


# --- Whether the judges are here ------------------------------------------------------------------------


def _must_look_after(user, round_, judge) -> None:
    """Volunteers note only the judges in their rooms."""
    must(user, "judge_attendance", round_.event)
    rooms = volunteer_rooms(Rights(user, round_.event))
    if rooms is not None and not round_.assignments.filter(faculty=judge, team__room_id__in=rooms).exists():
        raise PermissionDenied


def _back_to_the_rooms(request, round_):
    return redirect(next_page(request) or f"{reverse('hackathon_floors', args=[round_.event.slug])}?round={round_.pk}")


@login_required
@require_POST
def attendance_mark(request, slug):
    event = _with_rooms(slug)
    round_, judge = _the_one(event.rounds, request.POST.get("round")), _the_one(event.jobs.judges(), request.POST.get("faculty"))
    _must_look_after(request.user, round_, judge)
    here = request.POST.get("present") == "1"
    services.mark_attendance(round_, request.user, here, faculty=judge)
    messages.success(request, f"{judge} is {'here' if here else 'not here'}.")
    return _back_to_the_rooms(request, round_)


@login_required
@require_POST
def attendance_undo(request, slug, pk):
    mark = get_object_or_404(Attendance.objects.select_related("round__event"), pk=pk, round__event=_with_rooms(slug), team=None)
    _must_look_after(request.user, mark.round, mark.faculty)
    try:
        services.undo_attendance(mark, request.user, request.POST.get("reason", ""))
    except ValidationError as why:
        messages.error(request, " ".join(why.messages))
    else:
        messages.success(request, f"Nothing is noted about {mark.faculty} any more.")
    return _back_to_the_rooms(request, mark.round)


@login_required
def attendance_export(request, slug):
    event = _with_rooms(slug)
    rights = Rights(request.user, event)
    if not (rights.can("take_attendance") or rights.can("judge_attendance") or rights.can("download")):
        raise PermissionDenied
    marks = Attendance.objects.filter(round__event=event, team=None).select_related(
        "round", "faculty__person", "marked_by", "undone_by").order_by("round__position", "marked_at")
    rooms = volunteer_rooms(rights)
    if rooms is not None:  # only the judges there
        judging = set(Assignment.objects.filter(round__event=event, team__room_id__in=rooms).values_list("round_id", "faculty_id"))
        marks = [mark for mark in marks if (mark.round_id, mark.faculty_id) in judging]
    return download(*judges_here_file(event, marks))
