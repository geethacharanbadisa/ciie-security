"""A ready file for every sheet that can be uploaded: the columns to fill in, an example, and what goes in each column. And words that tell an
AI how to bring somebody's own list into that shape.

Both are made from what the columns of such a sheet can be (columns.targets), so they always fit their event: an event that is open to
other colleges takes an email where the others need a KL ID, and every question at sign-up has a column of its own.
"""

import re
from dataclasses import dataclass

from django.utils.text import capfirst, slugify

from access.models import EventJob
from access.parts import jobs_at
from people.finder import kl_email_for
from spreadsheets.writing import Book
from teams.ideas import MORE_LINK
from teams.models import LINKS
from teams.selectors import category_names, size_limits

from . import headings
from .columns import Target, guess, targets
from .kinds import FACULTY, JOBS, MARKING, ROOMS, STUDENTS, TEAMS, kind_of

# --- Made-up people and teams. They are the same in every example, so that the sheets of one event fit together. ---------

NAMES = ["Asha Rao", "Ravi Kumar", "Kiran Das", "Divya Nair", "Imran Khan", "Meera Iyer", "Arnav Gupta", "Fatima Sheikh"]
FROM_ELSEWHERE = {"name": "Neha Joshi", "email": "neha.joshi@example.com", "phone": "9000000099", "institution": "Another College"}
JUDGE = {"name": "Dr. A. Example", "employee_id": "1201", "email": "a.example@example.com", "designation": "Professor", "branch": "CSE"}
MENTOR = {"name": "Dr. B. Example", "employee_id": "1202", "email": "b.example@example.com"}
ORGANISER = {"name": "C. Example", "employee_id": "1203", "email": "c.example@example.com"}
PROJECT = {"project_title": "Smart attendance", "project_description": "A camera at the door ticks who is here.", "category": "Campus",
           "link": "https://example.com/our-slides", "code_link": "https://example.com/our-code", "video_link": "https://example.com/our-video",
           "room": "L502", "mentor": MENTOR["email"]}


def _student(n) -> dict:
    student_id = str(2300000000 + n)
    return {"name": NAMES[n % len(NAMES) - 1], "student_id": student_id, "email": kl_email_for(student_id), "phone": str(9000000000 + n)}


def _example_rows(event, kind) -> list[dict]:
    """The rows of the example, by the key of each column. The event may have no column for some of it."""
    problem, categories = event.problems.first(), category_names(event)
    project = {**PROJECT, "problem": problem.title if problem else "", "category": (problem and problem.category) or [*categories, PROJECT["category"]][0]}
    if kind == STUDENTS:
        team = {"institution": "KL University", "branch": "CSE", "year": "3", "team": "Bright Minds", "team_number": "1"}
        no_team = {**(_student(3) if event.needs_kl_ids else FROM_ELSEWHERE), "branch": "ECE", "year": "2"}
        return [{**_student(1), **team, **project}, {**_student(2), **team}, no_team]
    if kind == TEAMS:
        smallest, largest = size_limits(event)
        size = max(smallest, min(2, largest))
        members = {f"m{n}_{part}": _student(10 + n)[part] for n in range(1, size + 1) for part in headings.MEMBER}
        return [{"team": "Green Loop", **project, **members}]
    if kind == FACULTY:
        return [JUDGE]
    if kind == JOBS:
        rows = {EventJob.Job.ORGANISER: ORGANISER, EventJob.Job.VOLUNTEER: {**_student(9), "rooms": "L502"}, EventJob.Job.MENTOR: MENTOR}
        return [{**row, "role": job.label} for job, row in rows.items() if job in jobs_at(event)]
    if kind == ROOMS:
        return [{"name": "L502", "capacity": "4"}, {"name": "L503", "capacity": "10"}]
    first = event.rounds.first()
    return [{"round": first.name if first else "Round 1", "faculty": JUDGE["email"], "team": "Bright Minds"}]


# --- What goes in a column ------------------------------------------------------------------------------------------------

ONCE_A_TEAM = "One row of each team is enough."
PROBLEM, LINK = "Its title or its number on the list.", "A web address that opens for anyone with the link."
NOTES = {  # by sheet and column, where the label alone doesn't say it
    STUDENTS: {
        "team": "The same name on each row makes a team. Empty: not in a team.",
        "team_number": "The same number on each row makes a team, and its first row is the leader.",
        "project_title": ONCE_A_TEAM, "project_description": ONCE_A_TEAM, "category": ONCE_A_TEAM,
        "problem": f"{PROBLEM} {ONCE_A_TEAM}", **dict.fromkeys(LINKS, f"{LINK} {ONCE_A_TEAM}"), "room": f"Like L502. {ONCE_A_TEAM}",
        "mentor": f"Their email, employee ID or name. {ONCE_A_TEAM}",
    },
    TEAMS: {
        "m1_name": "Member 1 leads the team. Each member needs an email or a KL ID.",
        "problem": PROBLEM, **dict.fromkeys(LINKS, LINK), "room": "Like L502", "mentor": "Their email, employee ID or name",
    },
    JOBS: {"employee_id": "For teachers and staff. Each row needs an employee ID or a KL ID.", "student_id": "For students"},
    ROOMS: {"capacity": "How many teams fit. Can stay empty."},
    MARKING: {"round": "Its name or its number", "room": "Every team in that room"},
}
TAKES = {  # by the type of a question at sign-up, or of a field that the organisers added: (what to write, an example)
    "choice": ("One of these: {}", ""),
    "multi_choice": ("One or more of these, with commas between them: {}", ""),
    "yes_no": ("Yes or No", "Yes"),
    "number": ("A number", "2"),
    "date": ("A date, like 15-06-2005", "15-06-2005"),
    "link": ("A web address", "https://example.com/my-work"),
    "email": ("An email address", "asha@example.com"),
    "phone": ("A phone number", "9000000001"),
}


def _asked(target):
    """(the type of the question or the added field that this column answers, its choices), or (None, []) for any other column."""
    if target.question:
        return target.question.kind, list(map(str, target.question.options))
    return (target.check.kind, list(target.check.choices)) if target.key.startswith("f:") else (None, [])


def _note(event, kind, target) -> str:
    asked, choices = _asked(target)
    if asked:
        return TAKES.get(asked, ("Their own words", ""))[0].format(", ".join(choices))
    if kind == STUDENTS and target.key in ("student_id", "email"):
        if not event.needs_kl_ids:
            return "An email or a KL ID: one of the two tells people apart."
        return "It tells people apart: whoever is here already is updated, never added twice." if target.required else "Can stay empty."
    if target.key.startswith(MORE_LINK):
        return NOTES[kind]["link"]
    if target.key == "category" and (names := category_names(event)):
        return f"One of these: {', '.join(names)}. " + ONCE_A_TEAM * (kind == STUDENTS)
    in_brackets = re.search(r"\((.+)\)", target.label) if kind != TEAMS else None
    return NOTES.get(kind, {}).get(target.key) or (capfirst(in_brackets[1]) if in_brackets else "")


def _example(target, row) -> str:
    asked, choices = _asked(target)
    if asked:
        return choices[0] if choices else TAKES.get(asked, ("", "Their own words"))[1]
    return row.get(target.key, "")


# --- The file --------------------------------------------------------------------------------------------------------------


def _headings(columns) -> list[str]:
    """A name over each column: a short one, or its whole label where an upload would take the short one for something else.
    The columns that a sheet must have get a star, as on the page that asks what each column is."""
    short = [target.question.label if target.question else re.sub(r"\s*\(.*?\)", "", target.label) for target in columns]
    read_as = guess(short, columns)
    return [(name if read_as.get(target.key) == i else target.label) + (" *" if target.required else "")
            for i, (name, target) in enumerate(zip(short, columns))]


@dataclass
class Column:
    target: Target
    heading: str
    note: str  # what goes in it
    is_shown: bool  # the sheet to fill in has it. What few sheets need is only told


def _columns(event, kind) -> list[Column]:
    """Those that must be there come first."""
    found = sorted(targets(event, kind), key=lambda target: not target.required)
    # What few sheets need: every switch of a job, teams made by number, and at a hackathon the links, which its teams give on the day.
    extra = set(headings.switches()) if kind == JOBS else {*LINKS} if event.is_hackathon else {"team_number"}
    return [Column(target, name, _note(event, kind, target), target.key not in extra and not target.key.startswith(MORE_LINK))
            for target, name in zip(found, _headings(found))]


def sample_file(event, kind) -> tuple[str, bytes]:
    """(its name, the file). The first sheet is empty but for its headings, and that is the one an upload reads."""
    columns = _columns(event, kind)
    shown = [column for column in columns if column.is_shown]
    to_fill_in = [column.heading for column in shown]
    example = [[_example(column.target, row) for column in shown] for row in _example_rows(event, kind)]
    book = Book()
    book.add("Fill this in", to_fill_in, [], text_columns=to_fill_in, wide_enough_for=example)  # an ID or a date stays as it was typed
    book.add("Example", to_fill_in, example)
    book.add("What goes in", ["Column", "Must be there", "What to write"],
             [[column.heading.removesuffix(" *"), "Yes" if column.target.required else "" if column.is_shown else "Add it if you need it", column.note]
              for column in columns])
    return f"{event.slug}-{slugify(kind_of(event, kind).name)}-sample.xlsx", book.content()


# --- For an AI --------------------------------------------------------------------------------------------------------------

FOR_AN_AI = """I have a list for an event, and a website that reads Excel. Put my list into a new Excel file (.xlsx) that the website can read.

Its first row has exactly these headings, in this order (what stands between the quotes, with the * where there is one):
{headings}
{only_if_there}
How to do it:
- One row for each {one}, and only one sheet. Nothing stands above the headings.
- Leave nobody out, and don't make anything up. Where my list doesn't say something, leave the cell empty.
- A heading with a * has to be filled in on every row. Tell me where my list has nothing for it.
- Keep names, IDs and phone numbers as they stand in my list. Write IDs and phone numbers as text, so that no digit gets lost.
- Where cells are merged in my list, such as the name of a team next to all its members, write the value on every row.
{wrong}
At the end, tell me how many {many} my list has and how many are in the new file, and where you weren't sure."""


def words_for_an_ai(event, kind, wrong=()) -> str:
    """What somebody tells an AI that brings their own list into the shape of the sample. wrong: what this website said about the rows of a sheet
    that it couldn't take."""
    def lines(columns) -> str:
        return "\n".join(f'- "{column.heading}"' + (f": {column.note}" if column.note and column.note.lower() not in column.heading.lower() else "")
                         for column in columns)

    columns, what = _columns(event, kind), kind_of(event, kind)
    rare = [] if kind == JOBS else [column for column in columns if not column.is_shown]
    return FOR_AN_AI.format(
        headings=lines(column for column in columns if column.is_shown), one=what.one, many=what.many,
        only_if_there=f"\nAdd these after them, but only if my list has them:\n{lines(rare)}\n" if rare else "",
        wrong="".join(["\nThe website couldn't take these rows of my list. Put them right where you can, and tell me about the others:\n",
                       *(f"- {why}\n" for why in wrong)]) if wrong else "",
    )
