"""Bringing in a sheet of rooms."""

from teams.models import Room, clean_room_code, parse_room_code

from .sheet import Report


def bring_in_rooms(sheet, only, by) -> Report:
    """A room number and how many teams fit. A code like R206 gives the block and the floor."""
    report = Report()
    for row, data, _ in sheet.rows(only):
        name, most = clean_room_code(data.get("name")), data.get("capacity") or ""
        if not name:
            report.skip(row, "no room number.")
        elif not parse_room_code(name):
            report.skip(row, f"\"{data['name']}\" isn't a room number like L502.")
        elif most and not most.isdecimal():
            report.skip(row, f"max teams \"{most}\" is not a whole number.")
        else:
            room = sheet.event.rooms.filter(name__iexact=name).first() or Room(event=sheet.event, name=name)
            report.created += not room.pk
            report.updated += bool(room.pk)
            room.capacity = int(most) if most else room.capacity
            room.save()
    return report
