"""People keep their work when the list of jobs takes the place of the old tables, and events keep what they have when each
gets its own blocks: the database is taken back to how the version before had it, filled in the old way, and brought forward
again. That a new portal, with nobody in it, comes through it too shows when the database for the tests is made."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Group
from django.utils import timezone

from access.models import EventJob
from access.rules import ACTIONS, Rights
from events.models import Event
from hackathon.models import Attendance
from judging.models import Assignment
from people.models import Person
from tests.old_portal import OldPortal, moved_together

BEFORE = {
    "attendance": None, "access": None, "checkin": "0004_ticked_on_the_list", "events": "0006_students_form_teams",
    "hackathon": "0020_star_ratings", "people": "0005_designation_and_constants", "teams": None,
}
OLD_TABLES = [
    "hackathon_eventfaculty", "hackathon_eventfacultyevent", "hackathon_supervisor", "hackathon_supervisorevent",
    "hackathon_volunteer", "hackathon_volunteerevent", "hackathon_volunteer_rooms",
    "events_event_coordinators", "events_event_door_team",
]
# What a supervisor could do who was just added: look around, and what their switches allowed from the start.
SUPERVISOR = {"answer_calls", "run_event", "see_marks", "edit_teams", "edit_allocations", "edit_rounds", "download", "see_floors", "see_progress",
              "take_attendance", "judge_attendance"}
VOLUNTEER = {"take_attendance", "judge_attendance", "see_progress", "see_floors"}


class WithoutJobs(OldPortal):
    events = 0

    def event(self, title, **kwargs):
        self.events += 1
        now = timezone.now()
        return self.table("events.Event").create(
            title=title, slug=f"{title.lower()}-{self.events}",
            **{"starts_at": now, "ends_at": now + timedelta(days=1), "status": "published", **kwargs})

    def hackathon(self, title="Hack"):
        return self.event(title, kind="hackathon")


def judges(old):
    hack = old.hackathon()
    asha, bala = old.person("Dr. Asha", kind="faculty"), old.person("Dr. Bala", kind="faculty")
    old.table("hackathon.EventFaculty").create(event=old.hackathon("Earlier"), person=bala)
    first = old.table("hackathon.EventFaculty").create(event=hack, person=asha, extra={"Cabin": "C-101"})
    second = old.table("hackathon.EventFaculty").create(event=hack, person=bala, is_active=False)
    round_ = old.table("hackathon.Round").create(event=hack, name="Round 1", position=1)
    team = old.table("hackathon.Team").create(event=hack, name="Alpha")
    old.table("hackathon.Assignment").create(round=round_, faculty=second, team=team)
    old.table("hackathon.Attendance").create(round=round_, faculty=first, present=True, marked_by=asha)
    return SimpleNamespace(hack=hack, asha=asha, first=first, second=second)


def supervisors(old):
    hack, talk = old.hackathon(), old.event("Talk")
    was_a_hackathon = old.event("Workshop")
    add = old.table("hackathon.Supervisor").create
    plain, picked, switched_off, both, both_off, coordinator, elsewhere = [old.person() for _ in range(7)]
    add(event=hack, person=plain, extra={"Cabin": "C-101"})
    add(event=hack, person=picked, kind="student", can_view_marks=False, can_edit_teams=False, can_edit_allocations=False,
        can_edit_rounds=False, can_download=False, can_view_floors=False, can_change_marks=True, can_add_faculty=True)
    add(event=hack, person=switched_off, is_active=False)
    add(event=hack, person=both, can_view_marks=False, can_publish=True)
    add(event=hack, person=both_off, can_view_marks=False, is_active=False)
    add(event=was_a_hackathon, person=elsewhere)
    hack.coordinators.add(both, both_off, coordinator)
    talk.coordinators.add(coordinator)
    return SimpleNamespace(hack=hack, talk=talk, was_a_hackathon=was_a_hackathon, plain=plain, picked=picked, switched_off=switched_off,
                           both=both, both_off=both_off, coordinator=coordinator, elsewhere=elsewhere)


def volunteers(old):
    hack, talk = old.hackathon(), old.event("Talk")
    over = old.event("Over", starts_at=timezone.now() - timedelta(hours=9), ends_at=timezone.now() - timedelta(hours=7))
    add = old.table("hackathon.Volunteer").create
    first_room, second_room = [old.table("hackathon.Room").create(event=hack, name=name) for name in ("L501", "L502")]
    vani, ravi, away, dana = [old.person() for _ in range(4)]
    add(event=hack, person=vani).rooms.set([first_room, second_room])
    add(event=hack, person=ravi, can_faculty_attendance=False, can_view_progress=False).rooms.set([second_room])
    add(event=hack, person=away, is_active=False)
    for event in (talk, over, hack):
        event.door_team.add(dana)
    hack.door_team.add(vani)
    return SimpleNamespace(hack=hack, talk=talk, over=over, vani=vani, ravi=ravi, away=away, dana=dana)


def mentors(old):
    hack, was_a_hackathon = old.hackathon(), old.event("Workshop")
    asha, bala = old.person("Dr. Asha", kind="faculty"), old.person("Dr. Bala", kind="faculty")
    old.table("hackathon.EventFaculty").create(event=hack, person=asha)
    for event, name, mentor in ((hack, "Alpha", asha), (hack, "Beta", asha), (hack, "Gamma", None), (was_a_hackathon, "Delta", bala)):
        old.table("hackathon.Team").create(event=event, name=name, mentor=mentor, mentor_name="" if mentor else "Prof. Outside")
    return SimpleNamespace(hack=hack, was_a_hackathon=was_a_hackathon, asha=asha, bala=bala)


def groups(old):
    ids = {name: Group.objects.get_or_create(name=name)[0].pk for name in ("Admin", "Coordinator", "Faculty")}
    root, admin, coordinator = old.person(is_staff=True, is_superuser=True), old.person(is_staff=True), old.person(is_staff=True)
    lecturer = old.person()
    for person, group in ((admin, "Admin"), (coordinator, "Coordinator"), (lecturer, "Faculty")):
        person.groups.add(ids[group])
    return SimpleNamespace(root=root, admin=admin, coordinator=coordinator, lecturer=lecturer)


@pytest.fixture(scope="module")
def moved(django_db_setup, django_db_blocker):
    with moved_together(django_db_blocker, WithoutJobs, BEFORE, [judges, supervisors, volunteers, mentors, groups], OLD_TABLES) as filled:
        yield filled


def may_do(person, event) -> set:
    """Everything they may do there now."""
    rights = Rights(Person.objects.get(pk=person.pk), Event.objects.get(pk=event.pk))
    return {action for action in ACTIONS if rights.can(action)}


def test_judges_keep_their_teams_and_attendance(moved, db):
    was = moved["judges"]
    rows = EventJob.objects.filter(event_id=was.hack.pk).order_by("pk")
    assert list(rows.values_list("pk", "job", "person__full_name", "is_active", "extra", "created_at")) == [
        (was.first.pk, "judge", "Dr. Asha", True, {"Cabin": "C-101"}, was.first.created_at),
        (was.second.pk, "judge", "Dr. Bala", False, {}, was.second.created_at)]
    assert Assignment.objects.get().faculty.person.full_name == "Dr. Bala"
    assert Attendance.objects.get().faculty.person.full_name == "Dr. Asha"
    # Someone new gets an id that the old table never gave out, even if the version before runs again for a while.
    assert EventJob.objects.create(event_id=was.hack.pk, person_id=was.asha.pk, job="mentor").pk > was.second.pk + 500


def test_supervisors_and_coordinators_keep_their_rights(moved, db):
    was = moved["supervisors"]
    hack, talk = was.hack, was.talk
    assert may_do(was.plain, hack) == SUPERVISOR
    assert may_do(was.picked, hack) == {"run_event", "answer_calls", "take_attendance", "judge_attendance", "change_marks", "add_judges"}
    assert may_do(was.switched_off, hack) == set()
    assert may_do(was.both, hack) == SUPERVISOR - {"see_marks"} | {"publish", "edit_event"}  # their own switches still count
    assert may_do(was.both_off, hack) == may_do(was.coordinator, hack) == SUPERVISOR | {"edit_event"}
    assert may_do(was.coordinator, talk) == SUPERVISOR | {"edit_event", "give_jobs"}  # they could share the link for the door
    assert may_do(was.elsewhere, was.was_a_hackathon) == set()
    assert may_do(was.plain, talk) == set()
    assert EventJob.objects.get(person_id=was.plain.pk).extra == {"Cabin": "C-101"}


def test_volunteers_keep_their_rooms_and_the_door_team_its_door(moved, db):
    was = moved["volunteers"]
    assert may_do(was.vani, was.hack) == VOLUNTEER
    assert may_do(was.ravi, was.hack) == {"take_attendance", "see_floors"}
    assert may_do(was.away, was.hack) == set()
    rooms = {row.person_id: [room.name for room in row.rooms.all()] for row in EventJob.objects.volunteers().filter(event_id=was.hack.pk)}
    assert rooms == {was.vani.pk: ["L501", "L502"], was.ravi.pk: ["L502"], was.away.pk: [], was.dana.pk: []}
    assert may_do(was.dana, was.talk) == {"take_attendance"}
    assert may_do(was.dana, was.over) == set()  # as before, until six hours after the end
    assert may_do(was.dana, was.hack) == set()  # hackathons have no door


def test_whoever_mentors_a_team_has_the_mentors_job(moved, db):
    was = moved["mentors"]
    jobs = EventJob.objects.filter(event__in=[was.hack.pk, was.was_a_hackathon.pk])
    assert set(jobs.values_list("event_id", "person_id", "job", "is_active")) == {
        (was.hack.pk, was.asha.pk, "judge", True), (was.hack.pk, was.asha.pk, "mentor", True), (was.was_a_hackathon.pk, was.bala.pk, "mentor", False)}


def test_only_admins_stay_staff_and_everyone_in_the_faculty_group_is_faculty(moved, db):
    was, now = moved["groups"], {person.pk: person for person in Person.objects.all()}
    assert [now[person.pk].is_staff for person in (was.root, was.admin, was.coordinator)] == [True, True, False]
    assert now[was.lecturer.pk].is_faculty and not now[was.coordinator.pk].is_faculty


def test_every_event_gets_the_blocks_of_its_kind(moved, db):
    hack, talk = [Event.objects.get(pk=event.pk) for event in (moved["volunteers"].hack, moved["volunteers"].talk)]
    assert hack.kind.name == "Hackathon" and hack.has("rooms") and not hack.has("pass")
    assert talk.kind.name == "Event" and talk.has("pass") and not talk.has("teams")
