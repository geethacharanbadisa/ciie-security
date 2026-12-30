"""What somebody who takes part does with their own team: who is in it, the problem it picks and the idea it sends in. And what
mentors see of the teams that they guide."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.rules import Rights
from details.fields import details_of
from helpdesk.selectors import ANSWERS, can_call, open_call_of, open_calls_for, rules_of, who_sees_calls_of
from judging.selectors import answers_for, answers_of, rounds_for_students
from ops.words import in_whatsapp
from programme.selectors import today_at
from registrations.answers import unanswered
from registrations.notify import how_to_sign_in
from registrations.selectors import signup_state, why_they_stay
from results.selectors import endings_for, won_by_teams
from times.selectors import next_time, times_of, times_of_each

from . import ideas, looking, services
from .forms import IdeaForm, NewTeamForm, TeammateForm
from .selectors import closed_reason, locked_reason, membership_of, own_place, problems_of, size_limits, sorted_into, teams_to_mentor, work_of
from .services import TeamError
from .signup import bring_teammate, create_team


def _team_page(request, place, *, start=None, mate=None):
    """Someone's own team, or the boxes to start one. start and mate: what was typed for a new team, or for one more teammate,
    with what is wrong with it."""
    event, member = place.event, membership_of(place)
    team, locked, closed = member.team if member else None, locked_reason(event), closed_reason(event)
    people = list(team.members.select_related("registration__person").order_by("-is_leader", "pk")) if team else []
    low, high = size_limits(event)
    is_leader = bool(member and member.is_leader)
    can_add = is_leader and not closed and len(people) < high
    if mate and not can_add:  # there is no box any more that could say what is wrong
        for wrong in mate.errors.values():
            messages.error(request, " ".join(wrong))
    others_ask = looking.can_ask(event)  # people without a team
    questions, times, work = list(event.questions_asked()), times_of(team) if team else {}, work_of(event)
    call = open_call_of(team) if team else None
    return render(request, "teams/own_team.html", {
        "event": event, "today": today_at(event), "place": place, "team": team, "people": people, "too_few": max(low - len(people), 0),
        "locked": locked, "closed": closed, "is_leader": is_leader,
        "may_add": signup_state(event)[0],
        "start": None if team or locked else start or NewTeamForm(event=event),
        "mate": mate or TeammateForm(prefix="mate", event=event) if can_add else None,
        "asked": looking.asked_by(place) if others_ask and not team else [],
        "to_ask": sum(not one.asked for one in looking.teams_to_ask(place)) if others_ask and not team else 0,
        "who_asks": looking.who_asks(team) if is_leader and not closed else [], "is_full": len(people) >= high, "can_look": can_add and others_ask, "places": high - len(people),
        "work": work, "missing": work.missing_from(team) if team else "", "next_time": next_time(times), "rounds": rounds_for_students(event, team, times),
        "questions": questions, "unanswered": unanswered(place, questions), "about_you": details_of(event, request.user, added_only=True),
        "can_cancel": not why_they_stay(place), "call": call, "seen_by": who_sees_calls_of(team) if call else "", "can_call": can_call(event),
        "never_in": [one.registration.person for one in people if not one.registration.person.last_login] if is_leader else [],
        "way_in": in_whatsapp(how_to_sign_in(place)), "answer": answers_for(request.user, [event]).get(event.pk),
        "ending": endings_for(request.user, [event]).get(event.pk),
    })


@never_cache
@login_required
def own_team(request, slug):
    return _team_page(request, own_place(request.user, slug))


@never_cache
@login_required
@require_POST
def start_own_team(request, slug):
    """Someone without a team starts one and leads it. While people can sign up, teammates who have no place yet get one too."""
    place = own_place(request.user, slug)
    form = NewTeamForm(request.POST, event=place.event)
    if form.is_valid():
        try:
            team = create_team(place, form.cleaned_data["name"], form.teammates, may_add=signup_state(place.event)[0])
        except TeamError as exc:
            form.show(exc)
        else:
            messages.success(request, f"{team.name} is ready, and you lead it.")
            return redirect("own_team", slug)
    return _team_page(request, place, start=form)


@never_cache
@login_required
@require_POST
def add_own_teammate(request, slug):
    """The leader of a team brings one more person into it."""
    place = own_place(request.user, slug)
    form = TeammateForm(request.POST, prefix="mate", event=place.event)
    if form.is_valid():
        try:
            added = bring_teammate(place, form.teammate, may_add=signup_state(place.event)[0])
        except TeamError as exc:
            form.show(exc.lines.get(0, exc))
        else:
            messages.success(request, f"{added.person.display_name} is in your team now.")
            return redirect("own_team", slug)
    return _team_page(request, place, mate=form)


@login_required
@require_POST
def change_own_team(request, slug):
    """What takes one tap or one word. The leader can take someone out, hand over the lead, or name a team that only has a
    number; and everybody can leave."""
    place, action, chosen = own_place(request.user, slug), request.POST.get("action"), request.POST.get("member")
    try:
        if action == "remove":
            done = f"{services.remove_teammate(place, chosen).person.display_name} is not in your team any more."
        elif action == "lead":
            done = f"{services.hand_over(place, chosen).person.display_name} leads your team now."
        elif action == "rename":
            done = f"Your team is called {services.name_team(place, request.POST.get('name', '')).name} now."
        elif action == "leave":
            done = f"You left {services.leave_own_team(place).name}. You still have your place."
        else:
            raise Http404
    except TeamError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, done)
    return redirect("own_team", slug)


# --- What the team works on ---------------------------------------------------------------------


def _with_a_team(request, slug, block):
    """(their place at an event with this block, their team), or None and a word about it when they are in no team."""
    place = own_place(request.user, slug)
    if not place.event.has(block):
        raise Http404
    member = membership_of(place)
    if member is None:
        messages.info(request, "You need a team first.")
    return place, member.team if member else None


@never_cache
@login_required
def own_problem(request, slug):
    """The list of problem statements, for somebody who picks one for their team: all of them, or those of one category."""
    place, team = _with_a_team(request, slug, "problems")
    work = work_of(place.event)
    if team is None or not work.can_pick:
        return redirect(place.get_home_url())
    if request.method == "POST":
        problem = get_object_or_404(place.event.problems, pk=request.POST.get("problem"))
        try:
            ideas.pick(place, problem)
        except TeamError as exc:
            messages.error(request, str(exc))
            return redirect("own_problem", slug)
        messages.success(request, f"Your problem statement is “{problem.title}”.")
        return redirect(place.get_home_url())
    everything, show = problems_of(place.event), request.GET.get("show", "")
    parts = {name: some for name, some in sorted_into(place.event, everything).items() if name}
    return render(request, "teams/own_problem.html", {
        "event": place.event, "place": place, "team": team, "work": work, "problems": parts.get(show, everything), "show": show if show in parts else "",
        "lists": [("", "All", len(everything)), *((name, name, len(some)) for name, some in parts.items())] if parts else [],
    })


@never_cache
@login_required
def own_idea(request, slug):
    """Somebody writes down what their team wants to do, or changes it."""
    place, team = _with_a_team(request, slug, "ideas")
    work = work_of(place.event)
    if team is None or not work.can_send:
        return redirect(place.get_home_url())
    form = IdeaForm(request.POST or None, instance=team)
    if request.method == "POST" and form.is_valid():
        try:
            ideas.send_idea(place, **form.idea, category=form.category)
        except TeamError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Saved. Everyone in {team.name} can change it until the last moment.")
            return redirect(place.get_home_url())
    return render(request, "teams/own_idea.html", {
        "form": form, "event": place.event, "team": team, "until": work.until, "heading": f"Your {place.event.idea_word}",
        "title": place.event.title, "button": "Save" if team.idea_at else "Send it in", "back_url": place.get_home_url(), "back_name": team.name,
    })


# --- Mentors ------------------------------------------------------------------------------------


@never_cache
@login_required
def mentor_teams(request, slug):
    """The teams that someone mentors, and when the rounds are. Nothing on this page comes from the marks, except what each team reads
    too: whether it goes on, and what it won."""
    job = get_object_or_404(request.user.jobs.mentors().active().select_related("event"), event__slug=slug)
    teams = teams_to_mentor(job, "members__registration__person")
    times, answers, won = times_of_each(job.event, teams), answers_of(teams), won_by_teams(job.event)
    return render(request, "teams/mentor.html", {
        "event": job.event, "today": today_at(job.event, only_news=True), "rounds": job.event.rounds.all(),
        "calls": open_calls_for(job), "can_call": can_call(job.event) and rules_of(job.event).mentors_too,
        "sees_every_call": job.event.has("help") and Rights(request.user, job.event).can(ANSWERS),
        "teams": [(team, [member.registration.person for member in team.members.all()], times[team.pk], answers.get(team.pk), won.get(team.pk)) for team in teams],
    })
