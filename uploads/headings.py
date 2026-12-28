"""How people write the heading of a column, in plain words (spreadsheets.reading.plain). The first of the ways that a sheet has
is the one that counts."""

from access.parts import PARTS
from spreadsheets.reading import plain

PERSON = {
    "name": ["name", "full name", "student name", "participant name", "faculty name", "name of the faculty", "faculty", "judge", "judge name"],
    "email": ["email", "email id", "e mail", "mail", "mail id", "email address", "student email", "faculty email", "official email", "kl email"],
    "phone": ["phone", "mobile", "contact", "phone number", "mobile number", "contact number", "contact no", "mobile no", "phone no", "whatsapp"],
    "student_id": ["kl id", "student id", "id number", "university id", "roll no", "roll number", "registration number", "reg no", "regd no"],
    "employee_id": ["employee id", "emp id", "empid", "emp no", "employee no", "employee number", "faculty id", "staff id", "id no"],
    "designation": ["designation", "post", "position", "title of the post"],
    "branch": ["branch", "department", "dept", "school", "programme", "program"],
    "year": ["year", "year of study", "study year"],
    "institution": ["institution", "college", "university", "institute"],
}
WORK = {
    "problem": ["problem", "problem statement", "problem title", "problem statement title", "ps", "problem number", "problem no", "ps number",
                "ps no", "ps id", "problem statement number", "problem statement no", "problem statement id"],
    "category": ["category", "theme", "domain", "project category"],
    "link": ["link", "slides", "link to the slides", "link to your slides", "slides link", "ppt", "ppt link", "presentation", "presentation link"],
    "code_link": ["code", "link to the code", "link to your code", "code link", "github", "github link", "repository", "repo", "source code"],
    "video_link": ["video", "link to the video", "link to a short video", "video link", "demo", "demo video", "demo link", "youtube", "youtube link"],
}
STUDENTS = {
    **{key: PERSON[key] for key in ("name", "email", "phone", "branch", "year", "institution")},
    "student_id": [*PERSON["student_id"], "id", "kl id number", "student kl id"],
    "team": ["team", "team name", "group", "group name", "name of the team", "name of team"],
    "team_number": ["team no", "team number", "team id", "group no", "team num", "team sno", "group number"],
    **WORK,
    "project_title": ["project", "project title", "project name", "title", "idea", "title of the project", "title of project"],
    "project_description": ["project description", "description", "problem statement", "problem", "abstract", "idea description", "about the idea"],
    "room": ["room", "room no", "room number", "lab", "venue", "allocated room"],
    "mentor": ["mentor", "mentor name", "mentor email", "guide", "faculty mentor"],
}
TEAMS = {
    "team": ["team", "team name", "group", "group name"],
    **WORK,
    "project_title": ["problem statement", "project", "project title", "title", "idea", "problem statement title", "ps"],
    "project_description": ["project description", "description", "abstract", "idea description", "problem statement description", "about the idea"],
    "room": ["room", "room no", "room number", "lab"],
    "mentor": ["mentor", "mentor email", "guide", "faculty mentor"],
}
MEMBER = {
    "name": ["name", "full name", "student name"],
    "email": ["email", "email id", "mail", "mail id", "e mail"],
    "student_id": ["kl id", "id", "student id", "roll no", "roll number", "reg no", "registration number"],
    "phone": ["phone", "mobile", "contact", "phone number", "mobile number", "whatsapp"],
}
JOBS = {
    "name": [*PERSON["name"], "organiser", "organiser name", "volunteer", "volunteer name", "mentor", "mentor name"],
    "role": ["role", "job", "type", "organiser or volunteer", "as"],
    **{key: PERSON[key] for key in ("employee_id", "student_id", "email", "phone")},
    "rooms": ["rooms", "room", "room numbers", "rooms to look after", "assigned rooms"],
}
MARKING = {
    "round": ["round", "round name", "round no", "round number"],
    "faculty": ["faculty", "faculty email", "faculty employee id", "employee id", "emp id", "faculty id", "login id", "faculty login id", "faculty name",
                "judge", "jury", "evaluator", "email"],
    "room": ["room", "room no", "room number", "lab", "venue"],
    "team": ["team", "team name", "group"],
    "member": ["member", "member email", "student email", "student", "kl id", "student kl id", "roll no"],
}
ROOMS = {
    "name": ["room", "room code", "room no", "room number", "room name", "lab"],
    "capacity": ["max teams", "capacity", "teams", "max", "maximum teams", "no of teams"],
}
# The column that only counts the rows ("#" has no letters). Nobody has to say what it is.
COUNTS_THE_ROWS = {"", "s no", "sno", "sn", "sl no", "slno", "sl", "sr no", "srno", "sr", "serial no", "serial number", "no"}


def member(n: int, part: str) -> list[str]:
    """For a detail of member n of a team: "member 2 email", "m2 email", "email 2", and "leader email" for the first."""
    ways = []
    for word in MEMBER[part]:
        ways += [f"member {n} {word}", f"member{n} {word}", f"m{n} {word}", f"{word} {n}", f"participant {n} {word}",
                 f"student {n} {word}", f"team member {n} {word}"]
        if n == 1:
            ways += [f"leader {word}", f"team leader {word}", f"lead {word}"]
    return [plain(way) for way in ways]


def switches() -> dict[str, list[str]]:
    """{a switch of a job: the headings for it}, such as "Change marks" or "can_change_marks"."""
    ways = {}
    for parts in PARTS.values():
        for name, part in parts.items():
            known = ways.setdefault(name, [])
            known += [way for way in map(plain, (part.label, name, f"can {part.label}", f"can {name}", part.also)) if way and way not in known]
    return ways
