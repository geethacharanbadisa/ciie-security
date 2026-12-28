"""The pages that put every module's part together: My events, where everyone starts after signing in, the page of one event for
whoever runs it, and the one that empties an event."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache

from access.rules import Rights, is_admin
from access.selectors import event_for
from events.models import Event
from events.selectors import places
from events.services import needs_a_yes
from notices.selectors import newest_for
from ops.confirm import typed_the_phrase
from registrations.selectors import events_of
from times.selectors import next_time_of

from .behind import after_the_event, behind, certificates_of
from .cards import cards_for
from .clearing import remove_everyone, what_goes
from .exports import files_for
from .stops import stops_of


@never_cache
@login_required
def my_events(request):
    """What their jobs at events ask of them, then the events they take part in, and those behind them."""
    all_cards, takes_part, with_certificate = cards_for(request.user), events_of(request.user), certificates_of(request.user)
    cards, coming = [card for card in all_cards if not card.over], list(filter(None, [takes_part["next_up"], *takes_part["upcoming"]]))
    for place in coming:
        place.team_time = next_time_of(place)
    after = after_the_event(request.user, with_certificate)
    lines = behind([card for card in all_cards if card.over], takes_part.pop("past"), with_certificate)
    # The newest message of the organisers stands once, with the first thing that shows here about the event.
    everything = [*cards, *coming, *after, *lines]
    newest = newest_for(request.user, [one.event for one in everything])
    for one in everything:
        one.notice = newest.pop(one.event.pk, None)
    return render(request, "home/my_events.html", {"cards": cards, "after": after, "behind": lines, **takes_part})


@never_cache
@login_required
def event_home(request, slug):
    """One event with everything that belongs to it, in the order in which it happens."""
    event = event_for(request.user, slug)
    rights = Rights(request.user, event)
    return render(request, "home/event.html", {
        "event": event, "can": rights, "stops": stops_of(event, rights), "files": files_for(event, rights),
        "needs_a_yes": needs_a_yes(event, request.user), "have_a_place": places(event).exists(),
    })


@never_cache
@login_required
def clear(request, slug):
    """Admins only: take out everyone who takes part, and every team, after typing a phrase."""
    event = event_for(request.user, slug)
    if not is_admin(request.user):
        raise PermissionDenied
    back = reverse("hackathon_manage_students" if event.is_hackathon else "participants", args=[slug])
    if request.method == "POST" and typed_the_phrase(request):
        messages.success(request, _what_went(event, remove_everyone(event)))
        return redirect(back)
    title = "Remove all students and teams" if event.is_hackathon else "Remove everyone and all teams" if event.has("teams") else "Remove everyone"
    return render(request, "home/clear.html", {"event": event, "section": "students", "title": title, "back": back, "goes": what_goes(event)})


def _what_went(event, gone) -> str:
    if event.is_hackathon:
        return (f"Removed {gone['people']} students, {gone['teams']} teams, {gone['marks']} marks and {gone['allocations']} judging allocations. "
                "Faculty, rounds and the rubric were kept.")
    return "Everyone was removed, and every team." if event.has("teams") else "Everyone was removed."


@login_required
def event_by_number(request, pk):
    """From the old address of an event, which had its number, to its page. Tells the name only to those who may open it."""
    event = event_for(request.user, get_object_or_404(Event, pk=pk).slug)
    return redirect("event_home", event.slug)
