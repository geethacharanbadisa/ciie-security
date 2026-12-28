"""The Excel files about the rooms: what happens in each, floor by floor, and whether the judges were here."""

from spreadsheets.writing import Book


def floors_file(event, floors, with_progress) -> tuple[str, bytes]:
    """The rooms of the page Room by room (by_floor.py), with a row for each team. with_progress: also whose marks are in."""
    rows = []
    for seen in [seen for _, rooms in floors for seen in rooms]:
        room = seen["room"]
        about_the_room = [room.block, room.floor, room.name, room.capacity, ", ".join(str(judge) for judge, _ in seen["judges"])]
        rows += [about_the_room + _about(team, with_progress) for team in seen["teams"]] or [about_the_room + [""] * 7]
    book = Book()
    book.add("Room by room", ["Block", "Floor", "Room", "Max teams", "Judges", "Team no", "Team", "Members", "Project", "Category",
                              "Attendance (last taken)", "Marks (in or missing, never the marks)"], rows, text_columns=["Team no"])
    return f"{event.slug}-room-by-room.xlsx", book.content()


def _about(seen, with_progress) -> list:
    team, came = seen["team"], seen["came"]
    return [team.number, team.name, ", ".join(seen["members"]), team.project_title, team.category,
            f"{came['name']}: {came['here']} of {came['total']}" if came else "Not taken",
            ", ".join(f"{sheet.faculty}: {'in' if sheet.is_submitted else 'missing'}" for sheet in seen["sheets"]) if with_progress else ""]


def judges_here_file(event, marks) -> tuple[str, bytes]:
    """Whether the judges were here, round by round. What was noted and taken back stands on a page of its own."""
    def row(mark):
        return [mark.round.name, str(mark.faculty), mark.faculty.person.employee_id, "Here" if mark.present else "Not here",
                mark.marked_by.display_name, mark.marked_at]

    book, headings = Book(), ["Round", "Judge", "Employee ID", "Noted", "Noted by", "Noted at"]
    book.add("Judges here", headings, [row(mark) for mark in marks if not mark.undone_at], text_columns=["Employee ID"])
    book.add("Undone and replaced", [*headings, "Undone by", "Undone at", "Why undone"],
             [[*row(mark), mark.undone_by.display_name if mark.undone_by else "", mark.undone_at, mark.undo_reason]
              for mark in marks if mark.undone_at], text_columns=["Employee ID"])
    return f"{event.slug}-judges-here.xlsx", book.content()
