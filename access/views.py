"""Who does what at an event: one page, the same for every kind of event, to see it and to give people their jobs. And the
admins' list of who may start new events."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.text import capfirst, get_text_list
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from attendance.selectors import where_to_tick
from details.fields import details_of
from details.forms import CLASH, DetailsForm
from events.models import Event
from judging.allocation import RoomsRefused, set_volunteer_rooms, still_to_mark
from judging.selectors import judged_teams
from notices import logins
from people.decorators import admins_only
from people.finder import find_or_create, search
from people.forms import box_for
from people.logins import login_states
from people.models import Person
from teams.selectors import mentored_teams, teams_to_mentor
from teams.services import claim_teams

from .forms import JobForm, NewHelperForm
from .models import EventJob, EventStarter
from .parts import jobs_at, presets_for
from .rules import Rights
from .selectors import event_for, own_password_only, requests_to_answer
from .services import change_job, give_job, let_start_events, remove_job, stop_starting_events

Job = EventJob.Job


def _jobs_they_give(rights, event) -> list:
    return [job for job in map(Job, jobs_at(event)) if rights.can_give(job)]


def _may_have(person, job) -> bool:
    return person.is_faculty or job not in EventJob.FOR_FACULTY


def _typed(request) -> str:
    """What was typed in the search box."""
    return " ".join(request.GET.get("q", "").split())


@never_cache
@login_required
def people(request, slug):
    event = event_for(request.user, slug)
    rights, jobs = Rights(request.user, event), [Job(job) for job in jobs_at(event)]
    gives = _jobs_they_give(rights, event)
    rows = list(event.jobs.filter(job__in=jobs).select_related("person").prefetch_related("rooms"))
    query = _typed(request)
    here = {(row.person_id, row.job): row for row in rows}
    found = [(person, [(job, here.get((person.pk, job)), _can_be_changed(job, rights, event)) for job in gives if _may_have(person, job)])
             for person in search(query)] if gives else []
    _add_teams(rows, event)
    _add_logins(rows, rights, event, request.user)
    lists = [(job, [row for row in rows if row.job == job], job in gives, _can_be_changed(job, rights, event), _logins_of(job, rights, event))
             for job in jobs]
    return render(request, "access/people.html", {
        "event": event, "can": rights, "lists": lists, "total": len(rows), "gives": gives, "query": query, "found": found,
        "asking": requests_to_answer(request.user).waiting().filter(event=event).count() if event.has("judges") else 0,
        "join_url": request.build_absolute_uri(reverse("volunteer_join", args=[slug, event.door_token]))
        if Job.VOLUNTEER in gives and event.has_name_lists and not event.is_over else "",
    })


def _add_teams(rows, event) -> None:
    """row.teams: the ones that a judge marks, or that a mentor guides."""
    judged = judged_teams(event) if event.has("judges") else {}
    mentored = mentored_teams(event) if event.has("mentors") else {}
    for row in rows:
        row.teams = {Job.JUDGE: judged, Job.MENTOR: mentored}.get(row.job, {}).get(row.person_id, [])


def _logins_of(job, rights, event) -> str:
    """The group whose login details the people with this job get (notices/logins.py), for whoever may send them, else ""."""
    group = logins.group_of(job)
    return group if logins.may_send(rights, event, group) else ""


def _add_logins(rows, rights, event, by) -> None:
    """row.login: how someone's login details stand, for whoever may send them; row.may_send: whether they may to this person."""
    rows = [row for row in rows if _logins_of(row.job, rights, event)]
    people = [row.person for row in rows]
    states, left_out = login_states(people), own_password_only(people, by)
    for row in rows:
        row.login = states[row.person_id]
        row.may_send = bool(row.person.email) and row.person_id not in left_out


def _can_be_changed(job, rights, event) -> bool:
    """Whether the page of someone with this job (see job() and JobForm) has anything for this person to change."""
    return job in EventJob.FOR_FACULTY or rights.is_admin or (job == Job.VOLUNTEER and event.has("rooms"))


def _the_job(row) -> str:
    return f"{'an' if row.job == Job.ORGANISER else 'a'} {row.get_job_display().lower()}"


def _names(teams) -> str:
    return get_text_list([team.name for team in teams], "and")


def _after_giving(request, row, new):
    """Where to go when someone has a job: on to their rooms or switches, where there is something to choose."""
    messages.success(request, f"{row.person.display_name} {'is now' if new else 'already was'} {_the_job(row)} here.")
    if row.job == Job.MENTOR:
        if teams := claim_teams(row):
            messages.info(request, f"The teams that already named them are theirs now: {_names(teams)}.")
    elif row.job == Job.ORGANISER or (row.job == Job.VOLUNTEER and row.event.has("rooms")):
        return redirect("event_job", row.event.slug, row.pk)
    return redirect("event_people", row.event.slug)


@login_required
@require_POST
def give(request, slug):
    """Someone found by the search gets a job, on the account they have."""
    event = event_for(request.user, slug)
    given = request.POST.get("job")
    if given not in _jobs_they_give(Rights(request.user, event), event):
        raise PermissionDenied
    person = get_object_or_404(Person, pk=request.POST.get("person"), is_active=True)
    if not _may_have(person, given):
        raise PermissionDenied
    return _after_giving(request, *give_job(event, person, given, by=request.user))


@never_cache
@login_required
def add(request, slug):
    """Someone who isn't on the portal yet gets an account and a job. When they are here after all, their account gets it."""
    event = event_for(request.user, slug)
    gives = _jobs_they_give(Rights(request.user, event), event)
    if not gives:
        raise PermissionDenied
    searched = request.GET.get("q", "")
    job = request.GET.get("job") if request.GET.get("job") in gives else Job.VOLUNTEER if Job.VOLUNTEER in gives else gives[0]
    form = NewHelperForm(request.POST or None, jobs=gives, initial={box_for(searched): searched, "job": job,
                                                                    "kind": "faculty" if job in EventJob.FOR_FACULTY else "student"})
    if request.method == "POST" and form.is_valid():
        found = find_or_create(**form.person())
        if not found.problem:
            return _after_giving(request, *give_job(event, found.person, form.job, by=request.user))
        form.add_error(None, f"{capfirst(found.problem)}.")
    return render(request, "access/add.html", {"event": event, "form": form})


def _job_here(request, slug, pk):
    """(their row, my rights) for a job at this event that I may change."""
    event = event_for(request.user, slug)
    rights = Rights(request.user, event)
    row = get_object_or_404(event.jobs.filter(job__in=jobs_at(event)).select_related("person"), pk=pk)
    if not rights.can_give(row.job):
        raise PermissionDenied
    return row, rights


@never_cache
@login_required
def job(request, slug, pk):
    """What one person does here: their rooms, and for admins the switches. Nobody else changes what a job allows. For someone of the
    faculty also what is known about them."""
    row, rights = _job_here(request, slug, pk)
    presets = presets_for(row.event) if rights.is_admin and row.job == Job.ORGANISER else {}
    _, _, filled_in = presets.get(request.GET.get("preset"), ("", "", None))
    form, is_faculty = JobForm(request.POST or None, row=row, switches=rights.is_admin, parts=filled_in), row.job in EventJob.FOR_FACULTY
    if not form.fields and not is_faculty:
        raise Http404
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                if form.parts or "is_active" in form.fields:
                    change_job(row, switches=form.switches, is_active=form.cleaned_data.get("is_active"))
                if "rooms" in form.fields:
                    set_volunteer_rooms(row, form.cleaned_data["rooms"])
        except RoomsRefused as exc:
            form.add_error("rooms", str(exc))
        else:
            messages.success(request, f"Saved {row.person.display_name}.")
            if row.job == Job.JUDGE and not row.is_active and still_to_mark(row):
                return redirect("event_judge_away", slug, row.pk)
            return redirect("event_people", slug)
    return render(request, "access/job.html", {
        "event": row.event, "row": row, "form": form, "filled_in": filled_in is not None,
        "presets": [(key, label, help_text) for key, (label, help_text, _) in presets.items()],
        "is_faculty": is_faculty, "details": details_of(row.event, row.person, "faculty") if is_faculty else [],
    })


@never_cache
@login_required
def job_details(request, slug, pk):
    """The name, the email, the department and so on of a judge or a mentor."""
    row, _ = _job_here(request, slug, pk)
    if row.job not in EventJob.FOR_FACULTY:
        raise Http404
    form = DetailsForm(request.POST or None, event=row.event, applies_to="faculty", person=row.person, by=request.user, prefix="d")
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                form.save_to(row.person)
        except ValidationError as exc:
            form.add_error(None, exc)
        except IntegrityError:
            form.add_error(None, CLASH)
        else:
            messages.success(request, f"Saved {row.person.display_name}.")
            return redirect("event_job", slug, pk)
    return render(request, "layouts/boxes.html", {"form": form, "heading": "Change their details", "title": row.person.display_name,
                                                  "back_url": reverse("event_job", args=[slug, pk]), "back_name": row.person.display_name})


@login_required
@require_POST
def remove(request, slug, pk):
    row, rights = _job_here(request, slug, pk)
    teams = teams_to_mentor(row) if row.job == Job.MENTOR else []
    if teams:
        messages.error(request, f"{row.person.display_name} still mentors {_names(teams)}. Choose another mentor on each team's page first.")
    elif row.job == Job.JUDGE and rights.can("edit_allocations") and still_to_mark(row):
        return redirect("event_judge_away", slug, row.pk)
    elif remove_job(row):
        messages.success(request, f"{row.person.display_name} is no longer {_the_job(row)} here.")
    else:
        messages.warning(request, f"{row.person.display_name} was switched off: they can't give marks any more. The marks they gave stay.")
    return redirect("event_people", slug)


@never_cache
@login_required
def volunteer_join(request, slug, token):
    """The link that organisers share: whoever opens it can become a volunteer at the event."""
    event = get_object_or_404(Event, slug=slug, door_token=token)
    if not event.has_name_lists:
        raise Http404
    if event.is_over:
        messages.error(request, "This event is over, so its link for volunteers no longer works.")
        return redirect("event_list")
    if event.jobs.volunteers().filter(person=request.user, is_active=False).exists():
        messages.error(request, "An organiser has switched you off as a volunteer for this event. Ask them first.")
        return redirect("event_list")
    if request.method == "POST":
        give_job(event, request.user, Job.VOLUNTEER, by=request.user)
        messages.success(request, f"You're a volunteer for {event.title}. Your name is kept with everyone you tick.")
        return redirect(where_to_tick(event))
    return render(request, "access/join.html", {"event": event})


@never_cache
@admins_only
def starters(request):
    """Who may start new events, besides the admins."""
    if request.method == "POST":
        person = get_object_or_404(Person, pk=request.POST.get("person"))
        if request.POST.get("do") == "remove":
            stop_starting_events(person)
            messages.success(request, f"{person.display_name} can't start new events any more.")
        else:
            let_start_events(person, by=request.user)
            messages.success(request, f"{person.display_name} can start events now.")
        return redirect("event_starters")
    query, rows = _typed(request), EventStarter.objects.select_related("person")
    listed = {row.person_id for row in rows}
    found = [(person, person.is_portal_admin or person.pk in listed) for person in search(query)]
    return render(request, "access/starters.html", {"rows": rows, "query": query, "found": found})
