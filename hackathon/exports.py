"""The Excel files that only a hackathon has: its rooms floor by floor, and whether the faculty were here."""

from spreadsheets.writing import Book


def floors_file(event, floors, with_progress) -> tuple[str, bytes]:
    """The rooms of the page By floor (by_floor.py), with a row for each team. with_progress: also whose marks are in."""
    rows = []
    for (block, floor), rooms in floors:
        for room in rooms:
            about_the_room = [block, floor, room["room"].name, room["room"].capacity, ", ".join(str(f["faculty"]) for f in room["faculty"])]
            rows += [about_the_room + _about(team, with_progress) for team in room["teams"]] or [about_the_room + [""] * 7]
    book = Book()
    book.add("By floor", ["Block", "Floor", "Room", "Max teams", "Faculty", "Team no", "Team", "Members", "Project", "Category",
                          "Attendance (last taken)", "Marking (done or pending, never marks)"], rows, text_columns=["Team no"])
    return f"{event.slug}-by-floor.xlsx", book.content()


def _about(seen, with_progress) -> list:
    team, came = seen["team"], seen["came"]
    return [team.number, team.name, ", ".join(seen["members"]), team.project_title, team.category,
            f"{came['name']}: {came['here']} of {came['total']}" if came else "Not taken",
            ", ".join(f"{judge}: {'done' if is_in else 'pending'}" for judge, is_in in seen["progress"]) if with_progress else ""]


def faculty_here_file(event, marks) -> tuple[str, bytes]:
    """Whether the faculty were here, round by round. What was noted and taken back stands on a page of its own."""
    def row(mark):
        return [mark.round.name, str(mark.faculty), mark.faculty.person.employee_id, "Present" if mark.present else "Absent",
                mark.marked_by.display_name, mark.marked_at]

    book, headings = Book(), ["Round", "Faculty", "Employee ID", "Mark", "Marked by", "Marked at"]
    book.add("Faculty attendance", headings, [row(mark) for mark in marks if not mark.undone_at], text_columns=["Employee ID"])
    book.add("Undone and replaced", [*headings, "Undone by", "Undone at", "Why undone"],
             [[*row(mark), mark.undone_by.display_name if mark.undone_by else "", mark.undone_at, mark.undo_reason]
              for mark in marks if mark.undone_at], text_columns=["Employee ID"])
    return f"{event.slug}-faculty-attendance.xlsx", book.content()
