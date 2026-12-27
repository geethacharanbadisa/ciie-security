from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from math import ceil

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.text import capfirst
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.models import EventJob
from access.rules import Rights, can, is_admin, must
from access.selectors import event_for, requests_to_answer
from access.services import give_job
from details.fields import details_of
from events.models import Event
from judging import allocation, rubric, services as marking
from judging.models import Assignment, Round
from judging.rooms import put_in_room, why_not_move
from judging.selectors import rounds_for_students
from mailer.models import OutboxEmail
from people.finder import clean_id, find
from registrations.models import Registration
from registrations.notify import send_invite
from spreadsheets.writing import download
from teams import services as team_tools
from teams.models import Room, Team, TeamMember
from teams.selectors import locked_reason, own_place, size_limits, teams_to_mentor, work_of
from teams.signup import bring_teammate, create_team
from times.selectors import next_time, times_of, times_of_each
from uploads.forms import UploadForm

from . import services
from .day_views import RandomForm
from .exports import credentials_file
from .forms import AllocateForm, CredentialsForm, MoveTeamForm

# --- Admins and organisers ------------------------------------------------------


@never_cache
@login_required
def dashboard(request, slug):
    event = event_for(request.user, slug)
    if not event.is_hackathon:
        return redirect("event_home", slug)
    rounds = list(Round.objects.filter(event=event).prefetch_related("criteria"))
    rooms = list(Room.objects.filter(event=event).annotate(team_count=Count("teams")).order_by("block", "floor", "name"))
    allocations = (
        Assignment.objects.filter(round__event=event)
        .select_related("faculty__person", "team__room", "round")
        .order_by("faculty__person__full_name")
    )
    grid = defaultdict(lambda: defaultdict(dict))  # round -> room -> {faculty: [done, total]}
    for a in allocations:
        cell = grid[a.round_id][a.team.room_id].setdefault(a.faculty, [0, 0])
        cell[1] += 1
        cell[0] += bool(a.submitted_at)
    round_rows = [
        (r, [(room, sorted(grid[r.pk][room.pk].items(), key=lambda kv: kv[0].person.display_name)) for room in rooms],
         sorted(grid[r.pk][None].items(), key=lambda kv: kv[0].person.display_name))
        for r in rounds
    ]
    confirmed = Registration.objects.filter(event=event, status=Registration.Status.CONFIRMED)
    teams = (
        Team.objects.filter(event=event).select_related("room", "mentor")
        .annotate(size=Count("members", distinct=True)).order_by("room__name", "name")
    )
    default_expiry = timezone.localtime(max(event.ends_at, timezone.now()) + timedelta(days=2))
    return render(
        request,
        "hackathon/dashboard.html",
        {
            "event": event,
            "is_admin": is_admin(request.user),
            "can": Rights(request.user, event),
            "eliminating": rubric.eliminating(event),
            "rounds": round_rows,
            "rooms": rooms,
            "teams": teams,
            "faculty": event.jobs.judges().select_related("person").annotate(
                total=Count("assignments"), done=Count("assignments", filter=Q(assignments__submitted_at__isnull=False))
            ).order_by("person__full_name"),
            "organisers": event.jobs.organisers().select_related("person"),
            "students": confirmed.count(),
            "without_team": confirmed.filter(team_membership__isnull=True).count(),
            "teams_without_room": teams.filter(room__isnull=True).count(),
            "allocated": allocations.count(),
            "submitted": allocations.filter(submitted_at__isnull=False).count(),
            "warnings": allocation.two_rooms(event) + allocation.not_theirs_any_more(event),
            "upload_form": UploadForm(),
            "allocate_form": AllocateForm(event=event),
            "random_form": RandomForm(event=event),
            "pending_requests": requests_to_answer(request.user).waiting().count(),
            "credentials_form": CredentialsForm(initial={"expires_at": default_expiry.strftime("%Y-%m-%dT%H:%M")}),
        },
    )


@login_required
@require_POST
def allocate(request, slug):
    event = event_for(request.user, slug, "edit_allocations", "judges")
    form = AllocateForm(request.POST, event=event)
    if not form.is_valid():
        messages.error(request, "Choose a round, a faculty member and a room.")
        return redirect("hackathon_dashboard", slug)
    round_, faculty, room = (form.cleaned_data[k] for k in ("round", "faculty", "room"))
    if request.POST.get("action") == "remove":
        removed, kept = allocation.take_away(round_.assignments.filter(faculty=faculty, team__room=room))
        messages.success(request, f"Removed {faculty} from {room.name} in {round_} ({removed} team(s)).")
        if kept:
            messages.warning(request, f"{kept} allocation(s) already have marks, so they were kept. An admin can remove them.")
        return redirect("hackathon_dashboard", slug)
    teams = list(room.teams.select_related("room"))
    if not teams:
        messages.warning(request, f"{room.name} has no teams yet. Allocate again after adding them.")
        return redirect("hackathon_dashboard", slug)
    try:
        made, refused = allocation.give_teams(round_, [faculty], teams)
    except allocation.AllocationError as exc:
        messages.error(request, str(exc))
        return redirect("hackathon_dashboard", slug)
    messages.success(request, f"{faculty} judges {room.name} in {round_}: {made} new team(s).")
    for one in refused:
        messages.warning(request, str(one))
    return redirect("hackathon_dashboard", slug)


@login_required
@require_POST
def round_action(request, slug, pk, action):
    event = event_for(request.user, slug, "publish" if action in ("publish", "unpublish") else "edit_rounds", "judges")
    round_ = get_object_or_404(Round, pk=pk, event=event)
    if action == "open":
        marking.open_round_now(round_)
        messages.success(request, f"{round_} is open for marking now.")
    elif action == "close":
        marking.close_round_now(round_)
        messages.success(request, f"{round_} is closed. Faculty can no longer change marks.")
    elif action == "publish":
        marking.show_marks(round_)
        messages.success(request, f"Results for {round_} published: each team sees its own marks.")
    elif action == "unpublish":
        marking.hide_marks(round_)
        messages.success(request, f"Results for {round_} hidden again.")
    else:
        raise Http404
    return redirect("hackathon_dashboard", slug)


@login_required
@require_POST
def move_team(request, slug, pk):
    event = event_for(request.user, slug, block="rooms")
    team = get_object_or_404(Team, pk=pk, event=event)
    must(request.user, "edit_teams", event)
    form = MoveTeamForm(request.POST, event=event)
    if form.is_valid():
        room = form.cleaned_data["room"]
        problems = why_not_move([team], room) if room and room.pk != team.room_id else []
        if problems:
            for p in problems:
                messages.error(request, f"{team.name} not moved: {p}")
            return redirect("hackathon_dashboard", slug)
        put_in_room(team, room)
        messages.success(request, f"{team.name} is now in {room.name if room else 'no room'}.")
    return redirect("hackathon_dashboard", slug)


@login_required
@require_POST
def logins(request, slug):
    event = event_for(request.user, slug, block="judges")
    must(request.user, "make_logins", event)
    form = CredentialsForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Choose who gets passwords and when they stop working.")
        return redirect("hackathon_dashboard", slug)
    if form.cleaned_data["expires_at"] <= timezone.now():
        messages.error(request, "Choose an expiry time in the future.")
        return redirect("hackathon_dashboard", slug)
    issued = services.issue_credentials(event, form.cleaned_data["expires_at"], form.cleaned_data["which"], by=request.user)
    if not issued:
        messages.info(request, "Everyone already has a password. Choose \"Everyone\" to make new temporary ones.")
        return redirect("hackathon_dashboard", slug)
    return download(*credentials_file(event, issued, request.user))


@never_cache
@login_required
def marks(request, slug):
    """Every mark from every faculty member, each with a link to change it."""
    event = event_for(request.user, slug, "see_marks", "judges")
    if not event.is_hackathon:
        return redirect("event_marks", slug)
    rounds = []
    for round_ in Round.objects.filter(event=event).prefetch_related("criteria"):
        criteria = list(round_.criteria.all())
        rows = []
        for a in (
            Assignment.objects.filter(round=round_)
            .select_related("faculty__person", "team__room")
            .prefetch_related("scores")
            .order_by("team__room__name", "team__name", "faculty__person__full_name")
        ):
            given = {s.criterion_id: s.marks for s in a.scores.all()}
            rows.append((a, [given.get(c.pk) for c in criteria], sum(given.values(), Decimal("0")) if given else None))
        rounds.append((round_, criteria, rows))
    return render(
        request, "hackathon/marks.html",
        {"event": event, "rounds": rounds, "can": Rights(request.user, event)},
    )


# --- Mentors ----------------------------------------------------------------------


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


# --- Students ---------------------------------------------------------------------


# What a student sees about their own team. The mentor is hidden; set this to True to show them again.
SHOW_MENTOR_TO_STUDENTS = False


@never_cache
@login_required
def my_hackathon(request, slug):
    """A student's own page at a hackathon. Never shows another team's data."""
    registration = own_place(request.user, slug)
    event = registration.event
    if not event.is_hackathon:
        return redirect("own_team", slug)
    membership = TeamMember.objects.filter(registration=registration).select_related("team__room", "team__mentor").first()
    team = membership.team if membership else None
    members = (
        [m.registration.person for m in team.members.select_related("registration__person").order_by("registration__person__full_name")]
        if team else [request.user]
    )
    low, high = size_limits(event)
    team_members = list(team.members.select_related("registration__person").order_by("registration__person__full_name")) if team else []
    times = times_of(team) if team else {}
    return render(
        request, "hackathon/my_hackathon.html",
        {"event": event, "registration": registration, "person": request.user, "team": team, "members": members,
         "rounds": rounds_for_students(event, team, times), "next_time": next_time(times), "work": work_of(event),
         "extra_details": details_of(event, request.user, added_only=True), "show_mentor": SHOW_MENTOR_TO_STUDENTS,
         "locked_reason": locked_reason(event), "is_leader": bool(membership and membership.is_leader),
         "team_members": team_members, "low": low, "high": high, "mate_slots": range(1, high),
         "form_name": request.session.pop("team_form_name", ""), "form_ids": request.session.pop("team_form_ids", [])},
    )


@login_required
@require_POST
def my_team(request, slug):
    """A student's own team at a hackathon: create it (they lead it), or, as its leader, add or remove teammates by KL ID."""
    registration = own_place(request.user, slug)
    event = registration.event
    action = request.POST.get("action")
    try:
        if action == "create":
            ids = [request.POST.get(f"mate_{n}", "") for n in range(1, size_limits(event)[1])]
            try:
                mates = [{"student_id": student_id} for student_id in map(clean_id, ids) if student_id]
                team = create_team(registration, request.POST.get("name", ""), mates)
            except team_tools.TeamError:
                request.session["team_form_name"] = request.POST.get("name", "")[:150]
                request.session["team_form_ids"] = [i[:20] for i in ids]
                raise
            messages.success(request, f"Team {team.name} created. You're its leader.")
        elif action == "add":
            student_id = clean_id(request.POST.get("student_id"))
            if not student_id:
                raise team_tools.TeamError("Type your teammate's KL ID.")
            added = bring_teammate(registration, {"student_id": student_id})
            messages.success(request, f"{added.person.display_name} added to your team.")
        elif action == "remove":
            removed = team_tools.remove_teammate(registration, request.POST.get("member"))
            messages.success(request, f"{removed.person.display_name} removed from your team.")
        elif action == "rename":
            team = team_tools.name_team(registration, request.POST.get("name", ""))
            messages.success(request, f"Your team is now called {team.name}.")
        else:
            raise Http404
    except team_tools.TeamError as exc:
        messages.error(request, str(exc))
    return redirect("my_hackathon", slug)


# --- Admins, and organisers with the switch: adding faculty ----


@login_required
@require_POST
def add_faculty(request, slug):
    event = event_for(request.user, slug, "add_judges", "judges")
    text = request.POST.get("who", "").strip()
    match = find(email=text) if "@" in text else find(employee_id=text, login_id=text)
    if match.person:
        _, created = give_job(event, match.person, EventJob.Job.JUDGE, by=request.user)
        messages.success(request, f"{match.person.display_name} {'added to' if created else 'is already on'} this event's faculty.")
    elif match.problem:
        messages.error(request, f"{capfirst(match.problem)}.")
    else:
        messages.error(request, f"Nobody on the portal matches \"{text}\". Upload them in the faculty Excel, or ask them to register as faculty.")
    return redirect("hackathon_dashboard", slug)


# --- Sign-in invites (any event) -----------------------------------------------------------------


def _invite_event(request, slug):

    event = get_object_or_404(Event, slug=slug)
    if is_admin(request.user) or (event.has("teams") and can(request.user, "email_people", event)):
        return event
    raise PermissionDenied


def _invite_status(event):
    """{registration id: (attempts, latest status)} from the invite emails in the outbox."""
    status = {}
    for key, state in OutboxEmail.objects.filter(dedupe_key__startswith=f"invite-{event.pk}-").order_by("created_at").values_list("dedupe_key", "status"):
        _, _, reg_id, attempt = key.split("-")
        status[int(reg_id)] = (max(int(attempt), status.get(int(reg_id), (0, ""))[0]), state)
    return status


@never_cache
@login_required
def invites(request, slug):
    """Preview, then email every participant that they can sign in. Never sends twice without a confirm."""
    event = _invite_event(request, slug)
    regs = list(Registration.objects.filter(event=event, status=Registration.Status.CONFIRMED)
                .select_related("person", "team_membership__team__room", "team_membership__team__mentor").order_by("person__full_name"))
    status = _invite_status(event)
    if request.method == "POST":
        action = request.POST.get("action")
        if event.is_draft:
            messages.error(request, "The event isn't on the website yet, so nobody hears of it.")
            return redirect("hackathon_invites", slug)
        if not request.POST.get("confirm"):
            messages.error(request, "Tick the box to confirm before sending.")
            return redirect("hackathon_invites", slug)
        if action == "send_new":
            targets = [r for r in regs if r.pk not in status]
        elif action == "resend_failed":
            targets = [r for r in regs if status.get(r.pk, (0, ""))[1] == OutboxEmail.Status.FAILED]
        elif action == "resend_chosen":
            chosen = {int(x) for x in request.POST.getlist("chosen") if x.isdigit()}
            targets = [r for r in regs if r.pk in chosen]
        else:
            raise Http404
        sent = sum(send_invite(r, status.get(r.pk, (0, ""))[0] + 1) for r in targets)
        messages.success(request, f"{sent} invite(s) queued. They go out within the sending limits; sign-in codes go first.")
        return redirect("hackathon_invites", slug)
    teams = [getattr(r, "team_membership", None) for r in regs]
    counts = {"students": len(regs), "no_email": sum(1 for r in regs if not r.person.email)}
    counts.update(
        no_team=sum(1 for m in teams if m is None),
        no_room=sum(1 for m in teams if m is not None and m.team.room_id is None),
        no_mentor=sum(1 for m in teams if m is not None and not (m.team.mentor_id or m.team.mentor_name)),
    )
    states = [status[r.pk][1] for r in regs if r.pk in status]
    progress = {"queued": states.count(OutboxEmail.Status.QUEUED) + states.count("sending"), "sent": states.count(OutboxEmail.Status.SENT),
                "failed": states.count(OutboxEmail.Status.FAILED), "never": sum(1 for r in regs if r.pk not in status)}
    rate = max(1, settings.MAIL_RATE_PER_MINUTE)
    return render(request, "hackathon/invites.html", {
        "event": event, "regs": regs, "status": status, "counts": counts, "progress": progress,
        "allocated": Assignment.objects.filter(round__event=event).exists(),
        "rounds_set": event.rounds.exclude(opens_at=None).exists(),
        "minutes": ceil(max(progress["never"], 1) / rate), "rate": rate,
        "rows": [(r, status.get(r.pk)) for r in regs],
    })


# --- Advancing teams between rounds -------------------------------------------------------------


@never_cache
@login_required
def advance_teams(request, slug, pk):
    """Admins: every team's score for a round, the advancement rule, and which teams go on. Ticks are pre-filled."""
    event = event_for(request.user, slug, block="rounds")
    if not event.is_hackathon:
        return redirect("event_who_goes_on", slug, pk)
    if not is_admin(request.user):
        raise PermissionDenied
    round_ = get_object_or_404(Round, pk=pk, event=event)
    teams = list(rubric.eligible_teams(round_).filter(assignments__round=round_).distinct().order_by("name"))
    eliminating = rubric.eliminating(event)
    if request.method == "POST" and not eliminating:
        messages.error(request, "Teams aren't eliminated at this event: every team goes through every round. "
                                "Turn elimination on in Rubric settings first.")
        return redirect("hackathon_advance", slug, pk)
    if request.method == "POST":
        if not request.POST.get("confirm"):
            messages.error(request, "Tick the box to confirm the teams that go on.")
            return redirect("hackathon_advance", slug, pk)
        chosen = {int(x) for x in request.POST.getlist("advance") if x.isdigit()}
        rubric.decide(round_, teams, [team for team in teams if team.pk in chosen], by=request.user)
        messages.success(request, f"{len(chosen & {t.pk for t in teams})} of {len(teams)} teams go on from {round_.name}.")
        return redirect("hackathon_advance", slug, pk)
    rows = []
    for team in teams:
        score = rubric.team_score(round_, team)
        meets, why = rubric.meets_rule(round_, score)
        decided = rubric.outcome(round_, team)
        key_band = ""
        if score and round_.key_criterion_id:
            key_band = rubric.band_for(event, score["criteria"].get(round_.key_criterion_id), round_.key_criterion.max_marks)
        rows.append({"team": team, "score": score, "meets": meets, "why": why, "key_band": key_band,
                     "override": bool(score and score["override"]), "decided": decided,
                     "checked": decided.advanced if decided else meets})
    rows.sort(key=lambda r: -(r["score"]["total"] if r["score"] else -1))
    submitted = Assignment.objects.filter(round=round_, submitted_at__isnull=False).count()
    return render(request, "hackathon/advance.html", {
        "event": event, "round": round_, "rows": rows, "next_round": rubric.next_round(round_),
        "submitted": submitted, "total": Assignment.objects.filter(round=round_).count(), "eliminating": eliminating,
    })
