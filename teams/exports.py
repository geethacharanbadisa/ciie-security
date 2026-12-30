"""The Excel file about the teams, and what the other files say about a team."""

from collections.abc import Callable
from dataclasses import dataclass

from details.fields import added_columns
from events.exports import PERSON_HEADERS, only_if_filled, person_columns
from registrations.answers import answers_of

from .models import LINKS, Team, TeamMember, team_number_order
from .selectors import rules_of, size_limits

LINK_HEADINGS = ["Link", "Link to the code", "Link to the video"]  # over the columns of LINKS


def idea_headings(event) -> tuple[str, str]:
    """Over the two columns with what a team wants to do."""
    return ("Project title", "Project description") if event.is_hackathon else ("Idea", "About the idea")


def problem_of(team) -> str:
    return team.problem.title if team.problem else ""


def kl_ids(people) -> str:
    """Their KL IDs, in the order of their names. Nothing when they are all from other colleges."""
    return ", ".join(person.student_id or "none" for person in people) if any(person.student_id for person in people) else ""


@dataclass(frozen=True)
class Before:
    """Columns that another list puts before the ones about a team, such as its place and its marks."""

    headings: tuple[str, ...] = ()
    cells: Callable = lambda team: []  # cells(team): what stands under them


def teams_workbook(event, book) -> None:
    """One row for everyone who is in a team, with its idea, its room and its mentor; then one row for each team."""
    teams = sorted(event.teams.all(), key=team_number_order)
    add_people(event, teams, book, title="Students")
    add_teams(event, teams, book)


def add_people(event, teams, book, *, title="People", before=Before(), **how) -> None:
    """A sheet with everyone who is in one of these teams, team by team and the leader first. how: as in spreadsheets.writing.Book.add."""
    questions, (idea, _) = list(event.questions.all()), idea_headings(event)
    added_headings, added_cells = added_columns(event, "student")
    in_order = {team.pk: n for n, team in enumerate(teams)}
    members = sorted(
        TeamMember.objects.filter(team__in=teams).select_related("team__room", "team__mentor", "team__problem", "registration__person"),
        key=lambda member: (in_order[member.team_id], not member.is_leader, member.registration.person.full_name.lower()),
    )
    book.add(
        title,
        [*before.headings, "Team no", "Team", "Problem statement", idea, "Category", "Room", "Mentor", "Leads the team", "Registration ID",
         *PERSON_HEADERS, *added_headings, *[question.label for question in questions]],
        [[*before.cells(member.team), *_about(member.team), "Yes" if member.is_leader else "", member.registration.pass_code_display,
          *person_columns(member.registration.person), *added_cells(member.registration.person_id),
          *[answer.text for answer in answers_of(member.registration, questions)]] for member in members],
        text_columns=["Team no", "Phone", "KL ID", "Registration ID"], if_filled=only_if_filled(event) | {*before.headings}, **how,
    )


def add_teams(event, teams, book, *, before=Before(), **how) -> None:
    """A sheet with a row for each of these teams: what it works on, its links, its room, its mentor and its people, the leader first."""
    idea, about = idea_headings(event)
    whole = Team.objects.select_related("problem", "room", "mentor").prefetch_related("members__registration__person")
    by_id = whole.in_bulk([team.pk for team in teams])
    teams = [by_id[team.pk] for team in teams]
    more = list(dict.fromkeys([*rules_of(event).more_links, *(name for team in teams for name, _ in team.more_links)]))
    headings = [*before.headings, "Team no", "Team", "Problem statement", idea, about, "Category", *LINK_HEADINGS, *more, "Room", "Mentor", "Size",
                "Leader's phone"]
    for n in range(1, max([size_limits(event)[1], *[len(team.members.all()) for team in teams]]) + 1):
        headings += [f"Member {n} name{' (leader)' if n == 1 else ''}", f"Member {n} email", f"Member {n} KL ID"]
    rows = []
    for team in teams:
        number, name, problem, title, category, room, mentor = _about(team)
        links = [*(getattr(team, name) for name in LINKS), *(dict(team.more_links).get(name, "") for name in more)]
        members = sorted(team.members.all(), key=lambda member: (not member.is_leader, member.registration.person.display_name))
        phone = next((member.registration.person.phone for member in members if member.is_leader), "")
        row = [*before.cells(team), number, name, problem, title, team.project_description, category, *links, room, mentor, len(members), phone]
        for person in (member.registration.person for member in members):
            row += [person.display_name, person.email or "", person.student_id]
        rows.append(row)
    book.add("Teams", headings, rows, text_columns=["Team no", "Leader's phone"], links=[*LINK_HEADINGS, *more],
             if_filled=only_if_filled(event) | {*more, *before.headings}, **how)


def _about(team) -> list[str]:
    return [team.number, team.name, problem_of(team), team.project_title, team.category, team.room.name if team.room else "", team.mentor_display]
