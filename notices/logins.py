"""Login details for many people of an event at once, by email or in an Excel file: who can get them, who may send them, and how far
that is. The email itself, with its temporary password, is in people/logins.py."""

from collections import Counter
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from access.models import EventJob
from access.selectors import own_password_only
from people.logins import TEMP_PASSWORD_DAYS, login_states, send_login_details
from people.models import Person
from people.services import issue_temp_password
from registrations.notify import for_the_others

DAYS_AFTER = 2  # so long after the event a password from the Excel file still works
A_FEW = 5  # emails that go out while somebody waits for the page. The worker sends more than that


# The people of an event who get their login details together, and what they are in the email that tells them what they find inside.
GROUPS = {"students": "student", "faculty": "faculty", "people": "staff"}


def group_of(job) -> str:
    """The group of whoever has this job."""
    return "faculty" if job in EventJob.FOR_FACULTY else "people"


def whose(event, who) -> str:
    """Whose login details they are."""
    if who == "faculty":
        return "judges and mentors" if event.has("mentors") else "judges"
    return "people who take part" if who == "students" else "organisers and volunteers"


def may_send(rights, event, who) -> bool:
    """At events with teams. To the faculty: admins, and organisers with the switch "Make faculty passwords". To everyone else:
    admins only."""
    return event.has("teams") and who in GROUPS and (rights.is_admin or (who == "faculty" and rights.can("make_logins")))


def who_can_get_them(event, who, by, hears=None) -> tuple[list[Person], list[tuple[Person, str]]]:
    """(the people of this group to whom this person may send login details, [(somebody else, why not)]). hears: which of those who
    take part (notices/who_hears.py)."""
    if who == "students":
        people = [place.person for place in hears.places]
    else:
        teaches = Q(job__in=EventJob.FOR_FACULTY)
        jobs = event.jobs.active().filter(teaches if who == "faculty" else ~teaches)
        people = list(Person.objects.filter(pk__in=jobs.values("person")).order_by("full_name"))
    left_out = own_password_only(people, by)
    return [person for person in people if person.pk not in left_out], [(person, left_out[person.pk]) for person in people if person.pk in left_out]


def send(event, who, people, hears=None) -> int:
    """A new temporary password for each of these people. Returns how many emails are on their way: nobody gets one without an
    address, or a second one within a few minutes. hears: if only the leaders of the teams get one, it says so."""
    more = {place.person_id: for_the_others(place) for place in hears.places} if hears and hears.only_leaders else {}
    send_now = None if len(people) <= A_FEW else False
    return sum(send_login_details(person, event=event, role=GROUPS[who], more=more.get(person.pk, ""), send_now=send_now) for person in people)


def send_to(event, who, rows, *, by) -> tuple[list, list[tuple[Person, str]]]:
    """The same to some who were chosen by hand. rows: their places or their jobs here. Returns (the ones to whom an email is on its
    way, [(somebody else, why nothing went to them)])."""
    not_by_them, sent, left_out = own_password_only([row.person for row in rows], by), [], []
    for row in rows:
        why = not_by_them.get(row.person_id) or ("" if row.person.email else "there is no email address for them")
        if not why and send(event, who, [row.person]):
            sent.append(row)
        else:
            left_out.append((row.person, why or "they got them a few minutes ago"))
    return sent, left_out


def file_works_until(event):
    """When the passwords in an Excel file stop working. It is handed out by hand, so they last until the event is over."""
    return max(event.ends_at + timedelta(days=DAYS_AFTER), timezone.now() + timedelta(days=TEMP_PASSWORD_DAYS))


@transaction.atomic
def passwords_for(event, people) -> list[tuple[Person, str]]:
    """A new temporary password for each of these people, which nobody emails to them: it is in what this returns and nowhere else."""
    return [(person, issue_temp_password(person, file_works_until(event))) for person in people]


class HowFar:
    """How these people stand with their login details, for the page that sends them."""

    def __init__(self, people):
        states = login_states(people)
        self.rows = [(person, states[person.pk]) for person in people]
        self.without = [person for person in people if not person.has_usable_password()]  # they get one from a file of new passwords
        self.no_email = [person for person in people if not person.email]
        self.emailable = [person for person in people if person.email]
        self.already = [person for person in self.emailable if states[person.pk].done]
        self.remaining = [person for person in self.emailable if not states[person.pk].done]
        many = Counter(states[person.pk].code for person in self.emailable)
        self.own_password, self.emailed_before, self.failed = many["own_password"], many["sent"] + many["queued"], many["failed"]
        self.only_temporary = many["temp_only"]  # a password from the Excel file of passwords, and no email about it
