"""What most events do without: names for good and bad marks, red flags and so on, and all the mark sheets of an event as one file,
to download them or to bring in ones that were made somewhere else."""

from copy import copy

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache

from access.selectors import event_for
from ops.words import counted

from . import rubric, rubric_file, services
from .forms import ExtrasForm
from .selectors import events_to_copy_from

BIGGEST_FILE = 1024 * 1024  # bytes


def _event(request, slug):
    return event_for(request.user, slug, "manage_fields", "judges")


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
                return redirect("event_rounds", slug)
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
        raise rubric_file.RubricFileError(["Choose the file first. It ends in .json."])
    if file.size > BIGGEST_FILE:
        raise rubric_file.RubricFileError(["That file is over 1 MB. A file with mark sheets is much smaller."])
    return file.read()


def _is_brought_in(request, event, spec) -> bool:
    if request.POST.get("confirm") != "1":
        messages.error(request, "Tick the box first.")
        return False
    try:
        rubric_file.apply(event, spec)
    except IntegrityError:
        raise rubric_file.RubricFileError(["Nothing came in: somebody else changed the rounds in the same moment. Try again."]) from None
    messages.success(request, f"Done. {counted(len(spec['rounds']), 'round has its mark sheet', 'rounds have their mark sheets')} from the file.")
    return True
