"""The pages about teams that need help: for the team, for its mentor and for the organisers."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.selectors import event_for
from teams.selectors import membership_of, own_place

from . import services
from .forms import CallForm
from .models import Call
from .selectors import can_call, earlier_calls, open_call_of, open_calls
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
        "lead": f"{f'{team.mentor.display_name}, your mentor, and the' if team.mentor else 'The'} organisers see it{room}.",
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
    job = get_object_or_404(request.user.jobs.mentors().active(), event__slug=slug)
    _answer(request, get_object_or_404(Call.objects.select_related("team"), pk=pk, team__event=job.event_id, team__mentor=request.user))
    return redirect("mentor_teams", slug)


@never_cache
@login_required
def who_needs_help(request, slug):
    """Every team that called, for the organisers."""
    event = event_for(request.user, slug, block="help")
    return render(request, "helpdesk/calls.html", {"event": event, "calls": open_calls(event), "earlier": earlier_calls(event), "can_call": can_call(event)})


@login_required
@require_POST
def organiser_answers(request, slug, pk):
    event = event_for(request.user, slug, block="help")
    _answer(request, get_object_or_404(Call.objects.select_related("team"), pk=pk, team__event=event))
    return redirect("event_help", slug)
