"""The report of an event as a Word file: the facts in a table, what the event was about, and who came. What only people can add,
such as the photos and the signature, has its place."""

import re
from io import BytesIO

from django.conf import settings
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from events.selectors import places
from ops.logo import logo_on_white

from .selectors import facts, numbers_of, parts, report_of

FONT, NAVY, GREY = "Calibri", RGBColor(0x00, 0x30, 0x49), RGBColor(0x59, 0x59, 0x59)
LINES = "BFBFBF"  # of the tables
PAGE = Cm(21), Cm(29.7)  # A4
SIDE = Cm(2.2)
INSIDE = PAGE[0] - 2 * SIDE
NOT_FOR_WORD = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _clean(text) -> str:
    """Without the few characters that a Word file can't hold."""
    return NOT_FOR_WORD.sub("", str(text))


# --- How it looks -----------------------------------------------------------------------------------


def _style(document, name, *, size, before=0, after=6, bold=False, colour=None):
    style = document.styles[name]
    fonts = style.element.get_or_add_rPr().get_or_add_rFonts()
    fonts.attrib.clear()  # the font of the theme would win
    style.font.name, style.font.size, style.font.bold, style.font.italic = FONT, Pt(size), bold, False
    if colour is not None:
        style.font.color.rgb = colour
    style.paragraph_format.space_before, style.paragraph_format.space_after = Pt(before), Pt(after)


def _empty_document(title):
    document = Document()
    page = document.sections[0]
    page.page_width, page.page_height = PAGE
    page.left_margin = page.right_margin = page.top_margin = page.bottom_margin = SIDE
    _style(document, "Normal", size=11)
    _style(document, "Title", size=22, after=2, bold=True, colour=NAVY)
    _style(document, "Heading 1", size=14, before=16, after=4, bold=True, colour=NAVY)
    _style(document, "List Bullet", size=11, after=2)
    _style(document, "Footer", size=9, after=0, colour=GREY)
    line = document.styles["Title"].element.pPr.find(qn("w:pBdr"))  # the usual title has a line under it
    if line is not None:
        document.styles["Title"].element.pPr.remove(line)
    about = document.core_properties
    about.title, about.author, about.last_modified_by, about.comments = _clean(title), settings.CLUB_NAME, settings.CLUB_NAME, ""
    return document


def _footer(document, words) -> None:
    """The name of the event on the left and the number of the page on the right."""
    line, stops = document.sections[0].footer.paragraphs[0], document.styles["Footer"].paragraph_format.tab_stops
    stops.clear_all()
    stops.add_tab_stop(INSIDE, WD_TAB_ALIGNMENT.RIGHT)
    line.add_run(f"{_clean(words)}\t")
    number = OxmlElement("w:fldSimple")
    number.set(qn("w:instr"), "PAGE")
    number.append(line.add_run("1")._r)  # Word puts the right one in its place
    line._p.append(number)


def _table(document, widths):
    """A table with thin lines and no rows yet."""
    table = document.add_table(rows=0, cols=len(widths))
    table.autofit = False
    for column, width in zip(table.columns, widths, strict=True):
        column.width = width
    look = table._tbl.tblPr
    lines, room = OxmlElement("w:tblBorders"), OxmlElement("w:tblCellMar")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        line = OxmlElement(f"w:{side}")
        for name, value in (("val", "single"), ("sz", "4"), ("space", "0"), ("color", LINES)):
            line.set(qn(f"w:{name}"), value)
        lines.append(line)
    for side, twips in (("top", "50"), ("left", "110"), ("bottom", "50"), ("right", "110")):
        space = OxmlElement(f"w:{side}")
        space.set(qn("w:w"), twips)
        space.set(qn("w:type"), "dxa")
        room.append(space)
    look.insert_element_before(lines, "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook")  # Word wants them in this order
    look.insert_element_before(room, "w:tblLook")
    return table


def _row(table, texts, *, bold=()) -> None:
    for i, (cell, text) in enumerate(zip(table.add_row().cells, texts, strict=True)):
        line = cell.paragraphs[0]
        line.paragraph_format.space_after = Pt(0)
        line.add_run(_clean(text)).bold = i in bold


def _to_fill_in(document, words) -> None:
    run = document.add_paragraph().add_run(f"[{words}]")
    run.italic, run.font.color.rgb = True, GREY


# --- What stands in it ------------------------------------------------------------------------------


def _signature(document, name) -> None:
    line = document.add_paragraph()
    line.paragraph_format.space_before, line.alignment = Pt(40), WD_ALIGN_PARAGRAPH.RIGHT
    line.add_run("Signature of the faculty in charge" + (f", {_clean(name)}" if name else ""))


def _part(document, part) -> None:
    document.add_heading(part.title, level=1)
    if part.text:
        for paragraph in filter(str.strip, _clean(part.text).splitlines()):
            document.add_paragraph(paragraph)
    for words, lines in part.lists:
        if words:
            document.add_paragraph(words).paragraph_format.keep_with_next = True
        for line in lines:
            document.add_paragraph(_clean(line), style="List Bullet")
    if part.is_written and not part.text:
        _to_fill_in(document, "Write it here")


def _everyone_who_came(document, event) -> None:
    """A page of its own, or more, with a table whose headings come again on each page."""
    came = places(event).who_came().select_related("person", "team_membership__team")
    everyone = sorted(came, key=lambda place: place.person.display_name.lower())
    document.add_heading("Everyone who came", level=1).paragraph_format.page_break_before = True
    has_teams = event.has("teams")
    table = _table(document, [Cm(1.2), Cm(6.4), Cm(4.5), INSIDE - Cm(12.1)])
    _row(table, ["", "Name", "KL ID" if event.kl_only else "KL ID or college", "Team" if has_teams else "Branch"], bold=range(4))
    again = OxmlElement("w:tblHeader")
    table.rows[0]._tr.get_or_add_trPr().append(again)
    for n, place in enumerate(everyone, start=1):
        person = place.person
        last = place.team.name if has_teams and place.is_in_a_team else "" if has_teams else person.branch
        _row(table, [n, person.display_name, person.student_id or person.employee_id or person.institution, last])


def word_file(event, *, with_names: bool) -> bytes:
    """with_names: with the list of everyone who came."""
    report, numbers = report_of(event), numbers_of(event)
    document = _empty_document(f"Report: {event}")
    _footer(document, f"{event}, {event.days}")
    logo = BytesIO()
    logo_on_white().save(logo, "PNG")
    document.add_picture(logo, width=Cm(5))
    document.add_paragraph("Report: " + _clean(event), style="Title")
    table = _table(document, [Cm(4.8), INSIDE - Cm(4.8)])
    for what, value in facts(event, report, numbers):
        _row(table, [what, value], bold=[0])
    _signature(document, report.faculty_name)
    for part in parts(event, report):
        _part(document, part)
    document.add_heading("Pictures", level=1)
    _to_fill_in(document, "Put the photos here, and the poster if there was one")
    if with_names and numbers.came:
        _everyone_who_came(document, event)
    file = BytesIO()
    document.save(file)
    return file.getvalue()
