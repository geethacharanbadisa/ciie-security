"""Bringing in a sheet that says who marks which team."""

import re

from judging.allocation import FROM_A_SHEET, Rules, give, two_rooms
from judging.models import Round
from people.finder import find_typed
from teams.models import Team, TeamMember

from .sheet import Report, job_of


def bring_in_marking(sheet, only, by) -> Report:
    """Rows of (round, judge, team or room). A sheet may give a judge teams in two rooms of a hackathon, with a warning; nobody gets a
    team that they mentor or are in, and whoever gets the other teams of a room gets those."""
    event, report, rules = sheet.event, Report(), {}
    for row, data, _ in sheet.rows(only):
        round_, judge = _round(event, data.get("round") or ""), job_of(event.jobs.judges(), data.get("faculty"))
        if not round_:
            report.skip(row, f"no round matches \"{data.get('round', '')}\". Add the rounds first.")
            continue
        if not judge:
            report.skip(row, f"no faculty member of this event matches \"{data.get('faculty', '')}\".")
            continue
        teams, problem = _teams(event, data)
        if problem:
            report.skip(row, problem)
            continue
        rules[round_] = rules.get(round_) or Rules(round_)
        given, refused = give(round_, [(judge, team) for team in teams], FROM_A_SHEET, rules[round_])
        report.created += given
        for one in refused:
            (report.skip if len(refused) == len(teams) else report.warn)(row, str(one))
    report.warnings += two_rooms(event)
    return report


def _round(event, text) -> Round | None:
    """By its name or its number. Nothing is needed where there is only one."""
    rounds = list(event.rounds.all())
    if not text:
        return rounds[0] if len(rounds) == 1 else None
    number = re.sub(r"\D", "", text)
    return (next((one for one in rounds if one.name.lower() == text.lower()), None)
            or next((one for one in rounds if number and one.position == int(number)), None))


def _teams(event, data) -> tuple[list[Team], str]:
    """The teams that a row is about: the one it names, the one that somebody is in, or all of a room. Or why there is none."""
    if name := data.get("team"):
        teams = list(event.teams.filter(name__iexact=name))
        return teams, "" if teams else f"no team called \"{name}\"."
    if who := data.get("member"):
        person = find_typed(who)
        member = person and TeamMember.objects.filter(team__event=event, registration__person=person).select_related("team").first()
        return ([member.team], "") if member else ([], f"no student in a team matches \"{who}\".")
    room = event.rooms.filter(name__iexact=data.get("room", "")).first()
    if room is None:
        return [], f"no room called \"{data.get('room', '')}\"."
    teams = list(room.teams.all())
    return teams, "" if teams else f"no team is in {room.name} yet."
