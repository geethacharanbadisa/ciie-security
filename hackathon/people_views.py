"""The students and the faculty of a hackathon: both lists, adding somebody, changing or removing one, and what is done with the
ticked rows. Every organiser can open the lists; each change needs a right of its own (access/parts.py).

At the other kinds of event whoever takes part is on the page People (registrations/manage_views.py), and everyone who helps on Who
does what (access/views.py).
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.text import capfirst
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.models import EventJob
from access.rules import Rights, must
from access.selectors import event_for
from access.services import change_job, give_job, remove_job
from details.fields import added_columns
from details.forms import CLASH, DetailsForm
from notices import logins
from ops.words import counted
from people.logins import login_states
from registrations.models import Registration
from registrations.selectors import everyone_at
from registrations.services import RegistrationError, add_person, cancel, cancel_all
from teams.services import TeamError, join, leave, put_in_team
from teams.selectors import teams_in_order

from . import services
from .forms import FacultyActiveForm, TeamChoiceForm
from .pages import ForTicked, Row, address, hackathon_for, one_of, show_form, show_list, ticked

# --- What both lists have ------------------------------------------------------------------------------


def _how_they_sign_in(state) -> str:
    return state.label + (f" ({state.times_sent} times)" if state.times_sent > 1 else "")


def _send_button(event, who, person, state) -> dict | None:
    """The button that emails login details to one person of a list. It asks first when that would end a password that works."""
    if not person.email:
        return None
    ask = (f"{person.display_name} already has login details ({state.label.lower()}). Email a new temporary password? The one they "
           "have now stops working.") if state.done else ""
    return {"url": reverse("event_login_details", args=[event.slug, who]), "person": person.pk, "confirm": ask,
            "label": "Email again" if state.done or state.times_sent else "Email login"}


def _email_logins(request, event, who, people) -> None:
    """To the ticked people whom this organiser may email. How many of them that leaves out is said, and why."""
    if not logins.may_send(Rights(request.user, event), event, who):
        raise PermissionDenied
    may_get_one = set(logins.who_can_get_them(event, who, request.user)[0])
    sent = logins.send(event, who, [person for person in people if person in may_get_one])
    if sent:
        messages.success(request, f"Login details emailed to {sent}. Each has a new temporary password, valid for a week.")
    if sent < len(people):
        messages.info(request, f"{len(people) - sent} not sent: no email, sent a moment ago, or not someone you can reset.")


def _say_added(request, person, is_new) -> None:
    if is_new:
        messages.success(request, f"Added {person.display_name}.")
    else:
        messages.success(request, f"{person.display_name} was already on the portal, so that account was added here. "
                                  "Only blank details were filled in.")


def _say_already_here(request, person) -> None:
    messages.info(request, f"{person.display_name} is already in this event, so nobody was added. These are their details.")


# --- Students -------------------------------------------------------------------------------------------


def _places(event):
    """Everyone who has a place, each with their team and its room."""
    return everyone_at(event).select_related("person", "team_membership__team__room")


@never_cache
@login_required
def students(request, slug):
    """Every student of a hackathon, with their team and their room."""
    event = event_for(request.user, slug)
    if not event.is_hackathon:
        return redirect("participants", slug)
    rights = Rights(request.user, event)
    can_edit, can_send = rights.can("edit_teams"), logins.may_send(rights, event, "students")
    in_teams, in_rooms = event.has("teams"), event.has("rooms")
    added_headings, added_cells = added_columns(event, "student")
    places = list(_places(event))
    anything_to_clear = bool(places) or event.teams.exists()
    no_team = in_teams and request.GET.get("no_team") == "1"
    if no_team:
        places = [place for place in places if not place.is_in_a_team]
    states = login_states([place.person for place in places]) if can_send else {}
    rows = []
    for place in places:
        person, team = place.person, place.team
        rows.append(Row(
            [person.display_name, person.email or "", person.student_id]
            + ([team.name if team else "—"] if in_teams else []) + ([team.room.name if team and team.room else "—"] if in_rooms else [])
            + added_cells(person.pk) + ([_how_they_sign_in(states[person.pk])] if can_send else []),
            edit=address(event, "student_edit", place.pk) if can_edit else None,
            send=_send_button(event, "students", person, states[person.pk]) if can_send else None, id=place.pk,
        ))
    headers = (["Name", "Email", "KL ID"] + (["Team"] if in_teams else []) + (["Room"] if in_rooms else []) + added_headings
               + (["Login details"] if can_send else []))
    actions = ([("team", "Put in a team", "")] if can_edit and in_teams else [])
    actions += [("remove", "Remove from this event", "Remove the N ticked people from this event?")] if can_edit else []
    actions += [("email", "Email login details", "Email new login details to the N ticked people?")] if can_send else []
    return show_list(
        request, event, "students", "Students", headers, rows, sheet="students" if event.has("excel") else "",
        intro="Each student's team is shown here; change it on the student's page." if in_teams else "",
        add_url=address(event, "student_add") if can_edit else "", add_label="Add a student",
        extra_url=reverse("event_login_details", args=[event.slug, "students"]) if can_send else "", extra_label="Email login details",
        danger_url=reverse("event_clear", args=[event.slug]) if rights.is_admin and anything_to_clear else "",
        danger_label="Remove all students and teams",
        filters=[("All students", "?", not no_team), ("Not in a team", "?no_team=1", no_team)] if in_teams else [],
        bulk=ForTicked(address(event, "students_bulk"), actions, teams=teams_in_order(event) if can_edit and in_teams else None)
        if actions else None,
    )


def _team_choice(request, event, current=None) -> list:
    """The box for someone's team, in a list, or an empty list at an event without teams."""
    return [TeamChoiceForm(request.POST or None, event=event, initial={"team": current}, prefix="t")] if event.has("teams") else []


def _set_team(place, team) -> None:
    """Put a student in this team, or, without one, in none. A team is never made up for them."""
    if team:
        join(place, team)
    else:
        leave(place)


@never_cache
@login_required
def student_add(request, slug):
    event = hackathon_for(request, slug, "edit_teams")
    details = DetailsForm(request.POST or None, event=event, applies_to="student", prefix="d")
    in_a_team = _team_choice(request, event)
    if request.method == "POST" and all([form.is_valid() for form in (details, *in_a_team)]):
        try:
            with transaction.atomic():
                added = add_person(event, details.who(), source=Registration.Source.IMPORT, by=request.user, tell=True)
                details.save_extra(added.registration.person)
                if added.new_here:
                    for form in in_a_team:
                        _set_team(added.registration, form.cleaned_data["team"])
        except (RegistrationError, TeamError) as why:
            details.add_error(None, capfirst(str(why)))
        else:
            person = added.registration.person
            if not added.new_here:
                _say_already_here(request, person)
                return redirect("hackathon_manage_student_edit", slug, added.registration.pk)
            _say_added(request, person, added.new_person)
            return redirect("hackathon_manage_students", slug)
    return show_form(request, event, "students", "Add a student", [details, *in_a_team], back=address(event, "students"))


@never_cache
@login_required
def student_edit(request, slug, pk):
    event = hackathon_for(request, slug, "edit_teams")
    place = get_object_or_404(_places(event), pk=pk)
    person = place.person
    details = DetailsForm(request.POST or None, event=event, applies_to="student", person=person, by=request.user, prefix="d")
    in_a_team = _team_choice(request, event, place.team)
    if request.method == "POST" and all([form.is_valid() for form in (details, *in_a_team)]):
        try:
            with transaction.atomic():
                details.save_to(person)
                for form in in_a_team:
                    _set_team(place, form.cleaned_data["team"])
        except ValidationError as why:
            details.add_error(None, why)
        except TeamError as why:
            details.add_error(None, str(why))
        except IntegrityError:
            details.add_error(None, CLASH)
        else:
            messages.success(request, f"Saved {person.display_name}.")
            return redirect("hackathon_manage_students", slug)
    return show_form(request, event, "students", f"Edit {person.display_name}", [details, *in_a_team], back=address(event, "students"),
                     delete_url=address(event, "student_remove", place.pk), delete_label="Remove from this event")


@login_required
@require_POST
def student_remove(request, slug, pk):
    event = hackathon_for(request, slug, "edit_teams")
    place = get_object_or_404(_places(event), pk=pk)
    try:
        cancel(place, by=request.user)
    except RegistrationError as why:
        messages.error(request, str(why))
    else:
        messages.success(request, f"{place.person.display_name} is no longer registered.")
    return redirect("hackathon_manage_students", slug)


@login_required
@require_POST
def students_bulk(request, slug):
    event = hackathon_for(request, slug)
    places, action = ticked(request, _places(event)), request.POST.get("do")
    if not places:
        messages.error(request, "Tick at least one student.")
    elif action == "email":
        _email_logins(request, event, "students", [place.person for place in places])
    elif action == "remove":
        must(request.user, "edit_teams", event)
        removed, notes = cancel_all(places, by=request.user)
        messages.success(request, f"{counted(removed, 'student')} removed from this event.")
        for note in notes:
            messages.warning(request, note)
    elif action == "team":
        must(request.user, "edit_teams", event)
        try:
            team, notes = put_in_team(event, places, one_of(event.teams, request.POST.get("team")), request.POST.get("new_name", ""))
        except TeamError as why:
            messages.error(request, str(why))
        else:
            messages.success(request, f"{counted(len(places), 'student')} now in {team.name}.")
            for note in notes:
                messages.warning(request, note)
    else:
        raise Http404
    return redirect("hackathon_manage_students", slug)


# --- Faculty -------------------------------------------------------------------------------------------


@never_cache
@login_required
def faculty(request, slug):
    """A hackathon's judges. At other events they are on the page Who does what."""
    event = event_for(request.user, slug, block="judges")
    if not event.is_hackathon:
        return redirect("event_people", slug)
    rights = Rights(request.user, event)
    can_edit, can_send = rights.can("add_judges"), logins.may_send(rights, event, "faculty")
    added_headings, added_cells = added_columns(event, "faculty")
    judges = list(event.jobs.judges().select_related("person").annotate(teams=Count("assignments")).order_by("person__full_name"))
    states = login_states([judge.person for judge in judges]) if can_send else {}
    may_get_one = set(logins.who_can_get_them(event, "faculty", request.user)[0]) if can_send else set()
    rows = []
    for judge in judges:
        person = judge.person
        rows.append(Row(
            [person.display_name + ("" if judge.is_active else " (off)"), person.email or "", person.employee_id, person.branch, judge.teams]
            + added_cells(person.pk) + ([_how_they_sign_in(states[person.pk])] if can_send else []),
            edit=address(event, "faculty_edit", judge.pk) if can_edit else None,
            send=_send_button(event, "faculty", person, states[person.pk]) if person in may_get_one else None, id=judge.pk,
        ))
    actions = [("remove", "Remove from this event", "Remove the N ticked faculty? Anyone with allocations is switched off instead.")
               ] if can_edit else []
    actions += [("email", "Email login details", "Email new login details to the N ticked faculty?")] if can_send else []
    return show_list(
        request, event, "faculty", "Faculty",
        ["Name", "Email", "Employee ID", "Department", "Teams to judge"] + added_headings + (["Login details"] if can_send else []),
        rows, sheet="faculty", add_url=address(event, "faculty_add") if can_edit else "", add_label="Add a faculty member",
        extra_url=reverse("event_login_details", args=[event.slug, "faculty"]) if can_send else "", extra_label="Email login details",
        bulk=ForTicked(address(event, "faculty_bulk"), actions) if actions else None,
    )


@never_cache
@login_required
def faculty_add(request, slug):
    event = hackathon_for(request, slug, "add_judges", "judges")
    details = DetailsForm(request.POST or None, event=event, applies_to="faculty", prefix="d")
    active = FacultyActiveForm(request.POST or None, initial={"is_active": True}, prefix="a")
    if request.method == "POST" and details.is_valid() and active.is_valid():
        try:
            with transaction.atomic():
                found = details.find_or_add()
                judge, is_new_here = give_job(event, found.person, EventJob.Job.JUDGE, by=request.user)
                if is_new_here:
                    change_job(judge, is_active=active.cleaned_data["is_active"])
        except ValidationError as why:
            details.add_error(None, why)
        else:
            if not is_new_here:
                _say_already_here(request, found.person)
                return redirect("hackathon_manage_faculty_edit", slug, judge.pk)
            _say_added(request, found.person, found.created)
            return redirect("hackathon_manage_faculty", slug)
    return show_form(request, event, "faculty", "Add a faculty member", [details, active], back=address(event, "faculty"))


@never_cache
@login_required
def faculty_edit(request, slug, pk):
    event = hackathon_for(request, slug, "add_judges", "judges")
    judge = get_object_or_404(event.jobs.judges(), pk=pk)
    person = judge.person
    details = DetailsForm(request.POST or None, event=event, applies_to="faculty", person=person, by=request.user, prefix="d")
    active = FacultyActiveForm(request.POST or None, initial={"is_active": judge.is_active}, prefix="a")
    if request.method == "POST" and details.is_valid() and active.is_valid():
        try:
            with transaction.atomic():
                details.save_to(person)
                change_job(judge, is_active=active.cleaned_data["is_active"])
        except ValidationError as why:
            details.add_error(None, why)
        except IntegrityError:
            details.add_error(None, CLASH)
        else:
            messages.success(request, f"Saved {person.display_name}.")
            return redirect("hackathon_manage_faculty", slug)
    return show_form(request, event, "faculty", f"Edit {person.display_name}", [details, active], back=address(event, "faculty"),
                     delete_url=address(event, "faculty_remove", judge.pk), delete_label="Remove from this event")


@login_required
@require_POST
def faculty_remove(request, slug, pk):
    event = hackathon_for(request, slug, "add_judges", "judges")
    judge = get_object_or_404(event.jobs.judges(), pk=pk)
    if remove_job(judge):
        messages.success(request, "Removed from this event's faculty.")
    else:
        messages.warning(request, f"{judge} has allocations, so they were switched off instead of removed.")
    return redirect("hackathon_manage_faculty", slug)


@login_required
@require_POST
def faculty_bulk(request, slug):
    event = hackathon_for(request, slug, block="judges")
    judges, action = ticked(request, event.jobs.judges().select_related("person")), request.POST.get("do")
    if not judges:
        messages.error(request, "Tick at least one faculty member.")
    elif action == "email":
        _email_logins(request, event, "faculty", [judge.person for judge in judges if judge.is_active])
    elif action == "remove":
        must(request.user, "add_judges", event)
        removed, off = services.remove_faculty(judges)
        messages.success(request, f"{removed} removed from this event's faculty.")
        if off:
            messages.warning(request, f"{off} {'has' if off == 1 else 'have'} allocations, so they were switched off instead of removed.")
    else:
        raise Http404
    return redirect("hackathon_manage_faculty", slug)
