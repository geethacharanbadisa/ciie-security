"""The steps of an upload: keep the file, choose what its columns are, try it out, and bring its rows in."""

import re

from django.db import transaction
from django.utils import timezone

from judging.selectors import who_changes_floors
from ops.copies import copy_to
from ops.words import counted
from registrations.models import Registration
from registrations.notify import tell_all_added
from spreadsheets.reading import Table, read_table, sheet_names
from spreadsheets.writing import Book

from . import kinds, replace
from .checks import row_checks
from .columns import guess, targets
from .jobs import bring_in_jobs, bring_in_judges
from .kinds import kind_of
from .marking import bring_in_marking
from .models import ImportMapping, ImportUpload
from .people import bring_in_people
from .rooms import bring_in_rooms
from .sheet import Report, Sheet
from .teams import bring_in_teams

HOW = {kinds.STUDENTS: bring_in_people, kinds.TEAMS: bring_in_teams, kinds.FACULTY: bring_in_judges, kinds.JOBS: bring_in_jobs,
       kinds.ROOMS: bring_in_rooms, kinds.MARKING: bring_in_marking}
SAY_WHERE = (kinds.STUDENTS, kinds.TEAMS, kinds.MARKING)  # these can send a judge or a mentor to rooms on more than one floor
LISTS_OF_TEAMS = {kinds.STUDENTS: kinds.TEAMS, kinds.TEAMS: kinds.STUDENTS}  # one row per person, or one per team: easy to mix up
WHO = re.compile(r"(m\d+_)?(student_id|email)")  # the columns that tell people apart, in either of them


# --- The file and its columns --------------------------------------------------------------------------


def keep_file(event, kind, file, by) -> ImportUpload:
    """Step 1. NotExcel says that the file can't be read."""
    content = file.read()
    sheet_names(content)
    upload = ImportUpload(event=event, kind=kind, user=by, filename=file.name, content=content, options={"chosen": kind})
    _see_what_it_is(upload)
    upload.save()
    return upload


def choose_sheet(upload, name, heading_row) -> None:
    """Another sheet of the file, or one with its headings in another row. What its columns are is guessed again."""
    upload.sheet_name, upload.header_row, upload.mapping = name[:100], heading_row, {}
    _see_what_it_is(upload)
    upload.save(update_fields=["sheet_name", "header_row", "mapping", "kind"])


def keep_choices(upload, mapping, same, options) -> None:
    """What somebody chose on the page: what each column is, what is the same for every row, and the rest: how teams are formed,
    and what becomes of the old list."""
    upload.mapping, upload.constants, upload.options = mapping, same, upload.options | options
    upload.save(update_fields=["mapping", "constants", "options"])


def _see_what_it_is(upload) -> None:
    """A list of teams has one row per person or one row per team. Its headings tell which, whatever somebody chose."""
    other = LISTS_OF_TEAMS.get(upload.kind) if upload.event.has("teams") else None
    if other:
        table = table_of(upload)
        says_who = [_says_who_is_in_which_team(_columns_of(upload.event, kind, table)) for kind in (upload.kind, other)]
        if says_who == [False, True]:
            upload.kind = other


def _says_who_is_in_which_team(columns) -> bool:
    return any(key in columns for key in ("team", "team_number")) and any(map(WHO.fullmatch, columns))


def _columns_of(event, kind, table) -> dict[str, int]:
    """What the columns of a sheet probably are: the same as in the last sheet like it, or else what its headings sound like."""
    last = ImportMapping.objects.filter(event=event, kind=kind).first()
    return guess(table.headings, targets(event, kind), last.mapping if last else None)


def table_of(upload) -> Table:
    return read_table(upload.content, upload.sheet_name, upload.header_row)


def open_sheet(upload, table) -> Sheet:
    """The sheet as somebody has set it up so far: with the columns they chose, or else the likely ones."""
    event, wanted = upload.event, targets(upload.event, upload.kind)
    if upload.mapping:
        keys = {target.key for target in wanted}
        columns = {key: i for key, i in upload.mapping.items() if key in keys and i is not None and i < len(table.headings)}
    else:
        columns = _columns_of(event, upload.kind, table)
    return Sheet(event, upload.kind, table, wanted, columns, upload.constants, upload.options)


# --- Bringing it in ------------------------------------------------------------------------------------


@transaction.atomic
def bring_in(sheet, by=None) -> Report:
    """Bring the rows of a sheet into its event. A row that something is wrong with stays out and leaves nothing behind. With "Replace
    the old list", the old teams go before, because the sheet makes them again, and people who aren't in it go after."""
    wrong, replacing = row_checks(sheet), replace.wanted(sheet)
    old = replace.carry_out(sheet, by) if replacing and sheet.kind == kinds.TEAMS else None
    report = HOW[sheet.kind](sheet, {number for number in sheet.table.numbers if number not in wrong}, by)
    if sheet.kind in SAY_WHERE:
        report.warnings += who_changes_floors(sheet.event).values()
    report.skipped = wrong | report.skipped
    if replacing:
        old = old or replace.carry_out(sheet, by)
        report.removed, report.kept = old.removed, [f"{name}: {why}" for name, why in old.kept]
    return report


class _TakenBack(Exception):
    pass


def try_out(sheet) -> Report:
    """Step 3: what bringing it in would do, without doing it."""
    try:
        with transaction.atomic():
            report = bring_in(sheet)
            raise _TakenBack
    except _TakenBack:
        return report


@transaction.atomic
def finish(upload, sheet, *, by, tell) -> None:
    """Step 4: bring it in, and keep what happened. tell: email those who are new to the event. Two taps on the button do it once."""
    if ImportUpload.objects.select_for_update().filter(pk=upload.pk, imported_at=None).values_list("pk", flat=True).first() is None:
        return
    report = bring_in(sheet, by)
    new = Registration.objects.filter(pk__in=report.added, added_email_at=None).select_related("person", "event")
    told = tell_all_added(list(new)) if tell and not upload.event.is_draft else 0
    upload.result = {
        "summary": _in_words(kind_of(upload.event, upload.kind), report), "added": report.created, "updated": report.updated,
        "teams": report.teams, "emailed": told, "skipped": report.skipped, "warnings": report.warnings, "removed": report.removed, "kept": report.kept}
    upload.imported_at = timezone.now()
    upload.save(update_fields=["result", "imported_at"])
    ImportMapping.objects.update_or_create(event=upload.event, kind=upload.kind, defaults={
        "mapping": {key: sheet.table.headings[i] for key, i in sheet.columns.items()}})


def _in_words(kind, report) -> str:
    """What it did: "36 people added. The sheet has 12 teams.\""""
    said = f"{kind.count(report.created)} added" + (f", {report.updated} updated" if report.updated else "")
    teams = f" The sheet has {counted(report.teams, 'team')}." if report.teams else ""
    return said + "." + teams + (f" {kind.count(len(report.removed))} removed (not in the new sheet)." if report.removed else "")


def skipped_rows(upload) -> bytes:
    """An Excel file of the rows that stayed out, each with its number and why, to put right and upload again."""
    table = table_of(upload)
    cells = dict(zip(table.numbers, table.rows))
    skipped = sorted((int(number), reasons) for number, reasons in upload.result.get("skipped", {}).items())
    book = Book()
    book.add("Skipped rows", ["Sheet row", "Why it was skipped", *table.headings],
             [[number, " ".join(reasons), *cells.get(number, [])] for number, reasons in skipped], text_columns=table.headings)
    return book.content()


def set_up_like(event, old, how_far) -> None:
    """A new event knows the columns of the sheets that another one had, so a sheet with the same columns needs no choosing."""
    copy_to(event, ImportMapping.objects.filter(event=old))
