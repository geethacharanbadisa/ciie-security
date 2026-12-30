"""Which rows of a sheet of people make a team, worked out before anything is saved."""

from collections import defaultdict
from dataclasses import dataclass, field

from ops.words import counted
from people.finder import clean_id, find
from people.models import normalise_email
from teams.ideas import MORE_LINK
from teams.models import Team, TeamMember, clean_team_name, clean_team_number
from teams.selectors import rules_of

from .kinds import STUDENTS, kind_of

BY_NAME, BY_NUMBER, NAMED_NUMBERS = "name", "number", "number_named"
MODES = {
    BY_NAME: "Team name",
    BY_NUMBER: "Team number",
    NAMED_NUMBERS: "Team number, named from the team-name column where one is given",
}
SAID_ABOUT_A_TEAM = {"problem": "problem statement", "project_title": "project title", "project_description": "project description",
                     "category": "category", "link": "link", "code_link": "link to the code", "video_link": "link to the video"}


@dataclass
class Group:
    """The rows of one team."""

    number: str = ""
    name: str = ""  # from the sheet; "" when no row of the team has one (numbered teams are then called "Team <number>")
    rows: list[int] = field(default_factory=list)
    values: dict[str, str] = field(default_factory=dict)  # what its rows say about its work: the first cell that isn't empty
    team: Team | None = None  # the team that they are, once somebody of them is in it

    def __str__(self):
        return f"team number {self.number}" if self.number else f"team \"{self.name}\""


@dataclass
class Plan:
    mode: str  # one of MODES
    forms_teams: bool  # whether the sheet has the column that says who is in which team
    groups: list[Group] = field(default_factory=list)  # in the order of the sheet
    group_of: dict[int, Group] = field(default_factory=dict)  # {row number: its team}, without the rows that name none
    no_team: list[tuple[int, dict]] = field(default_factory=list)  # [(row number, what it says)] of these
    errors: dict[int, str] = field(default_factory=dict)  # {row number: why its team can't be made}
    warnings: list[str] = field(default_factory=list)


def mode_of(sheet) -> str:
    """How a sheet forms teams: as was chosen, or as its columns allow."""
    if sheet.options.get("team_mode") in MODES:
        return sheet.options["team_mode"]
    if sheet.says("team_number"):
        return NAMED_NUMBERS if sheet.says("team") else BY_NUMBER
    return BY_NAME


def column_for(mode) -> str:
    """The column that says who is in which team."""
    return "team" if mode == BY_NAME else "team_number"


def plan_teams(sheet) -> Plan:
    """Group the rows into teams.

    By name, rows with the same team name (ignoring case and spaces) form a team. By number, rows with the same team number do;
    with NAMED_NUMBERS the team takes the name any of its rows gives, and two different names for one number are an error on every
    row of that number. A name that is just a member's name or KL ID is never used.
    """
    mode = mode_of(sheet)
    plan = Plan(mode, sheet.says(column_for(mode)))
    if not plan.forms_teams:
        return plan
    groups, names, people = {}, defaultdict(dict), defaultdict(set)  # by the name or the number of a team
    said = defaultdict(lambda: defaultdict(dict))  # and what its rows say about its work: {column: {cell: the first row with it}}
    can_be_said = SAID_ABOUT_A_TEAM | {f"{MORE_LINK}{name}": f"link ({name})" for name in rules_of(sheet.event).more_links}
    for row, data, _ in sheet.rows():
        name = clean_team_name(data.get("team")) if mode != BY_NUMBER else ""
        number = clean_team_number(data.get("team_number")) if mode != BY_NAME else ""
        key = name.lower() if mode == BY_NAME else number
        if not key:
            plan.no_team.append((row, data))
            continue
        plan.group_of[row] = group = groups.setdefault(key, Group(number, name if mode == BY_NAME else ""))
        group.rows.append(row)
        people[key] |= {word.lower() for word in (" ".join((data.get("name") or "").split()), clean_id(data.get("student_id"))) if word}
        if mode == NAMED_NUMBERS and name:
            names[key].setdefault(name.lower(), (name, row))
        for column in can_be_said:
            cell = data.get(column) or ""
            cell = cell.strip() if column == "project_description" else " ".join(cell.split())
            if cell:
                said[key][column].setdefault(cell, row)
                group.values.setdefault(column, cell)
    plan.groups = list(groups.values())
    for key, group in groups.items():
        if mode == BY_NAME and group.name.lower() in people[key]:
            plan.warnings.append(f"Row {group.rows[0]}: the team name \"{group.name}\" is a student's own name or KL ID. Check the team column.")
        _name_from_the_rows(plan, group, names[key].values(), people[key])
        for column, word in can_be_said.items():
            rows = list(said[key][column].values())
            if len(rows) > 1:
                plan.warnings.append(f"The rows of {group} (rows {', '.join(map(str, rows))}) don't give the same {word}; the one in row {rows[0]} is used.")
    return plan


def _name_from_the_rows(plan, group, names, people) -> None:
    """Call a numbered team what its rows call it. names: [(a name, the first row with it)]. people: the names and KL IDs of its members."""
    usable = []
    for name, row in names:
        if name.lower() in people:
            plan.warnings.append(f"Row {row}: \"{name}\" is a student's own name or KL ID, so it isn't used as the name of {group}.")
        else:
            usable.append((name, row))
    if len(usable) > 1:
        listed = " and ".join(f"\"{name}\" (row {row})" for name, row in usable)
        for row in group.rows:
            plan.errors[row] = f"{group} has different team names: {listed}. Use one name for the whole team."
    elif usable:
        group.name = usable[0][0]


# --- What the page says about it, before anything is saved -------------------------------------------


@dataclass
class Preview:
    summary: str = ""  # what will become of the teams, in a line
    no_team: list[tuple[int, str]] = field(default_factory=list)  # [(row number, who)] of those who will be in none
    leaving: int = 0  # how many of them are in a team now, and would be taken out of it
    everyone_leaves: bool = False


def preview(sheet, plan) -> Preview:
    if not plan.forms_teams:
        return Preview()
    count, column = len(plan.groups), column_for(plan.mode)
    heading = sheet.table.headings[sheet.columns[column]] if column in sheet.columns else ""
    summary = f"{counted(count, 'team')} by {heading or MODES[plan.mode if plan.mode == BY_NAME else BY_NUMBER]}"
    names = _where_names_come_from(sheet, plan) if plan.mode != BY_NAME else []
    summary += (f": {', '.join(names)}" if names else "") + "."
    if plan.no_team:
        nobody = len(plan.no_team)
        summary += (f" {kind_of(sheet.event, STUDENTS).count(nobody)} {'has' if nobody == 1 else 'have'} no team {'name' if plan.mode == BY_NAME else 'number'}"
                    " and will be listed under Not in a team yet.")
    who = [(row, data.get("name") or clean_id(data.get("student_id")) or normalise_email(data.get("email")) or "") for row, data in plan.no_team]
    leaving = _leaving(sheet.event, plan.no_team)
    return Preview(summary, who, leaving, bool(leaving) and len(plan.no_team) == len(sheet.table.rows))


def _where_names_come_from(sheet, plan) -> list[str]:
    here = set(Team.objects.filter(event=sheet.event, number__in=[group.number for group in plan.groups]).values_list("number", flat=True))
    named = sum(1 for group in plan.groups if group.name)
    kept = sum(1 for group in plan.groups if not group.name and group.number in here)
    new = len(plan.groups) - named - kept
    said = []
    if plan.mode == NAMED_NUMBERS and "team" in sheet.columns:
        said.append(f"{named} named from {sheet.table.headings[sheet.columns['team']] or 'the team-name column'}")
    if new:
        said.append(f"{new} will be called Team <number>")
    if kept:
        said.append(f"{kept} already here and {'keeps its name' if kept == 1 else 'keep their names'}")
    return said


def _leaving(event, no_team) -> int:
    in_teams = TeamMember.objects.filter(team__event=event)
    if not no_team or not in_teams.exists():
        return 0
    found = [find(student_id=data.get("student_id"), email=data.get("email"), id_first=True).person for _, data in no_team]
    return in_teams.filter(registration__person__in=[person for person in found if person]).count()
