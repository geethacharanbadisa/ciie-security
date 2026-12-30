"""What a column of a sheet can be used as at an event, and which column is probably what."""

from dataclasses import dataclass, field

from django.utils.text import get_text_list

from access.models import EventJob
from access.parts import jobs_at, parts_of
from details.fields import fields_of
from details.models import FieldDefinition
from spreadsheets.reading import plain
from teams.ideas import MORE_LINK
from teams.models import LINKS, Room, Team
from teams.selectors import size_limits, work_of

from . import headings, kinds

# The block of an event that a column is about.
NEEDS = {"team": "teams", "team_number": "teams", "project_title": "teams", "project_description": "teams", "category": "teams",
         "room": "rooms", "rooms": "rooms", "mentor": "mentors"}
# What a sheet can say about a team, and the words that a hackathon has for some of it.
TEAM_WORDS = {"team": "Team name", "team_number": "Team number", "problem": "Problem statement (its title or its number)", "project_title": "Idea",
              "project_description": "About the idea", "category": "Category", "link": "Link to the slides",
              "code_link": "Link to the code", "video_link": "Link to the video", "room": "Room", "mentor": "Mentor"}
HACKATHON_WORDS = {
    kinds.STUDENTS: {"project_title": "Project title", "project_description": "Project description (problem statement)"},
    kinds.TEAMS: {"project_title": "Problem statement / project title", "project_description": "Project description", "mentor": "Mentor (faculty email)"},
}
# Where the words of these columns are kept as they are, so that they can't be longer than what fits there.
KEPT_IN = {"team": (Team, "name"), "team_number": (Team, "number"), "room": (Room, "name"), "mentor": (Team, "mentor_name")}


@dataclass
class Target:
    """Something that a column can be used as."""

    key: str  # name, email, team, m2_phone, f:<a field that the event added>, q:<a question at sign-up>, ...
    label: str
    required: bool = False
    spellings: list[str] = field(default_factory=list)
    check: FieldDefinition | None = None  # it says what fits into a cell
    question: object = None  # the question at sign-up that it answers
    longest: int | None = None  # how many characters fit


# --- What there is -----------------------------------------------------------------------------------


def targets(event, kind) -> list[Target]:
    """What a column of such a sheet can be used as, at this event."""
    return [target for target in COLUMNS_OF[kind](event) if target.key not in NEEDS or event.has(NEEDS[target.key])]


def _of_students(event):
    yield from _details(event, "student", headings.STUDENTS)
    yield from _about_teams(event, kinds.STUDENTS, headings.STUDENTS)
    for question in event.questions_asked():
        yield Target(f"q:{question.key}", f"Question: {question.label}", spellings=[plain(question.label), plain(question.key)], question=question)


def _of_faculty(event):
    return _details(event, "faculty", headings.PERSON)


def _details(event, applies_to, ways):
    """The fields of an event: the ones that everybody has, and the ones that it added."""
    for one in fields_of(event, applies_to):
        if not one.builtin:
            yield Target(f"f:{one.key}", one.label, one.required, [plain(one.label), plain(one.key)], one)
            continue
        key = "branch" if one.builtin == "department" else one.builtin
        spellings = [*ways.get(key, headings.PERSON.get(key, [])), plain(one.label)]
        if applies_to == "student" and key in ("email", "student_id"):
            yield _tells_apart(event, one, key, spellings)
        else:
            yield Target(key, one.label, one.required or one.always_required, spellings, one)


def _tells_apart(event, one, key, spellings) -> Target:
    """What tells people apart: their KL ID, which they sign in with, or where it will do, their email."""
    required = key == "student_id" and event.needs_kl_ids
    label = one.label if required else f"{one.label} ({'optional' if event.needs_kl_ids else 'one of the two'})"
    return Target(key, label, required, spellings, FieldDefinition(kind=one.kind, label=one.label, required=required))


def _about_teams(event, kind, ways):
    """What the teams of this event are asked for: a problem only where there is a list to pick from, and only the links that they give."""
    words, work = {**TEAM_WORDS, **(HACKATHON_WORDS[kind] if event.is_hackathon else {})}, work_of(event)
    if work.has_problems and event.is_hackathon:  # a problem statement is one of the list there, and not what the team wants to do
        words |= {"project_title": "Project title", "project_description": "Project description"}
    not_asked = {*LINKS} - {*work.links} | ({"problem"} if not work.has_problems else set())
    for key, label in words.items():
        if key in ways and key not in not_asked:
            model, column = KEPT_IN.get(key, (None, ""))
            yield Target(key, label, kind == kinds.TEAMS and key == "team", ways[key], longest=_most(model, column) if model else None)
    for name in work.more_links:
        yield Target(f"{MORE_LINK}{name}", f"Link: {name}", spellings=[plain(name), plain(f"{name} link"), plain(f"link to {name}")])


def _most(model, column) -> int:
    return model._meta.get_field(column).max_length


def _of_teams(event):
    yield from _about_teams(event, kinds.TEAMS, headings.TEAMS)
    Kind = FieldDefinition.Kind
    for n in range(1, size_limits(event)[1] + 1):
        for part, word, kind in (("name", "name", Kind.TEXT), ("email", "email", Kind.EMAIL), ("student_id", "KL ID", Kind.TEXT), ("phone", "phone", Kind.PHONE)):
            yield Target(f"m{n}_{part}", f"Member {n}{' (leader)' if n == 1 else ''} {word}", False, headings.member(n, part), FieldDefinition(kind=kind))


def _of_rooms(event):
    yield Target("name", "Room number (like L502)", True, headings.ROOMS["name"], longest=_most(Room, "name"))
    yield Target("capacity", "Max capacity (teams)", False, headings.ROOMS["capacity"], longest=4)


# The first letters of what a sheet may call each job. Supervisors and coordinators are organisers.
JOB_WORDS = {"org": EventJob.Job.ORGANISER, "sup": EventJob.Job.ORGANISER, "coo": EventJob.Job.ORGANISER,
             "vol": EventJob.Job.VOLUNTEER, "men": EventJob.Job.MENTOR}


def jobs_in_words(event) -> str:
    """"Organiser, Volunteer or Mentor": what the Role column can say at this event."""
    return get_text_list([EventJob.Job(job).label for job in jobs_at(event) if job in JOB_WORDS.values()], "or")


def _of_jobs(event):
    for key, label in (("name", "Name"), ("role", f"Role ({jobs_in_words(event)})"),
                       ("employee_id", "Employee ID (makes a Faculty person if new)"), ("student_id", "KL ID (makes a Student if new)"),
                       ("email", "Email"), ("phone", "Phone"), ("rooms", "Rooms, for volunteers (like L502, L503)")):
        yield Target(key, label, key in ("name", "role"), headings.JOBS[key])
    for name, ways in headings.switches().items():
        parts = {job: known[name] for job in JOB_WORDS.values() if name in (known := parts_of(job, event))}
        if parts:
            who = get_text_list([f"{job.label.lower()}s" for job in parts], "and")
            yield Target(name, f"{next(iter(parts.values())).label} (Yes/No, for {who})", False, ways)


def _of_marking(event):
    for key, label in (("round", "Round"), ("faculty", "Judge (email, employee ID or name)"), ("team", "Team"),
                       ("member", "Or a team member (email or KL ID)"), ("room", "Or a whole room")):
        yield Target(key, label, key == "faculty", headings.MARKING[key])


COLUMNS_OF = {kinds.STUDENTS: _of_students, kinds.TEAMS: _of_teams, kinds.FACULTY: _of_faculty, kinds.JOBS: _of_jobs, kinds.ROOMS: _of_rooms,
              kinds.MARKING: _of_marking}


# --- Which column is what ------------------------------------------------------------------------------


def guess(columns, wanted, remembered=None) -> dict[str, int]:
    """{the key of a target: the number of its column}, by the headings. remembered: {key: the heading that it had the last time},
    which counts more. columns: the headings. wanted: the targets."""
    plain_headings, found = [plain(heading) for heading in columns], {}
    for target in wanted:
        last_time = plain((remembered or {}).get(target.key))
        if last_time and last_time in plain_headings:
            column = plain_headings.index(last_time)  # and no other one, even when something else has taken it
        else:
            column = next((plain_headings.index(way) for way in (plain(target.label), *target.spellings)
                           if way in plain_headings and plain_headings.index(way) not in found.values()), None)
        if column is not None and column not in found.values():
            found[target.key] = column
    return found
