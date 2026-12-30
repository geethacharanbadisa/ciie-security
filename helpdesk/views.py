"""The pages about teams that need help: for the team, for its mentor, and for whoever gets every call."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.parts import RUN_EVENT
from access.rules import Rights
from access.selectors import event_for
from ops.words import counted
from teams.selectors import membership_of, own_place

from . import services
from .forms import CallForm
from .models import Call
from .selectors import ANSWERS, can_call, earlier_calls, helpers_of, open_call_of, open_calls, rules_of, who_sees_calls_of
from .services import HelpError


@never_cache
@login_required
def call(request, slug):
    """Somebody types what is wrong, for their whole team."""
    place = own_place(request.user, slug)
    event, member = place.event, membership_of(place)
    if not event.has("help"):
        raise Http404
    if member is None or not can_call(event) or open_call_of(member.team):
        return redirect("own_team", slug)
    team, form = member.team, CallForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            services.call(place, form.cleaned_data["words"])
        except HelpError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Help is called. You see here who is coming.")
        return redirect("own_team", slug)
    room = f" with your room, {team.room.name}" if team.room else ""
    return render(request, "layouts/boxes.html", {
        "form": form, "heading": "Call for help", "title": event.title, "button": "Call for help", "back_url": place.get_home_url(), "back_name": team.name,
        "lead": f"{who_sees_calls_of(team)} see it{room}.",
    })


@login_required
@require_POST
def own_solved(request, slug):
    """Somebody in the team says that it doesn't need help any more."""
    member = membership_of(own_place(request.user, slug))
    if member and (made := open_call_of(member.team)):
        services.solve(made)
        messages.success(request, "Good! The others see that it is solved.")
    return redirect("own_team", slug)


def _answer(request, made) -> None:
    """Somebody is on the way to a team, or says that its trouble is over."""
    if request.POST.get("do") == "solve":
        services.solve(made)
        messages.success(request, f"{made.team.name} doesn't need help any more.")
        return
    try:
        services.take(made, request.user)
    except HelpError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"{made.team.name} sees that you are coming.")


@login_required
@require_POST
def mentor_answers(request, slug, pk):
    job = get_object_or_404(request.user.jobs.mentors().active().select_related("event"), event__slug=slug)
    if not rules_of(job.event).mentors_too:
        raise Http404
    _answer(request, get_object_or_404(Call.objects.select_related("team"), pk=pk, team__event=job.event, team__mentor=request.user))
    return redirect("mentor_teams", slug)


@never_cache
@login_required
def who_needs_help(request, slug):
    """Every team that called, for the organisers and whoever was picked for it."""
    event = event_for(request.user, slug, ANSWERS, "help")
    calls, rights = open_calls(event), Rights(request.user, event)
    return render(request, "helpdesk/calls.html", {
        "event": event, "can": rights, "calls": calls, "waiting": sum(not call.taken_at for call in calls), "earlier": earlier_calls(event),
        "can_call": can_call(event), "picked": [helper for helper in helpers_of(event) if helper.picked] if rights.can(RUN_EVENT) else [],
        "mentors_too": event.has("mentors") and rules_of(event).mentors_too,
    })


@login_required
@require_POST
def answer(request, slug, pk):
    event = event_for(request.user, slug, ANSWERS, "help")
    _answer(request, get_object_or_404(Call.objects.select_related("team"), pk=pk, team__event=event))
    return redirect("event_help", slug)


@never_cache
@login_required
def who_gets_the_calls(request, slug):
    """An admin ticks who sees every call, besides the organisers, and says whether the mentors see those of their own teams."""
    event = event_for(request.user, slug, block="help")
    if not Rights(request.user, event).is_admin:
        raise PermissionDenied
    helpers = helpers_of(event)
    if request.method == "POST":
        picked = [helper.person for helper in helpers if str(helper.person.pk) in request.POST.getlist("ids")]
        services.set_who_gets_them(event, picked, mentors_too="mentors" in request.POST or not event.has("mentors"))
        messages.success(request, f"Saved. {_who_gets_every_call(picked)}")
        return redirect("event_help", slug)
    return render(request, "helpdesk/who_gets_the_calls.html", {"event": event, "helpers": helpers, "mentors_too": rules_of(event).mentors_too})


def _who_gets_every_call(picked) -> str:
    if not picked:
        return "The organisers see every call."
    return f"The organisers and {counted(len(picked), 'other person', 'other people')} see every call. They find the page on My events."
