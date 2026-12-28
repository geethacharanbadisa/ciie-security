"""A hackathon can have over 700 people. So no page may ask the database once more for each person, team or room on it: this opens
every page of an event, makes the event bigger, and opens them again."""

import re
from datetime import timedelta

import pytest
from django.db import connection, reset_queries
from django.test.utils import CaptureQueriesContext
from django.urls import NoReverseMatch, get_resolver, reverse
from django.utils import timezone

from access.services import give_job
from attendance.services import list_to_tick, note
from events.models import Question
from helpdesk.services import call
from judging.models import Assignment, Score
from programme.models import Point
from programme.services import tell
from teams import ideas
from teams.models import Problem, Room
from teams.services import join
from times.services import give_times

pytestmark = pytest.mark.django_db
SPARE = 2  # queries that may come on top, such as for a list that had been empty


def names_of_pages(patterns=None):
    """Every address of the website."""
    for pattern in get_resolver().url_patterns if patterns is None else patterns:
        if hasattr(pattern, "url_patterns"):
            if not getattr(pattern, "namespace", None):  # the Django admin has pages of its own
                yield from names_of_pages(pattern.url_patterns)
        elif pattern.name:
            yield pattern.name


class BigEvent:
    """An event with everything that its kind can have, which grows by any number of teams, or of people where there are none."""

    def __init__(self, event, make_person, team_of, place_of):
        self.event, self.team_of, self.place_of = event, team_of, place_of
        self.organiser = make_person(full_name="Olga Organiser")
        give_job(event, self.organiser, "organiser")
        self.volunteer, _ = give_job(event, make_person(full_name="Vikram Volunteer"), "volunteer")
        self.judge = self.mentor = self.round = self.student = None
        if event.has("questions"):
            Question.objects.create(event=event, key="food", label="What do you eat?", kind="choice", options=["Veg", "Non-veg"], required=True)
        if event.has("judges"):
            self.judge, _ = give_job(event, make_person(full_name="Nisha Judge"), "judge")
            self.round = event.rounds.create(name="First look", opens_at=event.starts_at, closes_at=event.ends_at, total_marks=20)
            self.round.criteria.create(label="Idea", max_marks=20)
        if event.has("mentors"):
            self.mentor, _ = give_job(event, make_person(full_name="Mina Mentor"), "mentor")

    @property
    def people(self) -> list:
        """One person for each way of seeing the event."""
        return [one for one in (self.organiser, self.volunteer.person, self.student, self.judge and self.judge.person, self.mentor and self.mentor.person) if one]

    @property
    def things(self) -> list:
        """What a page can be about: one of each kind."""
        event = self.event
        lists = [list_to_tick(event)] if event.has_name_lists else []
        return [one for one in (self.round, self.judge, *lists, event.teams.first(), event.rooms.first(), event.registrations.first(),
                                event.problems.first(), event.questions.first(), self.mentor, self.volunteer) if one]

    def grow(self, numbers):
        for number in numbers:
            if self.event.has("teams"):
                self.add_team(number)
            else:
                self.come(self.place_of(self.event, f"Person {number}"))
        if self.event.has("times"):
            give_times(self.event, self.round, start=self.event.starts_at, minutes=5, places=["Hall"])
        for number in numbers if self.event.has("plan") else ():
            Point.objects.create(event=self.event, words=f"Talk {number}", starts_at=self.event.starts_at + timedelta(minutes=number))
            tell(self.event, self.organiser, f"Talk {number} is over.")

    def come(self, place):
        self.student = self.student or place.person
        if self.event.has_name_lists:
            note(list_to_tick(self.event), place, True, by=self.organiser)

    def add_team(self, number):
        team, place = self.team_of(self.event, f"Person {number}", f"Team {number}")
        join(self.place_of(self.event, f"Friend {number}"), team)
        self.come(place)
        if self.event.has("problems"):
            ideas.save_problem(Problem(event=self.event, title=f"Problem {number}"))
            ideas.pick(place, self.event.problems.last())
        if self.event.has("ideas"):
            ideas.send_idea(place, title=f"Idea {number}", words="In a few words", links={})
        team.refresh_from_db()
        if self.event.has("rooms"):
            team.room = Room.objects.create(event=self.event, name=f"R1{number:02}")
            self.volunteer.rooms.add(team.room)
        if self.mentor:
            team.mentor = self.mentor.person
        team.save()
        if self.event.has("help"):
            call(place, "Our plug has no power.")
        if self.judge:
            sheet = Assignment.objects.create(round=self.round, faculty=self.judge, team=team, submitted_at=timezone.now() if number % 2 else None)
            Score.objects.create(assignment=sheet, criterion=self.round.criteria.get(), marks=10)


def pages_of(client, admin, event, things) -> dict[str, str]:
    """{the name of a page: its address}, for My events, every page that needs nothing but an event, and every page about one thing of
    it, such as a round or a team: the first of these that it opens for."""
    client.force_login(admin)
    pages = {"my_events": reverse("my_events")}
    for name in names_of_pages():
        for args in ([event.slug], *([event.slug, thing.pk] for thing in things)):
            try:
                address = reverse(name, args=args)
            except NoReverseMatch:
                continue
            if client.get(address).status_code == 200:
                pages[name] = address
                break
    return pages


def count_queries(client, person, pages) -> dict[str, list[str]]:
    """{a page that this person may open: what it asks the database}"""
    client.force_login(person)
    asked = {}
    for name, address in pages.items():
        reset_queries()  # Django keeps the last 9,000 and counts nothing beyond them
        with CaptureQueriesContext(connection) as queries:
            answer = client.get(address)
        if answer.status_code == 200:
            asked[name] = [query["sql"] for query in queries]
            assert asked[name], name
    return asked


def most_repeated(queries) -> str:
    alike = [re.sub(r"\d+|'[^']*'", "?", sql) for sql in queries]
    return max(alike, key=alike.count)[:300]


@pytest.mark.parametrize("kind", ["session", "ideathon", "pitching", "hackathon"])
def test_a_bigger_event_needs_no_more_queries(client, make_event, make_person, admin_user, team_of, place_of, kind):
    now = timezone.now()
    event = make_event(kind=kind, title="Big one", venue="Hall", teams=None if kind == "session" else (1, 4),
                       starts_at=now - timedelta(hours=1), ends_at=now + timedelta(hours=5))
    if event.has("teams") and not event.has("rooms"):
        event.blocks = [*event.blocks, "rooms"]
        event.save()
    big = BigEvent(event, make_person, team_of, place_of)
    big.grow(range(1, 4))
    pages = pages_of(client, admin_user, event, big.things)
    before = {person: count_queries(client, person, pages) for person in (admin_user, *big.people)}
    assert len(before[admin_user]) > 20 and "my_events" in before[big.student]
    big.grow(range(4, 12))
    grown = [f"{name} for {person}: {len(few[name])} queries, then {len(queries)}. {most_repeated(queries)}"
             for person, few in before.items() for name, queries in count_queries(client, person, {name: pages[name] for name in few}).items()
             if len(queries) > len(few[name]) + SPARE]
    assert not grown, "\n".join(grown)
