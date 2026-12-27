""""Replace the old list": what is at an event already and not in the new sheet goes, and whoever has allocations, marks or attendance
stays, and is listed."""

from dataclasses import dataclass, field

from access.models import EventJob
from access.services import remove_job
from attendance.selectors import noted_about
from people.finder import find
from registrations.models import Registration
from registrations.services import cancel
from teams.models import Team
from teams.selectors import is_used
from teams.services import drop_if_empty

from .kinds import FACULTY, STUDENTS, TEAMS

RIGHTS = {STUDENTS: "edit_teams", TEAMS: "edit_teams", FACULTY: "add_judges"}  # what somebody must be allowed to do, before the old rows go


@dataclass
class Replacing:
    remove: list = field(default_factory=list)  # places, teams or jobs
    keep: list = field(default_factory=list)  # [(one of these, why it stays)]

    @property
    def removed(self) -> list[str]:
        return [_called(row) for row in self.remove]

    @property
    def kept(self) -> list[tuple[str, str]]:
        return [(_called(row), why) for row, why in self.keep]


def _called(row) -> str:
    if isinstance(row, Registration):
        return row.person.display_name + (f" ({row.person.student_id})" if row.person.student_id else "")
    if isinstance(row, EventJob):
        return row.person.display_name
    return (f"{row.number}. " if row.number else "") + row.name


def wanted(sheet) -> bool:
    return sheet.kind in RIGHTS and bool(sheet.options.get("replace"))


def look(sheet) -> Replacing:
    """What would go and what would stay."""
    return {STUDENTS: _places, FACULTY: _judges, TEAMS: _teams}[sheet.kind](sheet)


def carry_out(sheet, by) -> Replacing:
    found = look(sheet)
    if sheet.kind == STUDENTS:
        for team in filter(None, {cancel(place, by=by) for place in found.remove}):
            drop_if_empty(team)  # nobody of it is in the new list
    elif sheet.kind == FACULTY:
        for job in found.remove:
            remove_job(job)
    else:
        for team in found.remove:
            team.delete()  # its members stay on the list, without a team
    return found


def _named(sheet) -> set[int]:
    """Everyone that the sheet names, by any ID or email in a row, found the way they are brought in."""
    said = {(key, data[key]) for _, data, _ in sheet.rows() for key in ("student_id", "employee_id", "email") if data.get(key)}
    found = (find(**{key: value}).person for key, value in said)
    return {person.pk for person in found if person}


def _places(sheet) -> Replacing:
    found, named = Replacing(), _named(sheet)
    places = sheet.event.registrations.filter(status=Registration.Status.CONFIRMED).select_related("person", "team_membership__team")
    for place in places.exclude(person__in=named).order_by("person__full_name"):
        if place.team is not None and is_used(place.team):
            found.keep.append((place, f"their team {place.team.name} has allocations, marks or attendance"))
        elif noted_about(place) or place.change_requests.exists():
            found.keep.append((place, "they have attendance"))
        else:
            found.remove.append(place)
    return found


def _judges(sheet) -> Replacing:
    found, named = Replacing(), _named(sheet)
    for job in sheet.event.jobs.judges().select_related("person").exclude(person__in=named).order_by("person__full_name"):
        if job.assignments.exists() or job.attendance.exists():
            found.keep.append((job, "they have allocations or attendance"))
        else:
            found.remove.append(job)
    return found


def _teams(sheet) -> Replacing:
    """Every team there is, whatever the sheet holds, because the sheet makes them again."""
    found = Replacing()
    for team in Team.objects.filter(event=sheet.event).order_by("name"):
        if is_used(team):
            found.keep.append((team, "it has allocations, marks, attendance or a round decision"))
        else:
            found.remove.append(team)
    return found
