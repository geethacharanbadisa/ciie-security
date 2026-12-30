"""All the mark sheets of an event as one file, to download and to bring in again, and what most of them do without: names for good and
bad marks, red flags and so on."""

from copy import copy

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache

from access.selectors import event_for
from ops import json_files
from ops.words import counted

from . import rubric, rubric_changes, rubric_file, services
from .forms import ExtrasForm
from .selectors import events_to_copy_from


def _event(request, slug):
    return event_for(request.user, slug, "edit_rounds", "judges")


@never_cache
@login_required
def settings(request, slug):
    """What else can stand on the mark sheets. The page All the mark sheets (manage_views.py) leads here."""
    event = _event(request, slug)
    if request.method == "POST" and request.POST.get("action") == "copy":
        return _copy(request, event)
    form = ExtrasForm(request.POST or None, instance=copy(rubric.settings_for(event)))
    if request.method == "POST" and form.is_valid():
        services.save_settings(form.save(commit=False), {})
        messages.success(request, "Saved.")
        return redirect("event_mark_sheets", slug)
    return render(request, "judging/rubric_settings.html", {"event": event, "form": form, "others": events_to_copy_from(event, request.user)})


def _copy(request, event):
    source = get_object_or_404(events_to_copy_from(event, request.user), pk=request.POST.get("source"))
    stay = sum(rubric.has_marks(round_) for round_ in event.rounds.all())
    rubric.copy_rubric(source, event)
    messages.success(request, f"The rounds and mark sheets are the same as at {source.title} now." + (
        f" {counted(stay, 'round')} here stayed the same, because there are marks." if stay else ""))
    return redirect("event_rounds", event.slug)


@login_required
def download(request, slug):
    """The mark sheets as they are now, or the usual ones while there are none: a file to fill in for the page below."""
    event = _event(request, slug)
    response = HttpResponse(rubric_file.as_text(rubric_file.for_download(event)), content_type="application/json; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{event.slug}-mark-sheets.json"'
    return response


@never_cache
@login_required
def bring_in(request, slug):
    """Choose a file or paste it, see what it would change, then say yes. All of it comes in, or nothing."""
    event, text, plan, problems = _event(request, slug), "", None, []
    if request.method == "POST":
        try:
            text = json_files.given(request)
            spec = rubric_file.parse(text)
            if request.POST.get("action") == "bring-in":
                rubric_changes.bring_in(event, spec)
                messages.success(request, "Done. The mark sheets are as in the file now.")
                return redirect("event_rounds", slug)
            plan = rubric_changes.plan(event, spec)
        except json_files.FileError as why:
            problems = why.problems
        except IntegrityError:
            problems = ["Somebody else changed the rounds in the same moment, so nothing came in. Try again."]
    return render(request, "judging/rubric_import.html", {
        "event": event, "heading": "Mark sheets from a file", "back_url": reverse("event_rounds", args=[slug]), "back_name": "Rounds",
        "plan": plan, "problems": problems, "text": text, "for_an_ai": rubric_file.words_for_an_ai(event, problems),
        "has_rounds": event.rounds.exists()})
