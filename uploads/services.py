"""The steps of an upload: keep the file, choose what its columns are, try it out, and bring its rows in."""

from django.db import transaction
from django.utils import timezone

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


# --- The file and its columns --------------------------------------------------------------------------


def keep_file(event, kind, file, by) -> ImportUpload:
    """Step 1. NotExcel says that the file can't be read."""
    content = file.read()
    sheet_names(content)
    return ImportUpload.objects.create(event=event, kind=kind, user=by, filename=file.name, content=content)


def choose_sheet(upload, name, heading_row) -> None:
    """Another sheet of the file, or one with its headings in another row. What its columns are is guessed again."""
    upload.sheet_name, upload.header_row, upload.mapping = name[:100], heading_row, {}
    upload.save(update_fields=["sheet_name", "header_row", "mapping"])


def table_of(upload) -> Table:
    return read_table(upload.content, upload.sheet_name, upload.header_row)


def open_sheet(upload, table) -> Sheet:
    """The sheet as somebody has set it up so far: with the columns they chose, or else the ones of the last sheet like it, or else
    the ones that its headings sound like."""
    event, wanted = upload.event, targets(upload.event, upload.kind)
    if upload.mapping:
        keys = {target.key for target in wanted}
        columns = {key: i for key, i in upload.mapping.items() if key in keys and i is not None and i < len(table.headings)}
    else:
        last = ImportMapping.objects.filter(event=event, kind=upload.kind).first()
        columns = guess(table.headings, wanted, last.mapping if last else None)
    return Sheet(event, upload.kind, table, wanted, columns, upload.constants, upload.options)


# --- Bringing it in ------------------------------------------------------------------------------------


@transaction.atomic
def bring_in(sheet, by=None) -> Report:
    """Bring the rows of a sheet into its event. A row that something is wrong with stays out and leaves nothing behind. With "Replace
    the old list", the old teams go before, because the sheet makes them again, and people who aren't in it go after."""
    wrong, replacing = row_checks(sheet), replace.wanted(sheet)
    old = replace.carry_out(sheet, by) if replacing and sheet.kind == kinds.TEAMS else None
    report = HOW[sheet.kind](sheet, {number for number in sheet.table.numbers if number not in wrong}, by)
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
    kind = kind_of(upload.event, upload.kind)
    removed = f" {kind.count(len(report.removed))} removed (not in the new sheet)." if report.removed else ""
    upload.result = {
        "summary": f"{kind.count(report.created)} added, {report.updated} updated.{removed}", "added": report.created, "updated": report.updated,
        "emailed": told, "skipped": report.skipped, "warnings": report.warnings, "removed": report.removed, "kept": report.kept}
    upload.imported_at = timezone.now()
    upload.save(update_fields=["result", "imported_at"])
    ImportMapping.objects.update_or_create(event=upload.event, kind=upload.kind, defaults={
        "mapping": {key: sheet.table.headings[i] for key, i in sheet.columns.items()}})


def skipped_rows(upload) -> bytes:
    """An Excel file of the rows that stayed out, each with its number and why, to put right and upload again."""
    table = table_of(upload)
    cells = dict(zip(table.numbers, table.rows))
    skipped = sorted((int(number), reasons) for number, reasons in upload.result.get("skipped", {}).items())
    book = Book()
    book.add("Skipped rows", ["Sheet row", "Why it was skipped", *table.headings],
             [[number, " ".join(reasons), *cells.get(number, [])] for number, reasons in skipped], text_columns=table.headings)
    return book.content()
