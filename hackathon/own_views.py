"""What the people of a hackathon see of their own: a student's page with their team, and a mentor's teams. Nobody sees another
team here, and nothing of the marks before they are released."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from details.fields import details_of
from judging.selectors import rounds_for_students
from people.finder import clean_id
from teams import services
from teams.selectors import locked_reason, membership_of, own_place, size_limits, teams_to_mentor, work_of
from teams.signup import bring_teammate, create_team
from times.selectors import next_time, times_of, times_of_each

# Whether students see who mentors their team.
SHOW_MENTOR_TO_STUDENTS = False


# --- Students -------------------------------------------------------------------------------------------


@never_cache
@login_required
def my_hackathon(request, slug):
    """A student's own page at a hackathon."""
    registration = own_place(request.user, slug)
    event = registration.event
    if not event.is_hackathon:
        return redirect("own_team", slug)
    membership, (low, high) = membership_of(registration), size_limits(event)
    team = membership.team if membership else None
    members = team.members.select_related("registration__person").order_by("registration__person__full_name") if team else []
    times = times_of(team) if team else {}
    return render(request, "hackathon/my_hackathon.html", {
        "event": event, "person": request.user, "team": team, "team_members": list(members), "low": low, "high": high,
        "is_leader": bool(membership and membership.is_leader), "locked_reason": locked_reason(event),
        "rounds": rounds_for_students(event, team, times), "next_time": next_time(times), "work": work_of(event),
        "extra_details": details_of(event, request.user, added_only=True), "show_mentor": SHOW_MENTOR_TO_STUDENTS,
        # What they typed for a new team that could not be made.
        "mate_slots": range(1, high), "form_name": request.session.pop("team_form_name", ""),
        "form_ids": request.session.pop("team_form_ids", []),
    })


@login_required
@require_POST
def my_team(request, slug):
    """Someone makes a team, and leads it. The leader adds teammates by their KL ID, takes them out, or gives the team a name."""
    registration, do = own_place(request.user, slug), request.POST.get("action")
    if do not in TEAM_ACTIONS:
        raise Http404
    try:
        messages.success(request, TEAM_ACTIONS[do](request, registration))
    except services.TeamError as why:
        messages.error(request, str(why))
    return redirect("my_hackathon", slug)


def _create(request, registration) -> str:
    name = request.POST.get("name", "")
    ids = [request.POST.get(f"mate_{n}", "") for n in range(1, size_limits(registration.event)[1])]
    mates = [{"student_id": student_id} for student_id in map(clean_id, ids) if student_id]
    try:
        team = create_team(registration, name, mates)
    except services.TeamError:
        request.session["team_form_name"], request.session["team_form_ids"] = name[:150], [typed[:20] for typed in ids]
        raise
    return f"Team {team.name} created. You're its leader."


def _add(request, registration) -> str:
    student_id = clean_id(request.POST.get("student_id"))
    if not student_id:
        raise services.TeamError("Type your teammate's KL ID.")
    added = bring_teammate(registration, {"student_id": student_id})
    return f"{added.person.display_name} added to your team."


def _remove(request, registration) -> str:
    removed = services.remove_teammate(registration, request.POST.get("member"))
    return f"{removed.person.display_name} removed from your team."


def _rename(request, registration) -> str:
    return f"Your team is now called {services.name_team(registration, request.POST.get('name', '')).name}."


TEAM_ACTIONS = {"create": _create, "add": _add, "remove": _remove, "rename": _rename}


# --- Mentors --------------------------------------------------------------------------------------------


@never_cache
@login_required
def mentor_event(request, slug):
    """The teams that someone mentors, and when the rounds are. Nothing on this page comes from the marks."""
    job = get_object_or_404(request.user.jobs.mentors().active().select_related("event"), event__slug=slug)
    teams = teams_to_mentor(job, "members__registration__person")
    times = times_of_each(job.event, teams)
    return render(request, "hackathon/mentor_event.html", {
        "event": job.event, "rounds": job.event.rounds.all(),
        "teams": [(team, [member.registration.person for member in team.members.all()], times[team.pk]) for team in teams],
    })
