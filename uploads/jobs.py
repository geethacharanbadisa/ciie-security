"""Bringing in a sheet of the people who help: the judges, or who does what with a column for the job."""

import re

from django.db import transaction

from access.models import EventJob
from access.parts import PARTS, jobs_at
from access.services import give_job
from details.services import save_from_sheet
from judging.allocation import RoomsRefused, set_volunteer_rooms
from people.finder import clean_id
from spreadsheets.reading import plain
from teams.models import clean_room_code
from teams.services import claim_teams

from .columns import JOB_WORDS, jobs_in_words
from .sheet import Report, added_cells, person_from_row

Job = EventJob.Job
YES, NO = {"yes", "y", "true", "1", "on", "allow", "allowed"}, {"no", "n", "false", "0", "off", "deny"}


def bring_in_judges(sheet, only, by) -> Report:
    """One row per person: their account is found or made, and they get the judge's job at this event."""
    report = Report()
    for row, data, extra in sheet.rows(only):
        found = person_from_row(data)
        if found.problem:
            report.skip(row, f"{found.problem}.")
            continue
        save_from_sheet(sheet.event, found.person, "faculty", added_cells(data))
        _count(report, give_job(sheet.event, found.person, Job.JUDGE, extra=extra, by=by))
    return report


def bring_in_jobs(sheet, only, by) -> Report:
    """One row per person: a name, a role (organiser, volunteer or mentor) and an employee ID or a KL ID. A volunteer can have rooms,
    such as "L502, L503", and the switches of a job can have columns too, with Yes or No in them."""
    event, report = sheet.event, Report()
    for row, data, _ in sheet.rows(only):
        job = JOB_WORDS.get(plain(data.get("role"))[:3])
        rooms, unknown = _rooms(event, data.get("rooms")) if job == Job.VOLUNTEER else ([], [])
        if problem := _unusable(event, job, unknown, data):
            report.skip(row, problem)
            continue
        switches, unread = _switches(data, job)
        try:
            with transaction.atomic():
                found = person_from_row(data)
                if found.problem:
                    report.skip(row, f"{found.problem}.")
                    continue
                given = give_job(event, found.person, job, switches=switches, by=by)
                if rooms:
                    set_volunteer_rooms(given[0], rooms)
                if job == Job.MENTOR:
                    claim_teams(given[0])
        except RoomsRefused as why:
            report.skip(row, str(why))
            continue
        for cell in unread:
            report.warn(row, f"{cell} isn't Yes or No, so that switch stayed as it was.")
        _count(report, given)
    return report


def _count(report, given) -> None:
    """given: what give_job() returns."""
    _, is_new = given
    report.created += is_new
    report.updated += not is_new


def _unusable(event, job, unknown_rooms, data) -> str:
    """Why a row can't be used, or ""."""
    if job not in jobs_at(event):
        return f"the role \"{data.get('role') or ''}\" isn't {jobs_in_words(event)}."
    employee_id = clean_id(data.get("employee_id"))
    if bool(employee_id) == bool(clean_id(data.get("student_id"))):
        return "needs an employee ID or a KL ID, and only one of them."
    if job in EventJob.FOR_FACULTY and not employee_id:
        return "a mentor is a faculty member, so this row needs an employee ID."
    if unknown_rooms:
        return f"no room {', '.join(unknown_rooms)} in this event. Add the rooms first."
    return ""


def _rooms(event, text) -> tuple[list, list[str]]:
    """("L502, L503" -> [the rooms with these numbers], [what is none at this event])."""
    rooms, unknown = [], []
    for word in re.split(r"[,;/\n]+", text or ""):
        if code := clean_room_code(word):
            room = event.rooms.filter(name__iexact=code).first()
            if room is None:
                unknown.append(word.strip())
            elif room not in rooms:
                rooms.append(room)
    return rooms, unknown


def _switches(data, job) -> tuple[dict[str, bool], list[str]]:
    """The Yes and No columns of a row that mean something for this job, and the cells that say something else."""
    switches, unread = {}, []
    for name, part in PARTS.get(job, {}).items():
        word = plain(data.get(name))
        if word in YES | NO:
            switches[name] = word in YES
        elif word:
            unread.append(f"\"{data[name]}\" under {part.label}")
    return switches, unread
