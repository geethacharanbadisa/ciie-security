"""What goes for all the mark sheets of an event, with everything that can be chosen for them, and the whole rubric as a file:
to download it, or to bring in one that was made somewhere else."""

from copy import copy

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache

from access.selectors import event_for

from . import rubric, rubric_file, services
from .forms import RubricSettingsForm
from .selectors import events_to_copy_from

BIGGEST_FILE = 1024 * 1024  # bytes


def _event(request, slug):
    return event_for(request.user, slug, "manage_fields", "judges")


def _back_to_the_settings(event):
    """Away from a hackathon, All the mark sheets is the page where they begin."""
    return redirect("rubric_settings" if event.is_hackathon else "event_mark_sheets", event.slug)


@never_cache
@login_required
def settings(request, slug):
    """The names for good and bad marks, the red flags and so on. How much each round counts is here at a hackathon only: the
    other kinds have a page for that, All the mark sheets, which leads here."""
    event = _event(request, slug)
    if request.method == "POST" and request.POST.get("action") == "copy":
        return _copy(request, event)
    form = RubricSettingsForm(request.POST or None, instance=copy(rubric.settings_for(event)),
                              rounds=list(event.rounds.all()) if event.is_hackathon else [])
    if request.method == "POST" and form.is_valid():
        services.save_settings(form.save(commit=False), form.weights())
        messages.success(request, "Rubric settings saved.")
        return _back_to_the_settings(event)
    return render(request, "judging/rubric_settings.html", {
        "event": event, "section": "rounds", "title": "Rubric settings", "forms": [form], "others": events_to_copy_from(event, request.user),
        "back": reverse("hackathon_manage_rounds" if event.is_hackathon else "event_mark_sheets", args=[slug]),
    })


def _copy(request, event):
    source = get_object_or_404(events_to_copy_from(event, request.user), pk=request.POST.get("source"))
    made = rubric.copy_rubric(source, event)
    messages.success(request, f"Copied {made} round(s) and the rubric settings from {source.title}. Rounds that already have marks were left alone.")
    return redirect("rubric_settings" if event.is_hackathon else "event_rounds", event.slug)


@login_required
def download(request, slug):
    """This event's rubric as a .json file, in the format that the page below reads."""
    event = _event(request, slug)
    response = HttpResponse(rubric_file.export_text(event), content_type="application/json; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{event.slug}-rubric.json"'
    return response


@never_cache
@login_required
def bring_in(request, slug):
    """Choose a file, see what it holds, then confirm. All of it comes in, or nothing."""
    event, problems, spec, text = _event(request, slug), [], None, ""
    if request.method == "POST":
        try:
            text = _text_of(request)
            spec = rubric_file.parse(text)
            if request.POST.get("action") == "import" and _is_brought_in(request, event, spec):
                return _back_to_the_settings(event)
        except rubric_file.RubricFileError as why:
            problems = why.problems
    return render(request, "judging/rubric_import.html", {
        "event": event, "problems": problems, "spec": spec, "plan": rubric_file.plan(event, spec) if spec else None,
        "content": text.decode("utf-8-sig") if spec and isinstance(text, bytes) else text,
    })


def _text_of(request) -> str | bytes:
    """What stands in the file: from the page that showed it, or from the file that was just chosen."""
    if request.POST.get("action") == "import":
        return request.POST.get("content", "")
    file = request.FILES.get("file")
    if file is None:
        raise rubric_file.RubricFileError(["Choose a rubric file (.json)."])
    if file.size > BIGGEST_FILE:
        raise rubric_file.RubricFileError(["That file is over 1 MB; a rubric file is much smaller."])
    return file.read()


def _is_brought_in(request, event, spec) -> bool:
    if request.POST.get("confirm") != "1":
        messages.error(request, "Tick the box to confirm the import.")
        return False
    try:
        rubric_file.apply(event, spec)
    except IntegrityError:
        raise rubric_file.RubricFileError(["Nothing was imported: the rounds changed while you were importing. Try again."]) from None
    messages.success(request, f"Rubric imported: {len(spec['rounds'])} round(s), {len(spec['bands'])} bands.")
    return True
