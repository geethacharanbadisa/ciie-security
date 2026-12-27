"""Excel files for the tests: made the way people make them, and read back."""

from io import BytesIO

from openpyxl import Workbook, load_workbook

from spreadsheets.reading import read_table
from uploads import services as uploads
from uploads.sheet import Report, Sheet


def xlsx(rows, sheets=None, name="upload.xlsx") -> BytesIO:
    """A file to upload. sheets: {the name of one more sheet: its rows}."""
    book = Workbook()
    book.active.title = "Sheet1"
    for row in rows:
        book.active.append(row)
    for title, more in (sheets or {}).items():
        sheet = book.create_sheet(title)
        for row in more:
            sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    buffer.seek(0)
    buffer.name = name
    return buffer


def rows_of(content, sheet=None) -> list[tuple]:
    """What is in a file that was downloaded: in this sheet of it, or in the first."""
    book = load_workbook(BytesIO(content))
    return list((book[sheet] if sheet else book.worksheets[0]).iter_rows(values_only=True))


def bring_in(event, kind, file, by=None, **options) -> Report:
    """Upload a sheet and change nothing on the page that asks what each column is."""
    return uploads.bring_in(Sheet.guessed(event, kind, read_table(file), **options), by=by)
