"""Bringing in a sheet of teams: one row per team, with its members next to each other. Member 1 is the leader."""

from django.db import transaction

from ops.words import counted
from people.finder import clean_id, find
from registrations.models import Registration
from registrations.services import RegistrationError, add_person
from teams.ideas import fill_in_work
from teams.models import TeamMember, clean_team_name
from teams.selectors import find_team, size_limits
from teams.services import TeamError, join, new_team, room_called, set_mentor

from .headings import MEMBER
from .people import works_in
from .sheet import Refused, Report, job_of, who_in_row


def bring_in_teams(sheet, only, by) -> Report:
    """Every row makes a team. Its members are found by their KL ID or their email, or added, and get a place at the event."""
    event, report, seen = sheet.event, Report(), {}
    works = works_in(event, [(row, data) for row, data, _ in sheet.rows()], report)
    for row, data, extra in sheet.rows(only):
        name, members = clean_team_name(data.get("team")), _members(event, data)
        try:
            _check(event, name, members, row, seen)
            report.added += _make(event, name, members, data, works[row], extra, by)
        except Refused as why:
            report.skip(row, str(why), why.where)
        else:
            report.created += 1
    return report


def _members(event, data) -> list[tuple[str, dict[str, str]]]:
    """[("member 2", {"name", "email", "student_id", "phone"})] for those whose cells aren't all empty."""
    members = []
    for n in range(1, size_limits(event)[1] + 1):
        cells = {part: (data.get(f"m{n}_{part}") or "").strip() for part in MEMBER}
        cells["student_id"] = clean_id(cells["student_id"])
        if any(cells.values()):
            members.append((f"member {n}", cells))
    return members


def _check(event, name, members, row, seen) -> None:
    """Raise Refused when this row can't be used. seen: {the name of a team: its row} of the rows before."""
    if not name:
        raise Refused("no team name.")
    if name.lower() in seen:
        raise Refused(f"the team name \"{name}\" is also in row {seen[name.lower()]}.")
    seen[name.lower()] = row
    if find_team(event, name):
        raise Refused(f"there is already a team called \"{name}\" in this event.")
    smallest, largest = size_limits(event)
    if not smallest <= len(members) <= largest:
        raise Refused(f"{name} has {counted(len(members), 'member')}; teams here have {smallest} to {largest}.")
    for member, cells in members:
        if not (cells["email"] or cells["student_id"]):
            raise Refused("needs an email or a KL ID.", member)
        match = find(email=cells["email"], student_id=cells["student_id"])
        if match.problem:
            raise Refused(f"{match.problem}.", member)
        taken = match.person and TeamMember.objects.filter(team__event=event, registration__person=match.person).select_related("team").first()
        if taken:
            raise Refused(f"{match.person.display_name} is already in team {taken.team.name}.", member)


@transaction.atomic
def _make(event, name, members, data, work, extra, by) -> list[int]:
    """Make the team of one row, with its members. Returns the places of those who had none at this event before."""
    try:
        team = new_team(event, name)
    except TeamError as why:
        raise Refused(why) from None
    team.extra, team.room = extra, room_called(event, data.get("room"))
    team.save()
    fill_in_work(team, by, **work)
    if data.get("mentor"):
        mentor = job_of(event.jobs.faculty(), data["mentor"])
        set_mentor(team, mentor.person if mentor else None, data["mentor"], by=by)
    new_here = []
    for member, cells in members:
        try:
            added = add_person(event, who_in_row(cells), source=Registration.Source.IMPORT, by=by)
            join(added.registration, team)
        except (RegistrationError, TeamError) as why:
            raise Refused(why, member) from None
        if added.new_here:
            new_here.append(added.registration.pk)
    return new_here
