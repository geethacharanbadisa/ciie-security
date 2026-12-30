"""Teams, the people in them, what they work on, and the rooms they sit in.

Someone who takes part is in one team of an event at most. Whoever isn't in one yet is "not in a team": nobody ever gets a
made-up team of their own.

The tables of the rooms, the teams and their members were made when these were still part of the hackathon app, and they keep
the names they got there.
"""

import re
from math import inf

import pghistory
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Func, Q, Value
from django.db.models.functions import Lower, Trim
from django.utils import timezone


def clean_team_name(name) -> str:
    """A team name as stored: no spaces at the ends and single spaces inside. Compared ignoring case."""
    return " ".join(str(name or "").split())


def shorter(text, most) -> str:
    """A line that is too long for its column, cut after a whole word: "A very long title…"."""
    return text if len(text) <= most else f"{text[:most - 1].rsplit(' ', 1)[0]}…"


def clean_team_number(value) -> str:
    """A team number as stored: trimmed, and "7.0" (an Excel number cell read as text) becomes "7"."""
    text = " ".join(str(value if value is not None else "").split())
    if re.fullmatch(r"\d+\.0+", text):
        text = text.split(".", 1)[0]
    return text


def team_number_order(team) -> tuple:
    """Sort key: numbered teams first, by number (2 before 10), then the rest by name."""
    number = team.number or ""
    return (not number, int(number) if number.isdigit() else inf, number.lower(), team.name.lower())


# The same normalisation in SQL, so the database itself refuses "Team  A" next to "team a".
TEAM_NAME_KEY = Lower(Trim(Func(F("name"), Value(r"\s+"), Value(" "), Value("g"), function="REGEXP_REPLACE")))


ROOM_CODE = re.compile(r"^([A-Z]+)(\d+)(\d\d)$")


def clean_room_code(code: str) -> str:
    """Upper-case, no spaces or dashes: " l-502 " -> "L502"."""
    return re.sub(r"[\s-]+", "", code or "").upper()


def parse_room_code(code: str):
    """Letters = block, last two digits = room, digits between = floor: L502 -> ("L", "5", "02"), L1002 -> ("L", "10", "02").

    None if it isn't letters followed by at least three digits.
    """
    match = ROOM_CODE.match(clean_room_code(code))
    return (match.group(1), str(int(match.group(2))), match.group(3)) if match else None


@pghistory.track()
class TeamRules(models.Model):
    """How teams work at one event. An event without rules of its own goes by the defaults (selectors.rules_of)."""

    event = models.OneToOneField("events.Event", on_delete=models.CASCADE, related_name="team_rules")
    smallest = models.PositiveSmallIntegerField("smallest team", default=1, help_text="1 if someone may come alone.")
    largest = models.PositiveSmallIntegerField("largest team", default=6, help_text="Everyone in the team, with its leader.")
    people_make_teams = models.BooleanField(
        "people make their own teams", default=True,
        help_text="Off: only the organisers put people in teams. Teams also lock by themselves once the judges have theirs.",
    )
    problems_from = models.DateTimeField("teams see the problems from", null=True, blank=True, help_text="Empty: right away.")
    ideas_until = models.DateTimeField(
        "teams can pick a problem and send in their idea until", null=True, blank=True, help_text="Empty: until the event is over."
    )
    by_category = models.BooleanField(
        "every team is in a category", default=False, db_default=False, help_text="Off: the names below are kept, but nobody sees them."
    )
    categories = models.JSONField(
        default=list, blank=True, db_default=[],
        help_text="The names of the categories. A team gets the one of the problem that it picks, or picks one with its idea.",
    )
    asks_for_code = models.BooleanField("teams give a link to their code", default=False, db_default=False)
    asks_for_video = models.BooleanField("teams give a link to a short video", default=False, db_default=False)
    more_links = models.JSONField(
        default=list, blank=True, db_default=[], help_text="What else teams can give a link to, such as their website or their photos."
    )
    people_can_ask = models.BooleanField(
        "people can ask to join a team", default=True, db_default=True,
        help_text="Whoever has no team sees the ones that have room and asks to join. The leader of the team says yes or no.",
    )

    class Meta:
        verbose_name = verbose_name_plural = "team rules"
        constraints = [
            models.CheckConstraint(condition=Q(smallest__gte=1, largest__gte=F("smallest")), name="team_sizes_make_sense"),
        ]

    def __str__(self):
        return f"Teams of {self.size}"

    @property
    def size(self) -> str:
        """"2 to 4", or "3" where every team is as big."""
        return f"{self.smallest}" if self.smallest == self.largest else f"{self.smallest} to {self.largest}"


OWN_NUMBER = re.compile(r"(?:([A-Z]{1,8})[-_]?|([A-Z]{2,8}) )0*(\d+)\b|0*(\d{4,})\b")


def own_number(title) -> str:
    """The number that a problem has of its own, where its title begins with one: "PS7" for "PS-07 Clean water", or else ""."""
    found = OWN_NUMBER.match(title)
    return "".join(filter(None, found.groups())) if found else ""


def without_number(title) -> str:
    """The title of a problem without the number of its own: "Clean water" for "PS-07 Clean water"."""
    return OWN_NUMBER.sub("", title, count=1).lstrip(" .:-–)") if own_number(title) else title


IN_FRONT = re.compile(r"^(?:\d{1,3}[.)]|[-•*])\s+")  # the number or the dot that a line of a list starts with


def title_and_more(words) -> tuple[str, str]:
    """A problem in one line as the list keeps it: (its title, the whole of it where that is too long for a title)."""
    words = " ".join(IN_FRONT.sub("", words).split())
    title = shorter(words, Problem._meta.get_field("title").max_length)
    return title, "" if title == words else words


@pghistory.track()
class Problem(models.Model):
    """Something to solve, or a problem statement, as the pages say. The organisers of an event make the list, and each team picks one from it.

    selectors.problems_of fetches how many teams have picked each one, as .picked.
    """

    event = models.ForeignKey("events.Event", on_delete=models.CASCADE, related_name="problems")
    position = models.PositiveSmallIntegerField("number", default=0)
    title = models.CharField(max_length=200)
    details = models.TextField(blank=True)
    category = models.CharField(
        max_length=150, blank=True, db_default="", help_text="One of the categories of the event. The teams that pick this problem are in it too."
    )
    most_teams = models.PositiveSmallIntegerField("how many teams can pick it", null=True, blank=True, help_text="Empty: as many as like.")

    class Meta:
        ordering = ["event", "position", "id"]

    def __str__(self):
        return self.title if own_number(self.title) else f"{self.position}. {self.title}"

    @property
    def left(self) -> int | None:
        """How many more teams can pick it, or None where as many as like can."""
        return None if self.most_teams is None else max(self.most_teams - self.picked, 0)


@pghistory.track(meta={"db_table": "hackathon_roomevent"})
class Room(models.Model):
    event = models.ForeignKey("events.Event", on_delete=models.PROTECT, related_name="rooms")
    name = models.CharField("room number", max_length=100, help_text="For example L502: block L, floor 5, room 02.")
    building = models.CharField("building / notes", max_length=150, blank=True)
    capacity = models.PositiveIntegerField("max capacity (teams)", null=True, blank=True, help_text="How many teams fit. Used by the automatic room assignment.")
    block = models.CharField(max_length=20, blank=True, help_text="Read from the code; change it if the code doesn't follow the pattern.")
    floor = models.CharField(max_length=10, blank=True, help_text="Read from the code; change it if the code doesn't follow the pattern.")
    code_unread = models.BooleanField("code could not be read", default=False, editable=False)
    volunteers = models.ManyToManyField(
        "access.EventJob", blank=True, related_name="rooms",
        help_text="Who looks after this room. A volunteer sees only their rooms, and takes attendance only there.",
    )

    class Meta:
        db_table = "hackathon_room"
        ordering = ["event", "block", "floor", "name"]
        constraints = [models.UniqueConstraint("event", Lower("name"), name="room_name_unique_per_event")]

    def __str__(self):
        return self.name  # people see just the room number, like L502

    def save(self, *args, **kwargs):
        # Block and floor always come from the room number, so they can't drift from it.
        parsed = parse_room_code(self.name)
        if parsed:
            self.name = clean_room_code(self.name)
            self.block, self.floor = parsed[0], parsed[1]
        self.code_unread = parsed is None and not (self.block and self.floor)
        super().save(*args, **kwargs)

    @property
    def on_floor(self) -> tuple[str, str]:
        """Its block and floor: rooms for which this is the same are on one floor. Both are empty where nobody knows it."""
        return self.block, self.floor


def room_order(room) -> tuple:
    """Sort key: block by block and floor by floor (2 before 10), and those of which nobody knows the floor at the end."""
    return (not room.floor, room.block, int(room.floor) if room.floor.isdigit() else inf, room.floor, room.name)


def walking_order(team) -> tuple:
    """Sort key for the teams that somebody goes to: room by room, so that nobody walks back and forth, and in each room by number."""
    return (team.room is None, room_order(team.room) if team.room else (), team_number_order(team))


LINKS = {"link": "Slides", "code_link": "Code", "video_link": "Video"}  # what a team gives a web address of: {the field: what it is}


class TeamQuerySet(models.QuerySet):
    def with_an_idea(self):
        return self.exclude(project_title="", more_links=[], **dict.fromkeys(LINKS, ""))

    def with_everything(self, needed):
        """The ones of them that have filled in all these boxes too: teams.selectors.Work.needed."""
        found = self.with_an_idea()
        for name in needed:
            found = found.exclude(**{name: ""})
        return found


@pghistory.track(meta={"db_table": "hackathon_teamevent"})
class Team(models.Model):
    event = models.ForeignKey("events.Event", on_delete=models.PROTECT, related_name="teams")
    name = models.CharField(max_length=150)
    problem = models.ForeignKey(
        Problem, null=True, blank=True, on_delete=models.SET_NULL, related_name="teams", help_text="The one it picked from the list."
    )
    # Its idea, or its project at a hackathon.
    project_title = models.CharField(max_length=200, blank=True)
    project_description = models.TextField("project description / problem statement", blank=True)
    link = models.URLField("link to its slides", max_length=500, blank=True, db_default="")
    code_link = models.URLField("link to its code", max_length=500, blank=True, db_default="")
    video_link = models.URLField("link to its video", max_length=500, blank=True, db_default="")
    more_links = models.JSONField(
        default=list, blank=True, db_default=[], help_text="Those that only this event asks for: [[what it is, the web address]]."
    )
    idea_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, editable=False, on_delete=models.SET_NULL, related_name="+",
        help_text="Who in the team sent the idea in, or changed it last.",
    )
    idea_at = models.DateTimeField(null=True, blank=True, editable=False)
    number = models.CharField("team number", max_length=30, blank=True,
                              help_text="From the Team No column of the students Excel. Unique in this hackathon.")
    category = models.CharField(max_length=150, blank=True)
    room = models.ForeignKey(Room, null=True, blank=True, on_delete=models.SET_NULL, related_name="teams")
    mentor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="mentored_teams",
        help_text="A faculty member of this event. They can never be allocated to judge this team.",
    )
    mentor_name = models.CharField(
        max_length=150, blank=True, help_text="For a mentor who has no account, as written in the upload."
    )
    takes_people = models.BooleanField(
        "people can ask to join", default=True, db_default=True, help_text="Off: its leader wants nobody to ask. The leader can still add people."
    )
    looks_for = models.CharField("who it looks for", max_length=200, blank=True, db_default="", help_text="For example: somebody who can design.")
    extra = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TeamQuerySet.as_manager()

    class Meta:
        db_table = "hackathon_team"
        ordering = ["event", "name"]
        constraints = [
            models.UniqueConstraint("event", TEAM_NAME_KEY, name="team_name_unique_per_event_normalised"),
            models.UniqueConstraint(fields=["event", "number"], condition=~Q(number=""), name="team_number_unique_per_event"),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.name = clean_team_name(self.name)
        self.number = clean_team_number(self.number)
        super().save(*args, **kwargs)

    @property
    def number_name(self) -> str:
        """The name an unnamed numbered team gets: "Team 7"."""
        return f"Team {self.number}" if self.number else ""

    @property
    def has_number_name(self) -> bool:
        return bool(self.number) and self.name.lower() == self.number_name.lower()

    def clean(self):
        if self.room_id and self.event_id and self.room.event_id != self.event_id:
            raise ValidationError({"room": "That room belongs to another event."})

    @property
    def has_idea(self) -> bool:
        return bool(self.project_title or self.links)

    @property
    def links(self) -> dict[str, str]:
        """The web addresses that it gave: {"Slides": "https://…"}."""
        return {what: address for field, what in LINKS.items() if (address := getattr(self, field))} | dict(self.more_links)

    @property
    def mentor_display(self) -> str:
        return self.mentor.display_name if self.mentor else self.mentor_name


@pghistory.track(meta={"db_table": "hackathon_teammemberevent"})
class TeamMember(models.Model):
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="members")
    # One registration is one person at one event, so this keeps a person in at most one team per event.
    registration = models.OneToOneField(
        "registrations.Registration", on_delete=models.PROTECT, related_name="team_membership"
    )
    is_leader = models.BooleanField("team leader", default=False)
    extra = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "hackathon_teammember"
        ordering = ["team", "-is_leader", "registration__person__full_name"]
        verbose_name = "team member"
        constraints = [
            models.UniqueConstraint(fields=["team"], condition=Q(is_leader=True), name="one_leader_per_team"),
        ]

    def __str__(self):
        return f"{self.registration.person} in {self.team}"

    def clean(self):
        if self.team_id and self.registration_id and self.team.event_id != self.registration.event_id:
            raise ValidationError("The team and the registration belong to different events.")


class JoinRequest(models.Model):
    """Somebody who is in no team asks one that has room whether they can join it. The rules for that are in looking.py."""

    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="join_requests")
    registration = models.ForeignKey("registrations.Registration", on_delete=models.CASCADE, related_name="join_requests")
    words = models.CharField("what they say about themselves", max_length=300, blank=True)
    asked_at = models.DateTimeField(default=timezone.now)
    said_yes = models.BooleanField("the answer", null=True, blank=True, help_text="Empty until the leader of the team has answered.")
    answered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["asked_at", "pk"]
        constraints = [models.UniqueConstraint(fields=["team", "registration"], name="ask_a_team_only_once")]

    def __str__(self):
        return f"{self.registration.person} asks {self.team}"
