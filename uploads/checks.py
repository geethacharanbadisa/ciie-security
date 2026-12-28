"""What is wrong with a sheet by itself: its columns, and its cells."""

from collections import Counter, defaultdict

from details.fields import clean_value
from people.finder import clean_id
from people.models import normalise_email
from spreadsheets.reading import column_letter, column_name, plain

from .grouping import BY_NAME, column_for, mode_of
from .headings import COUNTS_THE_ROWS
from .kinds import JOBS, MARKING, ROOMS, STUDENTS, TEAMS
from .sheet import Report


def sheet_checks(sheet) -> tuple[list[str], list[str]]:
    """(what has to be put right first, what to look at) about the columns."""
    headings, rows = sheet.table.headings, sheet.table.rows
    if not headings:
        return ["The first sheet is empty."], []
    wrong = [] if rows else ["The sheet has a header row but no data rows."]
    wrong += [f"\"{target.label}\" is required, but no column is matched to it." for target in sheet.targets if target.required and not sheet.says(target.key)]
    if sheet.kind == STUDENTS:
        if not wrong and not sheet.says("student_id", "email"):
            wrong.append("Use a column as their KL ID or their email, so people can be told apart.")
        if mode_of(sheet) != BY_NAME and not sheet.says(column_for(mode_of(sheet))):
            wrong.append("To form teams by team number, use one column as \"Team number\" (or choose Form teams by: Team name).")
    if sheet.kind == TEAMS and not sheet.says("m1_email", "m1_student_id", "m2_email", "m2_student_id"):
        wrong.append("Use at least one column as a member's email or KL ID, so the members can be found or added.")
    if sheet.kind == JOBS and not sheet.says("employee_id", "student_id"):
        wrong.append("Match an Employee ID or a KL ID column: people are matched by employee ID, then KL ID, then email.")
    if sheet.kind == MARKING and not sheet.says("room", "team", "member"):
        wrong.append("Match a Team, a team member or a Room column.")
    look_at = []
    for name, times in Counter(plain(heading) for heading in headings if heading).items():
        if times > 1:
            letters = ", ".join(column_letter(i) for i, heading in enumerate(headings) if plain(heading) == name)
            look_at.append(f"Columns {letters} have the same header \"{name}\". Check which one is matched.")
    for i, heading in enumerate(headings):
        if not heading and any(row[i] for row in rows):
            look_at.append(f"Column {column_letter(i)} (column {i + 1}) has data but no header.")
    unused = [column_name(i, headings) for i, heading in enumerate(headings)
              if heading and i not in sheet.columns.values() and plain(heading) not in COUNTS_THE_ROWS]
    if unused:
        look_at.append(f"Not matched to any field, so ignored: {'; '.join(unused)}. Match them below to use them.")
    return wrong, look_at


def row_checks(sheet) -> dict[int, list[str]]:
    """{the number of a row: what is wrong with its cells}."""
    found = Report()
    _cells(sheet, found)
    if sheet.kind == STUDENTS:
        _same_id(sheet, found)
    return found.skipped


def _cells(sheet, found) -> None:
    """What doesn't fit into its field, what is missing, and an email or an ID that stands in two rows."""
    seen = {}  # {(what it is, the email or the ID): its row}
    for row, data, _ in sheet.rows():
        for target in sheet.targets:
            if target.key not in data:
                continue
            cell, where = data[target.key], sheet.where(target)
            if target.check:
                _, problem = clean_value(target.check, cell)
                if problem:
                    found.skip(row, f"{problem}.", where)
            elif target.required and not cell:
                found.skip(row, "required, but empty.", where)
            elif target.longest and len(cell) > target.longest:
                found.skip(row, f"too long. It has {len(cell)} characters, and {target.longest} is the most.", where)
            part = target.key.partition("_")[2] if sheet.kind == TEAMS else target.key  # "m2_email" is an email too
            if part not in ("email", "student_id", "employee_id") or not cell or sheet.kind in (MARKING, ROOMS):
                continue
            if part == "student_id" and sheet.kind == STUDENTS:
                continue  # every row of a KL ID that is there twice is wrong, not only the second one
            what = part, normalise_email(cell) if part == "email" else clean_id(cell).lower()
            if what in seen:
                found.skip(row, f"\"{cell}\" is also in row {seen[what]}.", where)
            else:
                seen[what] = row


def _same_id(sheet, found) -> None:
    """The KL ID says who somebody is. When it stands in several rows none of them counts, so nobody is brought in twice or half."""
    rows_of = defaultdict(list)
    for row, data, _ in sheet.rows():
        if student_id := clean_id(data.get("student_id")):
            rows_of[student_id.lower()].append((row, student_id))
    for same in rows_of.values():
        for row, student_id in same if len(same) > 1 else ():
            others = [str(other) for other, _ in same if other != row]
            found.skip(row, f"KL ID {student_id} is also in row{'s' if len(others) > 1 else ''} {', '.join(others)}.")
