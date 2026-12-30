"""Who goes where: the room, the mentor and the judges of every team on one page, and a plan that gives them all out in one go."""

from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import QueryDict
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.text import get_text_list
from django.views.decorators.cache import never_cache

from access.models import EventJob
from access.parts import RUN_EVENT
from access.rules import Rights
from access.selectors import event_for
from teams.selectors import space_in

from .forms import PlanForm
from .plan import ABOUT_AS_MANY, JUDGES, MENTORS, ROOMS, Plan, from_to
from .planner import make_plan


def _may_plan(rights, event) -> bool:
    return rights.can("edit_teams") and (rights.can("edit_allocations") or not event.has("judges"))


@never_cache
@login_required
def who_goes_where(request, slug):
    """How it is now, and the questions before a new plan."""
    event = event_for(request.user, slug, RUN_EVENT, "rooms")
    now = Plan(event)
    return _how_it_is(request, now, PlanForm(request.GET if "per_team" in request.GET or "keep" in request.GET else None, now=now))


def _how_it_is(request, now, form):
    event, rights = now.event, Rights(request.user, now.event)
    jobs, given, late = event.jobs.active(), now.given_out, now.late_teams
    return render(request, "judging/who_goes_where.html", {
        "event": event, "can": rights, "may_plan": _may_plan(rights, event), "form": form, "plan": now, "is_empty": not any(given.values()),
        "space": space_in(event), "late": late, "only_too_many": set(late) <= set(now.too_many),
        "what_it_takes": get_text_list([name for what, name in ((ROOMS, "a room"), (MENTORS, "a mentor"), (JUDGES, "judges")) if given[what]], "and"),
        "find_them_a_place": f"{reverse('event_plan', args=[event.slug])}?{urlencode(form.answers_for_the_rest)}", "fairer": _fairer(now, form),
        "nobody": not jobs.filter(job__in=[EventJob.Job.JUDGE, EventJob.Job.MENTOR]).exists(),
        "no_round": event.has("judges") and not now.rounds,
    })


def _fairer(now, form) -> dict | None:
    """After a choice between two rounds some judges have many teams left, and others few. What it would be like if the website shared the
    teams out again, where that is better."""
    round_ = now.after_a_choice
    if round_ is None or not any(loads := now.loads(round_)) or loads[-1] - loads[0] <= ABOUT_AS_MANY:
        return None
    answers = urlencode([(name, one) for name, one in form.answers_for_the_rest if (name, one) != ("keep", JUDGES)])
    again = PlanForm(QueryDict(answers), now=now)
    new = make_plan(now.event, again.wishes()).loads(round_) if again.is_valid() else loads
    if new[-1] - new[0] >= loads[-1] - loads[0]:
        return None
    return {"round": round_, "few": loads[0], "many": loads[-1], "each": from_to(new[0], new[-1]), "url": f"{reverse('event_plan', args=[now.event.slug])}?{answers}"}


@never_cache
@login_required
def plan(request, slug):
    """What the website would do after these answers. It does so when somebody presses the button, if nothing has changed meanwhile."""
    event = event_for(request.user, slug, "edit_teams", "rooms")
    if not _may_plan(Rights(request.user, event), event):
        raise PermissionDenied
    if request.method != "POST" and not request.GET:
        return redirect("event_who_goes_where", slug)
    now, answers = Plan(event), request.POST if request.method == "POST" else request.GET
    form = PlanForm(answers, now=now)
    if not (now.teams and now.rooms and form.is_valid()):
        return _how_it_is(request, now, form)
    new, wishes = make_plan(event, form.wishes()), form.wishes()
    late = {team.pk for team in now.late_teams} if wishes.keep.issuperset(what for what, teams in now.given_out.items() if teams) else ()
    here = f"{reverse('event_plan', args=[slug])}?{urlencode(form.answers)}"
    if request.method == "POST":
        if new.mark != request.POST.get("mark"):
            messages.warning(request, "Something has changed since you saw the plan, so this is a new one. Look at it once more.")
            return redirect(f"{here}&mix={wishes.mix}")
        new.carry_out(by=request.user)
        messages.success(request, "Saved. Everybody sees their own teams and rooms when they sign in.")
        return redirect("event_who_goes_where", slug)
    return render(request, "judging/plan.html", {
        "event": event, "plan": new, "late": [team for team in new.teams if team.pk in late], "answers": [*form.answers, ("mix", wishes.mix)], "again": f"{here}&mix={wishes.mix + 1}",
        "change": f"{reverse('event_who_goes_where', args=[slug])}?{urlencode(form.answers)}",
    })
