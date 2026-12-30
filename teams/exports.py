"""The Excel file about the teams, and what the other files say about a team."""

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


def teams_workbook(event, book) -> None:
    """One row for everyone who is in a team, with its idea, its room and its mentor; then one row for each team."""
    questions, (idea, about) = list(event.questions.all()), idea_headings(event)
    added_headings, added_cells = added_columns(event, "student")
    members = sorted(
        TeamMember.objects.filter(team__event=event).select_related("team__room", "team__mentor", "team__problem", "registration__person"),
        key=lambda member: (team_number_order(member.team), member.registration.person.full_name.lower()),
    )
    book.add(
        "Students",
        ["Team no", "Team", "Problem statement", idea, "Category", "Room", "Mentor", "Registration ID", *PERSON_HEADERS, *added_headings,
         *[question.label for question in questions]],
        [[*_about(member.team), member.registration.pass_code_display, *person_columns(member.registration.person),
          *added_cells(member.registration.person_id), *[answer.text for answer in answers_of(member.registration, questions)]] for member in members],
        text_columns=["Team no", "Phone", "KL ID", "Registration ID"], if_filled=only_if_filled(event),
    )
    teams = sorted(Team.objects.filter(event=event).select_related("problem", "room", "mentor").prefetch_related("members__registration__person"),
                   key=team_number_order)
    more = list(dict.fromkeys([*rules_of(event).more_links, *(name for team in teams for name, _ in team.more_links)]))
    headings = ["Team no", "Team", "Problem statement", idea, about, "Category", *LINK_HEADINGS, *more, "Room", "Mentor", "Size"]
    for n in range(1, max([size_limits(event)[1], *[len(team.members.all()) for team in teams]]) + 1):
        headings += [f"Member {n} name{' (leader)' if n == 1 else ''}", f"Member {n} email", f"Member {n} KL ID"]
    rows = []
    for team in teams:
        number, name, problem, title, category, room, mentor = _about(team)
        links = [*(getattr(team, name) for name in LINKS), *(dict(team.more_links).get(name, "") for name in more)]
        row = [number, name, problem, title, team.project_description, category, *links, room, mentor, len(team.members.all())]
        for member in sorted(team.members.all(), key=lambda member: (not member.is_leader, member.registration.person.display_name)):
            person = member.registration.person
            row += [person.display_name, person.email or "", person.student_id]
        rows.append(row)
    book.add("Teams", headings, rows, text_columns=["Team no"], links=[*LINK_HEADINGS, *more], if_filled=only_if_filled(event) | {*more})


def _about(team) -> list[str]:
    return [team.number, team.name, problem_of(team), team.project_title, team.category, team.room.name if team.room else "", team.mentor_display]
