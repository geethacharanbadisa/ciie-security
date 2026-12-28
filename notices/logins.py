"""Login details by email for many people of an event at once: who can get them, who may send them, and how far that is. The email
itself, with its temporary password, is in people/logins.py."""

from collections import Counter
from dataclasses import dataclass

from access.models import EventJob
from access.selectors import own_password_only
from people.logins import login_states, send_login_details
from people.models import Person
from registrations.selectors import everyone_at


@dataclass(frozen=True)
class Group:
    """Some of the people of an event, who get their login details together."""

    many: str  # "Login details emailed to 3 ..."
    role: str  # what they are, for the line in the email on what they find inside


GROUPS = {
    "faculty": Group("faculty member(s)", "faculty"),
    "students": Group("student(s)", "student"),
    "people": Group("organiser(s), volunteer(s) and mentor(s)", "staff"),
}


def may_send(rights, event, who) -> bool:
    """At events with teams. To the faculty: admins, and organisers with the switch "Make faculty passwords". To everyone else:
    admins only."""
    return event.has("teams") and who in GROUPS and (rights.is_admin or (who == "faculty" and rights.can("make_logins")))


def who_can_get_them(event, who, by) -> tuple[list[Person], list[tuple[Person, str]]]:
    """(the people of this group to whom this person may send login details, [(somebody else, why not)])"""
    if who == "faculty":
        people = [job.person for job in event.jobs.judges().active().select_related("person").order_by("person__full_name")]
    elif who == "people":
        people = list(Person.objects.filter(pk__in=event.jobs.active().exclude(job=EventJob.Job.JUDGE).values("person")).order_by("full_name"))
    else:
        people = [place.person for place in everyone_at(event)]
    left_out = own_password_only(people, by)
    return [person for person in people if person.pk not in left_out], [(person, left_out[person.pk]) for person in people if person.pk in left_out]


def send(event, who, people) -> int:
    """A new temporary password for each of these people. Returns how many emails are on their way: nobody gets one without an
    address, or a second one within a few minutes."""
    return sum(send_login_details(person, event=event, role=GROUPS[who].role) for person in people)


class HowFar:
    """How these people stand with their login details, for the page that sends them."""

    def __init__(self, people):
        states = login_states(people)
        self.rows = [(person, states[person.pk]) for person in people]
        self.no_email = [person for person in people if not person.email]
        self.emailable = [person for person in people if person.email]
        self.already = [person for person in self.emailable if states[person.pk].done]
        self.remaining = [person for person in self.emailable if not states[person.pk].done]
        many = Counter(states[person.pk].code for person in self.emailable)
        self.own_password, self.emailed_before, self.failed = many["own_password"], many["sent"] + many["queued"], many["failed"]
        self.only_temporary = many["temp_only"]  # a password from the Excel file of passwords, and no email about it
