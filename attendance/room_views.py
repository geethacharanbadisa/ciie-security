"""Attendance room by room, at an event with rooms. An admin opens it for so many minutes, in every room with teams or only in some.
Whoever takes attendance in a room ticks who is there. When the time is up the list is final: admins add whoever came late and
correct it, and everyone else asks them to."""

from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.rules import is_admin
from access.selectors import event_for
from ops.moments import nearby
from ops.words import counted
from people.services import issue_temp_password

from . import services
from .forms import AskForm, LinksForm, TakersForm
from .models import AttendanceList, ChangeRequest
from .selectors import groups_on, in_room_now, may_take, people_on, rooms_with_teams, times_in_rooms, with_presence
from .services import AttendanceError

NEW_PASSWORD_DAYS = 7


def _admins_event(request, slug):
    event = event_for(request.user, slug, block="rooms")
    if not is_admin(request.user):
        raise PermissionDenied
    return event


def _back(request, address):
    """To the page that the button was on, or to this one."""
    page = request.POST.get("next", "")
    return redirect(page if url_has_allowed_host_and_scheme(page, allowed_hosts=None) else address)


def _id(text) -> int:
    """The number that a button or a box sends, or 0, which nothing has."""
    return int(text) if text.isdecimal() else 0


def _ids(texts) -> set[int]:
    return {_id(text) for text in texts}


# --- For admins -------------------------------------------------------------------------------------


@never_cache
@login_required
def classroom_lists(request, slug):
    """Open the attendance, see which rooms are still missing, and answer whoever asks for a change."""
    event = _admins_event(request, slug)
    with_teams = rooms_with_teams(event)
    form = LinksForm(request.POST or None, event=event, with_teams=with_teams)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        made = services.make_links(event, data["rooms"], data["name"], data["opens_at"] or timezone.now(), data["minutes"], by=request.user)
        messages.success(request, _what_happens(made))
        return redirect("classroom_lists", slug)
    times = times_in_rooms(event)
    asked = ChangeRequest.objects.filter(list__event=event, status=ChangeRequest.Status.PENDING)
    return render(request, "attendance/classrooms.html", {
        "event": event, "form": form, "with_teams": with_teams, "alone": [room for room in with_teams if not room.helpers],
        "running": [time for time in times if time.running], "ended": [time for time in times if not time.running],
        "asked": asked.select_related("list__room", "registration__person", "requested_by"), "anyone_came": any(time.here for time in times),
    })


def _what_happens(made) -> str:
    first, rooms = made[0], counted(len(made), "room")
    if first.is_open():
        return f"{first.name} is open in {rooms} until {nearby(first.closes_at)}. The volunteers see it on My events."
    return f"{first.name} opens in {rooms}: {nearby(first.opens_at)}. Then the volunteers see it on My events."


@login_required
@require_POST
def end_lists(request, slug):
    """The time is up in all these classrooms, or it doesn't open there at all."""
    event = _admins_event(request, slug)
    lists = event.attendance_lists.exclude(room=None).filter(pk__in=_ids(request.POST.getlist("list")))
    was_open = any(on.is_open() for on in lists)
    services.end_links(lists)
    messages.success(request, "The time is up in all rooms. It is final now." if was_open else "It doesn't open any more.")
    return redirect("classroom_lists", slug)


@never_cache
@login_required
def classroom_list(request, slug, pk):
    """One classroom: add whoever came late and correct it at any time, or end it early."""
    event = _admins_event(request, slug)
    on = get_object_or_404(event.attendance_lists.exclude(room=None).select_related("room"), pk=pk)
    if request.method == "POST" and not (_change(request, on) and request.headers.get("HX-Request")):
        return _back(request, reverse("classroom_list", args=[slug, pk]))
    # After a tap on a name the page takes only what changed out of this answer.
    groups, came_later = groups_on(on), in_room_now(on).exclude(pk__in=people_on(on).values("pk"))
    asked = on.requests.select_related("registration__person", "requested_by", "list__room")
    return render(request, "attendance/classroom.html", {
        "event": event, "on": on, "groups": groups, "came_later": with_presence(on, came_later),
        "here": sum(group.here for group in groups), "total": sum(group.total for group in groups),
        "link": request.build_absolute_uri(on.get_absolute_url()),
        "asked": [one for one in asked if one.status == one.Status.PENDING], "answered": [one for one in asked if one.status != one.Status.PENDING],
    })


def _change(request, on) -> bool:
    """Whether a name has a tick now, or has none any more."""
    action = request.POST.get("action")
    if action == "end" and on.is_open():
        services.end_link(on)
        messages.success(request, f"The time is up in {on.room.name}. It is final now.")
    elif action in ("present", "absent"):
        registration = get_object_or_404(on.event.registrations.select_related("person"), pk=_id(request.POST.get("registration", "")))
        try:
            presence = services.correct(on, registration, action == "present", by=request.user)
        except AttendanceError as why:
            messages.error(request, str(why))
        else:
            messages.success(request, f"{registration.person.display_name}: {'here' if presence.is_here else 'not here'}.")
            return True
    return False


@login_required
@require_POST
def request_decide(request, slug, pk):
    event = _admins_event(request, slug)
    asked = get_object_or_404(ChangeRequest.objects.select_related("list__room", "registration__person", "requested_by"), pk=pk, list__event=event)
    is_yes = request.POST.get("decision") == "approve"
    try:
        services.decide(asked, is_yes, request.POST.get("note", ""), by=request.user)
    except AttendanceError as why:
        messages.error(request, str(why))
    else:
        messages.success(request, f"{'Done' if is_yes else 'Nothing changes'} for {asked.registration.person.display_name}. "
                                  f"{asked.requested_by.display_name} sees your answer.")
    return _back(request, reverse("classroom_lists", args=[slug]))


@never_cache
@login_required
def takers(request, slug):
    """Logins for people who take attendance and have no account: new ones, or a new password for one of them."""
    event = _admins_event(request, slug)
    is_reset = request.POST.get("action") == "reset"
    form, made = TakersForm(None if is_reset else request.POST or None, event=event), []
    if is_reset:
        person = get_object_or_404(event.jobs.volunteers(), pk=_id(request.POST.get("volunteer", ""))).person
        if person.is_portal_admin or person == request.user:
            raise PermissionDenied
        made = [(person, issue_temp_password(person, timezone.now() + timedelta(days=NEW_PASSWORD_DAYS)))]
    elif request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        made = services.make_takers(event, data["names"], data["rooms"], data["days"], by=request.user)
    volunteers = event.jobs.volunteers().active().select_related("person").prefetch_related("rooms")
    return render(request, "attendance/takers.html", {
        "event": event, "form": form, "made": made, "signin_url": settings.SITE_URL + reverse("signin"),
        "takers": [job for job in volunteers if not job.person.email],
    })


# --- For whoever takes attendance -------------------------------------------------------------------


def _list_to_take(request, token) -> AttendanceList:
    on = get_object_or_404(AttendanceList.objects.exclude(room=None).select_related("room", "event"), token=token)
    if not may_take(request.user, on):
        raise PermissionDenied
    return on


@never_cache
@login_required
def take(request, token):
    """The page of a classroom: tick who is there, while it is open."""
    on = _list_to_take(request, token)
    if request.method == "POST":
        sent = request.POST
        try:
            said, *more = services.take(on, by=request.user, shown=_ids(sent.get("shown", "").split(",")), before=_ids(sent.get("before", "").split(",")),
                                        ticked=_ids(sent.getlist("here")))
        except AttendanceError as why:
            messages.error(request, str(why))
        else:
            messages.success(request, said)
            for words in more:
                messages.warning(request, words)
        return redirect(on)
    groups = groups_on(on)
    people = [person for group in groups for person in group.people]
    here = [person for person in people if person.is_here]
    return render(request, "attendance/take.html", {
        "event": on.event, "on": on, "groups": groups, "people": people, "here": len(here), "is_admin": is_admin(request.user),
        "shown": ",".join(str(person.pk) for person in people), "before": ",".join(str(person.pk) for person in here),
        "is_saved": any(person.presence for person in people),
        "asked": on.requests.filter(requested_by=request.user).select_related("registration__person"),
    })


@never_cache
@login_required
def ask(request, token):
    """Something on the list of a classroom is wrong, and only an admin can change it."""
    on = _list_to_take(request, token)
    form = AskForm(request.POST or None, people=with_presence(on, people_on(on)))
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            asked = services.ask_for_a_change(on, int(data["registration"]), data["kind"], data["want_here"] == "1", data["note"], by=request.user)
        except AttendanceError as why:
            form.add_error("registration", str(why))
        else:
            messages.success(request, f"Sent. An admin looks at it: {asked.registration.person.display_name}.")
            return redirect(on)
    return render(request, "layouts/boxes.html", {
        "form": form, "heading": "Ask an admin to change it", "title": f"{on.room.name} · {on.name}", "button": "Send", "back_url": on.get_absolute_url(),
        "back_name": on.room.name, "lead": "When the time is up, only an admin can change who was here. They see what you write, and you see their answer.",
    })
