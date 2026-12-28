"""The kinds of sheets that can be uploaded for an event, and the words for each."""

from dataclasses import dataclass

from ops.words import counted

STUDENTS, TEAMS, FACULTY, JOBS, MARKING, ROOMS = "students", "teams", "faculty", "people", "allocations", "rooms"


@dataclass(frozen=True)
class Kind:
    name: str
    holds: str  # what the upload page says is in it
    page: str  # the page that shows what came in
    one: str = "person"  # what a row is, once it is in
    many: str = "people"

    def count(self, n) -> str:
        """"12 students"."""
        return counted(n, self.one, self.many)


AT_A_HACKATHON = {
    STUDENTS: Kind("Students", "Students (one row per student)", "hackathon_manage_students", "student", "students"),
    TEAMS: Kind("Teams", "Teams (one row per team, with its members)", "hackathon_manage_teams", "team", "teams"),
    FACULTY: Kind("Faculty", "Faculty (judges)", "hackathon_manage_faculty", "faculty member", "faculty members"),
    JOBS: Kind("Who does what", "Organisers, volunteers and mentors (one row per person, with a Role column)", "event_people"),
    MARKING: Kind("Allocations", "Allocations", "hackathon_manage_allocations", "allocation", "allocations"),
    ROOMS: Kind("Rooms", "Rooms", "hackathon_manage_rooms", "room", "rooms"),
}
ELSEWHERE = {
    STUDENTS: Kind("People", "People who take part (one row per person)", "participants"),
    TEAMS: Kind("Teams", "Teams (one row per team, with its members)", "event_teams", "team", "teams"),
    FACULTY: Kind("Judges", "Judges (one row per person)", "event_people", "judge", "judges"),
    JOBS: Kind("Who does what", "Organisers and volunteers (one row per person, with a Role column)", "event_people"),
    MARKING: Kind("Who marks which team", "Which judge marks which team", "event_judges", "team to mark", "teams to mark"),
    ROOMS: Kind("Rooms", "Rooms", "event_rooms", "room", "rooms"),
}
NEEDS = {TEAMS: "teams", FACULTY: "judges", MARKING: "judges", ROOMS: "rooms"}  # the block of an event that a sheet is about
FOR_ADMINS = (JOBS,)  # it makes organisers


def kind_of(event, key) -> Kind:
    return (AT_A_HACKATHON if event.is_hackathon else ELSEWHERE)[key]


def kinds_for(event, *, admin: bool) -> dict[str, str]:
    """The sheets that can be uploaded for this event, and what each one holds."""
    return {key: kind_of(event, key).holds for key in AT_A_HACKATHON
            if (admin or key not in FOR_ADMINS) and (key not in NEEDS or event.has(NEEDS[key]))}
