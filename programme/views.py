"""The plan of the day and the news of an event: the pages where its organisers write them, and the top of the event's pages, which
everybody reads."""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from access.rules import Rights
from access.selectors import event_for
from events.models import Event
from events.selectors import places
from ops.words import counted

from . import services
from .forms import LaterForm, NewsForm, PlanForm
from .selectors import news_of, plan_of, today_at


def _may_read(person, event) -> bool:
    """Everybody reads what the website shows of an event. One for practice is only for whoever takes part or helps."""
    rights = Rights(person, event)
    return not event.is_practice or rights.is_admin or bool(rights.jobs) or (person.is_authenticated and places(event).filter(person=person).exists())


@never_cache
@require_safe
def today(request, slug):
    """The top of an event's page once more, for somebody who has it open. There is nothing in the answer when nothing is new."""
    event = get_object_or_404(Event, slug=slug)
    shown = today_at(event, only_news=request.GET.get("only") == "news")
    if shown is None or not _may_read(request.user, event):
        raise Http404
    if request.GET.get("seen") == shown.seen:
        return HttpResponse(status=204)
    return render(request, "programme/_today.html", {"today": shown})


# --- The plan ---------------------------------------------------------------------------------------


@never_cache
@login_required
def plan(request, slug):
    """The plan as everyone reads it, for the organisers."""
    event = event_for(request.user, slug, block="plan")
    points, whole = list(event.plan.all()), plan_of(event)
    ahead = next((str(point.pk) for point in points if point.starts_at > timezone.now()), None)
    later = LaterForm(points=points, several_days=len(whole.days) > 1) if ahead else None
    if later:
        later.initial["first"] = ahead
    return render(request, "programme/plan.html", {
        "event": event, "can": Rights(request.user, event), "points": points, "plan": whole, "later": later,
        "has_rounds": len(whole.lines) > len(points)})


@never_cache
@login_required
def plan_change(request, slug):
    """The whole plan in one box, to write it or to change it."""
    event = event_for(request.user, slug, "edit_event", "plan")
    form = PlanForm(request.POST or None, event=event)
    if request.method == "POST" and form.is_valid():
        services.write_plan(event, form.cleaned_data["plan"])
        messages.success(request, "Saved. This is how everyone reads it." if form.cleaned_data["plan"] else "The plan is empty now.")
        return redirect("day_plan", slug)
    return render(request, "programme/plan_change.html", {
        "form": form, "heading": "Change the plan" if form.now else "Write the plan", "title": event.title,
        "back_url": reverse("day_plan", args=[slug]), "back_name": "Plan of the day",
        "rounds": [line for line in plan_of(event).lines if line.is_round]})


@login_required
@require_POST
def plan_later(request, slug):
    """Things take longer: from one line on, everything is later. Or earlier."""
    event = event_for(request.user, slug, "edit_event", "plan")
    form = LaterForm(request.POST, points=event.plan.all(), several_days=False)
    if not form.is_valid():
        messages.error(request, "Choose from which one on, and how many minutes.")
        return redirect("day_plan", slug)
    way, minutes = "earlier" if request.POST.get("way") == "earlier" else "later", form.cleaned_data["minutes"]
    moved = counted(services.move_from(form.first_chosen, -minutes if way == "earlier" else minutes), "line is", "lines are")
    messages.success(request, f"{moved} {counted(minutes, 'minute')} {way} now. Everyone sees it on the event's page.")
    return redirect("day_plan", slug)


# --- News -------------------------------------------------------------------------------------------


@never_cache
@login_required
def news(request, slug):
    """What is new, and a box for one line more. It is on the event's page as soon as the button is pressed."""
    event = event_for(request.user, slug, "edit_event", "news")
    form = NewsForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        services.tell(event, request.user, form.cleaned_data["words"])
        messages.success(request, "Everyone sees it once the event is on the website." if event.is_draft else "It is on the event's page now.")
        return redirect("event_news", slug)
    shown, every = news_of(event), list(event.news.select_related("written_by"))
    for line in every:
        words = f"*{event.title}*\n{line.words}\n{settings.SITE_URL}{event.get_absolute_url()}"
        line.whatsapp, line.is_shown = f"https://wa.me/?{urlencode({'text': words})}", line in shown
    return render(request, "programme/news.html", {
        "event": event, "form": form, "shown": [line for line in every if line.is_shown], "gone": [line for line in every if not line.is_shown]})


@login_required
@require_POST
def news_remove(request, slug, pk):
    event = event_for(request.user, slug, "edit_event", "news")
    services.take_down(get_object_or_404(event.news, pk=pk))
    messages.success(request, "It is gone from the event's page.")
    return redirect("event_news", slug)
