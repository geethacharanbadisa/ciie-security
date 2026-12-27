"""The report of an event: what stands in it, the two pages where its organisers write, and the Word file."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.rules import can
from access.selectors import event_for

from . import services
from .forms import NamesForm, WordsForm
from .selectors import BLOCK, facts, missing, numbers_of, parts, report_of, who_was_in_charge_before
from .word import word_file

WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _event(request, slug):
    return event_for(request.user, slug, "edit_event", BLOCK)


@never_cache
@login_required
def report(request, slug):
    event = _event(request, slug)
    row, numbers = report_of(event), numbers_of(event)
    return render(request, "reports/report.html", {
        "event": event, "report": row, "numbers": numbers, "facts": facts(event, row, numbers), "parts": parts(event, row),
        "missing": missing(event, row), "with_names": can(request.user, "download", event)})


def _write(request, event, form, heading, lead):
    if request.method == "POST" and form.is_valid():
        services.change(event, **form.cleaned_data)
        messages.success(request, "Saved.")
        return redirect("event_report", event.slug)
    return render(request, "layouts/boxes.html", {
        "form": form, "heading": heading, "title": event.title, "lead": lead,
        "back_url": reverse("event_report", args=[event.slug]), "back_name": "Report"})


@never_cache
@login_required
def names(request, slug):
    event = _event(request, slug)
    form = NamesForm(request.POST or None, instance=report_of(event), before=who_was_in_charge_before(request.user, event))
    return _write(request, event, form, "Who was in charge?", "Their names and IDs stand at the top of the report.")


@never_cache
@login_required
def words(request, slug):
    event = _event(request, slug)
    form = WordsForm(request.POST or None, instance=report_of(event))
    return _write(request, event, form, "What was it about?", "This part only you can write. Leave a box empty and come back later if you like.")


@login_required
def word(request, slug):
    event = _event(request, slug)
    response = HttpResponse(word_file(event, with_names=can(request.user, "download", event)), content_type=WORD)
    response["Content-Disposition"] = f'attachment; filename="{event.slug}-report.docx"'
    return response


@login_required
@require_POST
def hand_in(request, slug):
    """It is handed in, or it isn't after all."""
    event = _event(request, slug)
    if request.POST.get("done") == "1":
        services.hand_in(event, by=request.user)
        messages.success(request, "Done. The report is handed in.")
    else:
        services.take_back(event)
    return redirect("event_report", slug)
