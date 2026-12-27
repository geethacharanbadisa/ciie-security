"""The two pages about how an event was: the questions for whoever was there, and the answers for its organisers."""

import segno
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache

from access.selectors import event_for
from events.models import Event
from people.decorators import profile_required
from people.navigation import next_page

from . import services
from .forms import FeedbackForm
from .selectors import BLOCK, closes_at, how_it_was, opens_at, place_of


def _when(event) -> dict:
    """When people can answer, for the templates."""
    now, opens, closes = timezone.now(), opens_at(event), closes_at(event)
    return {"opens_at": opens, "closes_at": closes, "is_early": now < opens, "is_closed": now >= closes}


@never_cache
@profile_required
def say(request, slug):
    """Three questions, or why somebody can't answer them now. The QR code at the end of an event leads here."""
    event = get_object_or_404(Event.objects.with_block(BLOCK).filter(status=Event.Status.PUBLISHED), slug=slug)
    place, when = place_of(event, request.user), _when(event)
    if place is None or when["is_early"] or when["is_closed"]:
        return render(request, "feedback/not_now.html", {"event": event, **when})
    before, came_from = getattr(place, "feedback", None), next_page(request)
    form = FeedbackForm(request.POST or None, instance=before)
    if request.method == "POST" and form.is_valid():
        services.say(place, **form.cleaned_data)
        messages.success(request, "Thank you!")
        return redirect(came_from or "my_events")
    return render(request, "feedback/say.html", {
        "form": form, "heading": "How was it?", "title": event.title, "button": "Change it" if before else "Send",
        "lead": "It takes a minute. The organisers read your answer without your name.",
        "back_url": came_from or reverse("my_events"), "back_name": "Back" if came_from else "My events"})


@never_cache
@login_required
def answers(request, slug):
    """What everyone said, without their names, and the QR code to show at the end."""
    event = event_for(request.user, slug, block=BLOCK)
    address = f"{settings.SITE_URL}{reverse('say_how_it_was', args=[slug])}"
    return render(request, "feedback/answers.html", {
        "event": event, "how": how_it_was(event), "address": address, **_when(event),
        "qr": segno.make_qr(address, error="m").svg_inline(scale=8, border=4, omitsize=True)})
