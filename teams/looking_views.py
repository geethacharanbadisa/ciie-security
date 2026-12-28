"""The pages where somebody without a team finds one, and where its leader answers them."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from . import looking
from .forms import AskForm, LookingForm
from .selectors import locked_reason, membership_of, own_place, size_limits
from .services import TeamError


@never_cache
@login_required
def find_team(request, slug):
    """The teams that have room, for somebody who is in none."""
    place = own_place(request.user, slug)
    event = place.event
    if membership_of(place) or not looking.can_ask(event):
        return redirect("own_team", slug)
    return render(request, "teams/find.html", {
        "event": event, "teams": looking.teams_to_ask(place), "largest": size_limits(event)[1], "at_once": looking.AT_ONCE,
        "locked": locked_reason(event)})


@never_cache
@login_required
def ask_team(request, slug, pk):
    """One team that has room: ask it, or take the question back."""
    place = own_place(request.user, slug)
    event, team = place.event, get_object_or_404(place.event.teams, pk=pk)
    if "back" in request.POST:
        if looking.take_back(place, team):
            messages.success(request, f"You took back your question to {team.name}.")
        return redirect("own_team", slug)
    can_be_asked = looking.can_ask(event) and not membership_of(place) and any(one == team and not one.asked for one in looking.teams_to_ask(place))
    if request.method != "POST" and not can_be_asked:
        return redirect("own_team", slug)
    form = AskForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            looking.ask(place, team, form.cleaned_data["words"])
        except TeamError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{team.name} knows that you want to join. You get an email when its leader says yes.")
        return redirect("own_team", slug)
    return render(request, "teams/ask.html", {
        "form": form, "team": team, "size": team.members.count(), "largest": size_limits(event)[1],
        "heading": f"Ask {team.name}", "title": event.title, "button": "Ask to join", "back_url": request.path.removesuffix(f"{pk}/"), "back_name": "Teams with a free place",
    })


@login_required
@require_POST
def answer(request, slug, pk):
    """The leader of a team says yes or no to somebody who wants to join it."""
    place, yes = own_place(request.user, slug), request.POST.get("answer") == "yes"
    try:
        question = looking.answer(place, pk, yes=yes)
    except TeamError as exc:
        messages.error(request, str(exc))
    else:
        name = question.registration.person.display_name
        messages.success(request, f"{name} is in your team now, and gets an email." if yes else f"You said no to {name}. They see it on their page.")
    return redirect("own_team", slug)


@never_cache
@login_required
def looking_for(request, slug):
    """The leader of a team says whether others can ask to join it, and who it looks for."""
    place = own_place(request.user, slug)
    member = membership_of(place)
    if member is None or not member.is_leader or not looking.can_ask(place.event):
        return redirect("own_team", slug)
    form = LookingForm(request.POST or None, instance=member.team)
    if request.method == "POST" and form.is_valid():
        try:
            looking.say_who(place, **form.cleaned_data)
        except TeamError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Saved.")
        return redirect("own_team", slug)
    return render(request, "layouts/boxes.html", {
        "form": form, "heading": "Who can ask to join", "title": place.event.title, "back_url": place.get_home_url(), "back_name": member.team.name,
        "lead": "People without a team see the name of yours, how many are in it, and what you write here. Nothing else.",
    })
