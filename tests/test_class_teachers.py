"""The Excel file for the teachers whose classes the students missed: who was here, class by class, and each time that they were."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from access.services import change_job, give_job
from attendance import services
from attendance.models import Presence
from home.exports import build_export, files_of
from ops.moments import in_words
from registrations.services import register
from teams.models import Room
from tests.excel import rows_of

pytestmark = pytest.mark.django_db
YESTERDAY = timezone.localtime().replace(hour=9, minute=0, second=0, microsecond=0) - timedelta(days=1)


@pytest.fixture
def coming(make_person):
    """The place of a new student: coming(event, "Asha", "2400000001", branch="CSE", year_of_study="3")."""
    return lambda event, name, kl_id="", **details: register(event=event, person=make_person(full_name=name, student_id=kl_id, **details))[0]


def in_the_file(event, person, sheet="Who was here") -> list[tuple]:
    return rows_of(build_export(event, "class-teachers", person)[1], sheet)


def test_a_hackathon_class_by_class(make_event, admin_user, coming):
    event = make_event(kind="hackathon", starts_at=YESTERDAY, ends_at=YESTERDAY + timedelta(hours=24))
    rooms = [Room.objects.create(event=event, name=name) for name in ("L502", "L503")]
    asha, ravi, meena, kiran, late = (coming(event, name, kl_id, branch=branch, year_of_study=year) for name, kl_id, branch, year in [
        ("Asha", "2400000002", "ECE", "3"), ("Ravi", "2500000001", " cse", "2"), ("Meena", "2400000001", "CSE", "3"), ("Kiran", "2300000001", "", ""),
        ("Too Late", "2300000009", "CSE", "4")])
    for name, at, here in [("Round 1", YESTERDAY, [(asha, 0), (ravi, 0), (meena, 1)]), ("Round 2", YESTERDAY + timedelta(hours=6), [(asha, 1), (kiran, 0)])]:
        lists = services.make_links(event, rooms, name, at, 30, by=admin_user)
        for place, room in here:
            services.note(lists[room], place, True, by=admin_user, how=Presence.How.LATE)
        services.note(lists[0], late, False, by=admin_user, how=Presence.How.LATE)
    heading, *rows = in_the_file(event, admin_user)
    assert heading == ("KL ID", "Name", "Branch", "Year", f"Round 1, {in_words(YESTERDAY)}", f"Round 2, {in_words(YESTERDAY + timedelta(hours=6))}")
    assert [(row[0], row[1], *row[4:]) for row in rows] == [
        ("2500000001", "Ravi", "✓", "–"), ("2400000001", "Meena", "✓", "–"), ("2400000002", "Asha", "✓", "✓"), ("2300000001", "Kiran", "–", "✓")]


def test_a_session_where_names_are_ticked_once(make_event, organiser, coming):
    event = make_event(kind="session")
    give_job(event, organiser, "organiser")
    asha, _ = coming(event, "Asha", "2400000001"), coming(event, "Ravi", "2400000002")
    assert "class-teachers" not in files_of(event)  # nobody came yet
    on = services.first_list(event)
    services.note(on, asha, True, by=organiser)
    assert "class-teachers" in files_of(event)
    assert in_the_file(event, organiser) == [("KL ID", "Name", f"The whole event, {in_words(event.starts_at)}"), ("2400000001", "Asha", "✓")]


def test_people_from_other_colleges_are_at_the_end(make_event, organiser, coming):
    event = make_event(kind="ideathon", kl_only=False)
    places = [coming(event, "Zoya", institution="Another College", branch="CSE"), coming(event, "Asha", "2400000001", branch="ECE", institution="KL University")]
    on = services.first_list(event)
    for place in places:
        services.note(on, place, True, by=organiser)
    heading, *rows = in_the_file(event, organiser)
    assert heading[:4] == ("KL ID", "Name", "Branch", "College")
    assert [row[:4] for row in rows] == [("2400000001", "Asha", "ECE", None), (None, "Zoya", "CSE", "Another College")]


def test_students_who_helped_have_a_sheet_of_their_own(make_event, organiser, make_person, coming):
    event = make_event(kind="hackathon")
    room = Room.objects.create(event=event, name="L502")
    [on] = services.make_links(event, [room], "Round 1", timezone.now(), 30, by=organiser)
    services.note(on, coming(event, "Asha", "2400000001"), True, by=organiser, how=Presence.How.LATE)
    helps = {name: give_job(event, make_person(full_name=name, **who), job)[0] for name, who, job in [
        ("Vol One", {"student_id": "2400000007", "branch": "CSE"}, "volunteer"), ("Org Two", {"student_id": "2400000006", "branch": "CSE"}, "organiser"),
        ("Left Again", {"student_id": "2400000005"}, "volunteer"), ("Prof. Rao", {"employee_id": "1201"}, "organiser"), ("Dr. Sen", {"employee_id": "1202"}, "judge")]}
    change_job(helps["Left Again"], is_active=False)
    note, heading, *rows = in_the_file(event, organiser, "Students who helped")
    assert note[0] == "Nobody ticks these students, so look whether all of them came."
    assert (heading, rows) == (("KL ID", "Name", "Branch", "Helped as"), [("2400000006", "Org Two", "CSE", "Organiser"), ("2400000007", "Vol One", "CSE", "Volunteer")])


def test_where_the_file_is_offered(make_event, admin_user, organiser, make_person, coming, page_of):
    session, hackathon = make_event(kind="session"), make_event(kind="hackathon")
    room = Room.objects.create(event=hackathon, name="L502")
    [in_the_room] = services.make_links(hackathon, [room], "Round 1", timezone.now(), 30, by=admin_user)
    for event, page, on in [(session, "who_came", services.first_list(session)), (hackathon, "classroom_lists", in_the_room)]:
        address, place = reverse("event_export", args=[event.slug, "class-teachers"]), coming(event, "Asha", f"240000000{event.pk % 10}")
        assert address not in page_of(admin_user, page, event.slug) and address not in page_of(admin_user, "event_home", event.slug)
        assert page_of(admin_user, "event_export", event.slug, "class-teachers") == 404
        services.note(on, place, True, by=admin_user, how=Presence.How.LATE if on.room_id else Presence.How.LIST)
        assert address in page_of(admin_user, page, event.slug) and address in page_of(admin_user, "event_home", event.slug)
        volunteer = make_person(full_name="Vol One")
        give_job(event, volunteer, "volunteer")
        assert page_of(volunteer, "event_export", event.slug, "class-teachers") == 403
