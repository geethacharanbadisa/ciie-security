"""The pages of an Excel upload: what is in the file, what each column is, what is wrong with the rows, and what happened."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.rules import Rights, can, is_admin
from access.selectors import event_for
from details.services import add_field
from mailer.models import OutboxEmail
from mailer.selectors import outlook
from spreadsheets.reading import NotExcel, column_letter, sheet_names
from spreadsheets.writing import download
from teams.selectors import size_limits

from . import grouping, kinds, replace, services
from .checks import sheet_checks
from .columns import targets
from .forms import UploadForm
from .models import ImportUpload
from .samples import sample_file, words_for_an_ai

NEW_FIELD = "__new__"  # what a column is used as, when it becomes a field of the event
FIELDS_OF = {kinds.STUDENTS: "student", kinds.FACULTY: "faculty"}  # the sheets that can add fields, and for whom
SAME_FOR_EVERY_ROW = 3  # so many things can be the same for every row
TOLD_TO_AN_AI = 30  # of the rows that stay out, so many are named in the words for an AI


def _event(request, slug, kind=None):
    """The event at this address, for whoever may upload sheets there, and this kind of them."""
    event = event_for(request.user, slug, "import", "excel")
    if kind is not None and kind not in kinds.kinds_for(event, admin=True):
        raise Http404
    if kind is not None and kind not in kinds.kinds_for(event, admin=is_admin(request.user)):
        raise PermissionDenied
    return event


def _upload(request, slug, pk, **also) -> ImportUpload:
    upload = get_object_or_404(ImportUpload, pk=pk, event__slug=slug, **also)
    upload.event = _event(request, slug, upload.kind)
    return upload


# --- 1: the file ----------------------------------------------------------------------------------------


@never_cache
@login_required
def start(request, slug):
    """Choose what the file holds, then upload it."""
    if request.method == "POST":
        return keep(request, slug, request.POST.get("kind", ""))
    event = _event(request, slug)
    return render(request, "uploads/start.html", {
        "event": event, "kinds": kinds.kinds_for(event, admin=is_admin(request.user)).items(), "chosen": request.GET.get("kind", kinds.STUDENTS),
        "form": UploadForm(), "largest_team": size_limits(event)[1],
    })


@login_required
@require_POST
def keep(request, slug, kind):
    event, form = _event(request, slug, kind), UploadForm(request.POST, request.FILES)
    try:
        if form.is_valid():
            return redirect("upload_steps", slug, services.keep_file(event, kind, form.cleaned_data["file"], request.user).pk)
        why = " ".join(form.errors["file"])
    except NotExcel as unreadable:
        why = str(unreadable)
    messages.error(request, why)
    return redirect(f"{reverse('upload_start', args=[slug])}?kind={kind}")


@login_required
def sample(request, slug, kind):
    """The sample of a sheet: its columns, an example, and what goes in them."""
    event = event_for(request.user, slug, block="excel")
    if kind not in kinds.kinds_for(event, admin=True):
        raise Http404
    return download(*sample_file(event, kind))


# --- 2 to 4: the columns, the rows, and what happened ---------------------------------------------------------


@never_cache
@login_required
def steps(request, slug, pk):
    upload = _upload(request, slug, pk)
    event, kind, action = upload.event, kinds.kind_of(upload.event, upload.kind), request.POST.get("action")
    if upload.imported_at:
        see = kinds.kind_of(event, kinds.TEAMS) if upload.result.get("teams") else kind
        return render(request, "uploads/done.html", {
            "event": event, "upload": upload, "kind": kind, "result": upload.result, "see": see, "can": Rights(request.user, event)})
    if action == "sheet":
        row = request.POST.get("header_row", "")
        services.choose_sheet(upload, request.POST.get("sheet", ""), int(row) if row.isdecimal() else 0)
        return redirect("upload_steps", slug, pk)
    may_replace = upload.kind in replace.RIGHTS and can(request.user, replace.RIGHTS[upload.kind], event)
    may_add_fields = upload.kind in FIELDS_OF and can(request.user, "manage_fields", event)
    table = services.table_of(upload)
    twice = _keep_choices(request, upload, table, may_replace, may_add_fields) if request.method == "POST" else []
    if upload.options.get("replace") and not may_replace:
        raise PermissionDenied
    sheet = services.open_sheet(upload, table)
    wrong, look_at = sheet_checks(sheet)
    ready = action in ("check", "import") and not (twice or wrong)
    old = replace.look(sheet) if ready and replace.wanted(sheet) else None
    if ready and action == "import":
        if not (old and old.remove) or request.POST.get("confirm_replace") == "1":
            services.finish(upload, sheet, by=request.user, tell=request.POST.get("email_new") == "1")
            return redirect("upload_steps", slug, pk)
        messages.error(request, "Tick the box to confirm removing the old rows that aren't in this sheet.")
    page = {"event": event, "upload": upload, "kind": kind, "sheet": sheet, "sheets": sheet_names(upload.content), "errors": twice + wrong,
            "step": 2, "may_replace": may_replace, "replacing": replace.wanted(sheet), "may_add_fields": may_add_fields,
            "sees_fields": can(request.user, "manage_fields", event), **_columns(sheet)}
    if upload.kind == kinds.STUDENTS:
        plan = grouping.plan_teams(sheet)
        page |= {"teams": grouping.preview(sheet, plan), "team_mode": plan.mode, "team_modes": grouping.MODES.items()}
        look_at = _everyone_leaves(sheet, plan, page["teams"]) + look_at + plan.warnings
    if ready:
        report = services.try_out(sheet)
        page |= {"step": 3, "report": report, "skipped": sorted(report.skipped.items()), "right": len(table.rows) - len(report.skipped),
                 "notes": [note for note in report.warnings if note not in look_at], "old": old, **_who_hears(event, len(set(report.added)))}
    why_out = [why for _, reasons in page.get("skipped", []) for why in reasons][:TOLD_TO_AN_AI]
    return render(request, "uploads/steps.html", {**page, "warnings": look_at, "for_an_ai": words_for_an_ai(event, upload.kind, why_out)})


def _who_hears(event, new_people) -> dict:
    """The box about an email to everyone who is new. It isn't ticked where a team has a leader to write to, nor when the emails would
    need more than today."""
    emails = outlook(new_people, OutboxEmail.Kind.CONFIRMATION)
    return {"new_people": new_people, "tell": not (event.has("teams") or emails.days), "how_long": emails.says if emails.days else ""}


def _keep_choices(request, upload, table, may_replace, may_add_fields) -> list[str]:
    """Keep what somebody chose on the page: what each column is, what is the same for every row, how teams are formed, and what
    becomes of the old list. Returns what can't be: two columns for the same thing."""
    chosen, twice, mapping, same, options = {}, [], upload.mapping, upload.constants, {}
    for i, heading in enumerate(table.headings):
        use = request.POST.get(f"col_{i}", "")
        if use == NEW_FIELD and may_add_fields:
            use = f"f:{add_field(upload.event, FIELDS_OF[upload.kind], heading).key}"
        if use:
            chosen.setdefault(use, []).append(i)
    labels = {target.key: target.label for target in targets(upload.event, upload.kind)}  # with the fields that were just added
    if any(name.startswith("col_") for name in request.POST):
        mapping = {key: chosen[key][0] if key in chosen else None for key in labels}
        twice = [f"Columns {' and '.join(map(column_letter, columns))} are both used as \"{labels[key]}\". Use each field once."
                 for key, columns in chosen.items() if key in labels and len(columns) > 1]
    if "const_key_0" in request.POST:
        given = ((request.POST.get(f"const_key_{i}", ""), request.POST.get(f"const_val_{i}", "").strip()) for i in range(SAME_FOR_EVERY_ROW))
        same = {key: value for key, value in given if key in labels and value and mapping.get(key) is None}
    if request.POST.get("team_mode") in grouping.MODES and upload.kind == kinds.STUDENTS:
        options["team_mode"] = request.POST["team_mode"]
    if request.POST.get("old_list") in ("add", "replace"):
        options["replace"] = may_replace and request.POST["old_list"] == "replace"
    services.keep_choices(upload, mapping, same, options)
    return twice


def _columns(sheet) -> dict:
    """The table of columns: the letter, the heading, the first cells and the use of each, and the fields that none is used as."""
    used = {i: key for key, i in sheet.columns.items()}
    columns = [{"index": i, "letter": column_letter(i), "heading": heading, "cells": [row[i] for row in sheet.table.rows if row[i]][:3], "use": used.get(i)}
               for i, heading in enumerate(sheet.table.headings)]
    same = [*sheet.same.items(), *[("", "")] * SAME_FOR_EVERY_ROW][:SAME_FOR_EVERY_ROW]
    return {"columns": columns, "unused": [target for target in sheet.targets if target.key not in sheet.columns], "same": same}


def _everyone_leaves(sheet, plan, teams) -> list[str]:
    """A warning when the column of the teams is there and empty, because that takes everybody out of their team."""
    if not teams.everyone_leaves:
        return []
    column = sheet.table.headings[sheet.columns[grouping.column_for(plan.mode)]]
    return [f"The column \"{column}\" is empty, so {teams.leaving} of these people would be taken out of the team they are in. "
            "To leave every team as it is, choose \"Skip this column\" for it."]


@login_required
def skipped(request, slug, pk):
    upload = _upload(request, slug, pk, imported_at__isnull=False)
    return download(f"{slug}-{upload.kind}-skipped-rows.xlsx", services.skipped_rows(upload))
