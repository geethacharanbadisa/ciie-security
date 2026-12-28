"""Bringing in a sheet of the people who take part: one row per person, with their team, its room and its mentor."""

from django.db import IntegrityError, transaction

from details.services import save_from_sheet
from judging.rooms import put_in_room
from people.finder import clean_id
from people.models import normalise_email
from registrations.answers import read_answer
from registrations.models import Registration
from registrations.services import RegistrationError, add_person
from teams.ideas import fill_in_work, read_work
from teams.models import Team, clean_team_name
from teams.selectors import find_team, membership_of, named_after
from teams.services import TeamError, drop_if_empty, join, leave, room_called, set_mentor

from .grouping import BY_NAME, plan_teams
from .sheet import Refused, Report, added_cells, job_of, who_in_row


def bring_in_people(sheet, only, by) -> Report:
    """A row needs a name and what tells people apart: the KL ID or, where people from other colleges take part, an email. Whoever is
    on the list already is updated. When the sheet has the column that forms teams, an empty cell means "not in a team": someone in
    a team is taken out of it, and no team is ever made up for them. Without that column, everyone stays where they are."""
    event, report, plan = sheet.event, Report(), plan_teams(sheet)
    questions = list(event.questions.all())
    rows = [(group.rows[0], group.values) for group in plan.groups] if plan.forms_teams else [(row, data) for row, data, _ in sheet.rows()]
    report.warnings += plan.warnings
    works, said = works_in(event, rows, report), {}  # said: {a team: what the last row said about it}
    for row, data, extra in sheet.rows(only):
        group, (answers, unread) = plan.group_of.get(row), _answers(questions, data)
        try:
            if why := _unusable(event, data) or plan.errors.get(row):
                raise Refused(why)
            with transaction.atomic():  # a row that is left out leaves nothing behind, not even an empty team
                team, renamed = _team_for(event, group) if group else (None, "")
                added = add_person(event, {**who_in_row(data), "id_first": True}, source=Registration.Source.IMPORT, by=by, answers=answers)
                place = added.registration
                save_from_sheet(event, place.person, "student", added_cells(data))
                if not plan.forms_teams:
                    team = place.team
                if team or plan.forms_teams:
                    _go_to(team, place, plan.mode, row, extra, report)
                about_team = (works[group.rows[0] if group else row], data.get("mentor"), data.get("room")) if team else ()
                if team and said.get(team.pk) != about_team:
                    _fill_in(team, *about_team, row, report, by)
        except (Refused, RegistrationError, TeamError) as why:
            report.skip(row, str(why))
            continue
        if added.new_here:
            report.created += 1
            report.added.append(place.pk)
        else:
            report.updated += 1
        for what in unread:
            report.warn(row, what)
        if renamed:
            report.warnings.append(renamed)
        if group:
            group.team = team
        if team:
            said[team.pk] = about_team
    report.teams = sum(1 for group in plan.groups if group.team)
    return report


def _unusable(event, data) -> str:
    """Why a row can't be used, or ""."""
    student_id = clean_id(data.get("student_id"))
    if event.needs_kl_ids and not student_id:
        return "no KL ID."
    if not (student_id or normalise_email(data.get("email"))):
        return "no KL ID and no email."
    return "" if (data.get("name") or "").strip() else "no name."


def _answers(questions, data) -> tuple[dict, list[str]]:
    """(the answers to the questions at sign-up that a row holds, [what is left out of it, and why])."""
    answers, unread = {}, []
    for question in questions:
        cell = data.get(f"q:{question.key}")
        answer, problem = read_answer(question, cell)
        if answer:
            answers[question.key] = answer
        elif problem:
            unread.append(f"\"{cell}\" is left out as the answer to \"{question.label}\": {problem}.")
    return answers, unread


# --- Their team ---------------------------------------------------------------------------------------


def _team_for(event, group) -> tuple[Team, str]:
    """(the team that these rows are, made if there is none, what somebody should know when it gets another name). Refused says why
    it can't be made."""
    if group.team:
        return group.team, ""
    if not group.number:
        return find_team(event, group.name) or Team.objects.create(event=event, name=group.name), ""
    team, name = event.teams.filter(number=group.number).first(), group.name or f"Team {group.number}"
    if team and (not group.name or clean_team_name(name).lower() == team.name.lower()):
        return team, ""
    namesake = find_team(event, name)
    if team and namesake:
        raise Refused(f"{group} is called \"{name}\" in the sheet, but another team already has that name. Change one of them.")
    if team:
        before, team.name = team.name, name
        team.save(update_fields=["name"])
        return team, f"Team number {group.number} is called \"{name}\" from now on, not \"{before}\"."
    if namesake and group.name and not namesake.number:
        namesake.number = group.number  # the same team, made earlier by name: it gets its number
        namesake.save(update_fields=["number"])
        return namesake, ""
    if namesake:
        other = f" (team number {namesake.number})" if namesake.number else ""
        raise Refused(f"{group} would be called \"{name}\", but another team{other} already has that name. "
                      "Rename that team, or give this one a name in the sheet.")
    try:
        with transaction.atomic():
            return Team.objects.create(event=event, name=name, number=group.number), ""
    except IntegrityError:
        raise Refused(f"{group} or the name \"{name}\" is already used by another team.") from None


def _go_to(team, place, mode, row, extra, report) -> None:
    """Put someone in the team that their row gives them, or in none, and say which team they left for it."""
    person = place.person
    if team is None:
        left = leave(place)
        if left:
            report.warn(row, f"{person.display_name} has no {'team name' if mode == BY_NAME else 'team number'}, so they leave {left.name} and "
                             "are listed under Not in a team.")
    else:
        # By number, the first row of a team is its leader. By name, the sheet of a hackathon doesn't say who leads.
        may_lead = mode != BY_NAME or not place.event.is_hackathon or _leads(place)
        left = join(place, team, may_lead=may_lead, extra=extra)
        if left:
            report.warn(row, f"{person.display_name} goes from {left.name} to {team.name}.")
    if left and named_after(left, person) and drop_if_empty(left):
        report.warn(row, f"the team \"{left.name}\" goes away, because it was made for {person.display_name} alone.")


def _leads(place) -> bool:
    member = membership_of(place)
    return bool(member and member.is_leader)


# --- What a row says about a team ------------------------------------------------------------------------


def works_in(event, rows, report) -> dict[int, dict]:
    """{row number: what it says about the work of its team}. What can't be read is left out, with a warning. rows: [(number, cells)]."""
    problems, works = list(event.problems.all()), {}
    for row, data in rows:
        works[row], left_out = read_work(problems, data)
        for why in left_out:
            report.warn(row, why)
    return works


def _fill_in(team, work, mentor, room, row, report, by) -> None:
    """What a row says about its team: what it works on, the mentor and the room."""
    fill_in_work(team, by, **work)
    if mentor:
        job = job_of(team.event.jobs.faculty(), mentor)
        if job and team.mentor_id != job.person_id:
            set_mentor(team, job.person, by=by)
            if team.assignments.filter(faculty__person=job.person).exists():
                report.warn(row, f"{job} mentors {team.name} now, but is also allocated to judge it. Remove that allocation.")
        elif not job and team.mentor_name != mentor and not team.mentor_id:
            set_mentor(team, None, mentor)
    if room:
        for warning in put_in_room(team, room_called(team.event, room)):
            report.warn(row, warning)
