"""The kinds of sheets that can be uploaded for an event, and the words for each."""

from dataclasses import dataclass

STUDENTS, TEAMS, FACULTY, JOBS, MARKING, ROOMS = "students", "teams", "faculty", "people", "allocations", "rooms"


@dataclass(frozen=True)
class Kind:
    name: str
    holds: str  # what the upload page says is in it
    one: str = "person"  # what a row is, once it is in
    many: str = "people"

    def count(self, n) -> str:
        """"12 students"."""
        return f"{n} {self.one if n == 1 else self.many}"


AT_A_HACKATHON = {
    STUDENTS: Kind("Students", "Students (one row per student)", "student", "students"),
    TEAMS: Kind("Teams", "Teams (one row per team, with its members)", "team", "teams"),
    FACULTY: Kind("Faculty", "Faculty (judges)", "faculty member", "faculty members"),
    JOBS: Kind("Who does what", "Organisers, volunteers and mentors (one row per person, with a Role column)"),
    MARKING: Kind("Allocations", "Allocations", "allocation", "allocations"),
    ROOMS: Kind("Rooms", "Rooms", "room", "rooms"),
}
ELSEWHERE = {
    **AT_A_HACKATHON,
    STUDENTS: Kind("People", "People who take part (one row per person)"),
    FACULTY: Kind("Judges", "Judges (one row per person)", "judge", "judges"),
    JOBS: Kind("Who does what", "Organisers and volunteers (one row per person, with a Role column)"),
    MARKING: Kind("Who marks which team", "Which judge marks which team", "team to mark", "teams to mark"),
}
NEEDS = {TEAMS: "teams", FACULTY: "judges", MARKING: "judges", ROOMS: "rooms"}  # the block of an event that a sheet is about
FOR_ADMINS = (JOBS,)  # it makes organisers


def kind_of(event, key) -> Kind:
    return (AT_A_HACKATHON if event.is_hackathon else ELSEWHERE)[key]


def kinds_for(event, *, admin: bool) -> dict[str, str]:
    """The sheets that can be uploaded for this event, and what each one holds."""
    return {key: kind_of(event, key).holds for key in AT_A_HACKATHON
            if (admin or key not in FOR_ADMINS) and (key not in NEEDS or event.has(NEEDS[key]))}
