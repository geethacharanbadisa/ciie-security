from datetime import timedelta
from decimal import Decimal
from io import BytesIO

import pytest
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from access.services import change_job, give_job
from attendance.services import make_links, note
from hackathon.models import Attendance
from judging.allocation import share_out
from judging.models import Assignment, Criterion, Round, Score
from judging.planner import Wishes, make_plan
from judging.selectors import groups_in
from people.models import Person
from registrations.services import register
from teams.models import Room, Team, TeamMember, parse_room_code
from tests.excel import rows_of, xlsx
from tests.reading import words


def text_of_xlsx(content):
    wb = load_workbook(BytesIO(content))
    return " ".join(str(c) for ws in wb.worksheets for row in ws.iter_rows(values_only=True) for c in row if c is not None)


@pytest.fixture
def hack(make_event, make_person):
    """8 teams, 4 faculty, one open round with a rubric."""
    event = make_event(title="Floor Hack", kind="hackathon")
    now = timezone.now()
    r1 = Round.objects.create(event=event, name="Round 1", position=1, opens_at=now - timedelta(hours=1), closes_at=now + timedelta(hours=3))
    Criterion.objects.create(round=r1, label="Idea", max_marks=10)
    for i in range(1, 9):
        team = Team.objects.create(event=event, name=f"T{i}")
        reg, _ = register(event=event, person=make_person(full_name=f"Member {i}", email=f"m{i}@example.com"))
        TeamMember.objects.create(team=team, registration=reg)
    faculty = []
    for name in "ABCD":
        person = Person.objects.create_user(email=f"{name.lower()}@kluniversity.in", full_name=f"Dr. {name}")
        faculty.append(give_job(event, person, "judge")[0])
    return {"event": event, "round": r1, "faculty": faculty}


def test_room_numbers_give_block_and_floor(hack):
    assert parse_room_code("L502") == ("L", "5", "02")
    assert parse_room_code("R206") == ("R", "2", "06")
    assert parse_room_code("L1002") == ("L", "10", "02")
    assert parse_room_code(" l 502 ") == ("L", "5", "02")
    for bad in ("L12", "502", "Main hall", "L5O2", ""):
        assert parse_room_code(bad) is None, bad
    room = Room.objects.create(event=hack["event"], name=" l1002 ")
    assert (room.name, room.block, room.floor, str(room)) == ("L1002", "L", "10", "L1002")
    assert parse_room_code("s-101") == ("S", "1", "01")
    assert parse_room_code("Main hall") is None
    odd = Room.objects.create(event=hack["event"], name="Main hall")
    assert odd.code_unread and not odd.block
    odd.block, odd.floor = "M", "0"
    odd.save()
    assert not odd.code_unread
    room = Room.objects.create(event=hack["event"], name="R206")
    assert (room.block, room.floor) == ("R", "2")


def test_random_allocation_is_even_and_avoids_mentors(hack):
    event, round1, faculty = hack["event"], hack["round"], hack["faculty"]
    t1 = Team.objects.get(event=event, name="T1")
    t1.mentor = faculty[0].person
    t1.save()
    assert share_out([round1], 1, in_groups=True).given == 8
    loads = sorted(Assignment.objects.filter(round=round1, faculty=f).count() for f in faculty)
    assert loads == [2, 2, 2, 2]
    assert not Assignment.objects.filter(round=round1, team=t1, faculty=faculty[0]).exists()
    assert share_out([round1], 1, in_groups=True).given == 0  # every team has someone


def test_two_judges_per_team_form_panels(hack):
    share_out([hack["round"]], 2, in_groups=True)
    groups = groups_in(hack["round"])
    assert [group.size for group in groups] == [4, 4] and all(len(group.judges) == 2 for group in groups)


@pytest.fixture
def judged(hack, admin_user):
    """Rooms and judges given out, one submitted mark with a distinctive value and remark, and a volunteer."""
    event, round1 = hack["event"], hack["round"]
    Room.objects.create(event=event, name="R206", capacity=4)
    Room.objects.create(event=event, name="R207", capacity=4)
    make_plan(event, Wishes(per_team=1)).carry_out(by=admin_user)
    a = Assignment.objects.filter(round=round1).first()
    Score.objects.create(assignment=a, criterion=round1.criteria.get(), marks=Decimal("7.75"))
    a.remarks = "Secret remark"
    a.submitted_at = timezone.now()
    a.save()
    person = Person.objects.create_user(email="vol@example.com", full_name="Vol Unteer")
    volunteer, _ = give_job(event, person, "volunteer")
    volunteer.rooms.set(Room.objects.filter(event=event))  # volunteers see and mark only their rooms
    return {**hack, "assignment": a, "volunteer": volunteer}


def test_volunteers_never_see_marks(client, judged):
    event, v = judged["event"], judged["volunteer"]
    client.force_login(v.person)
    floors = client.get(reverse("hackathon_floors", args=[event.slug]))
    assert floors.status_code == 200
    body = floors.content.decode()
    assert "Marks missing from " in body and "Marks are in" in body  # whose marks are in, and never which
    assert "7.75" not in body and "Secret remark" not in body
    for url in (reverse("hackathon_floors_export", args=[event.slug]), reverse("hackathon_attendance_export", args=[event.slug])):
        response = client.get(url)
        assert response.status_code == 200
        text = text_of_xlsx(response.content)
        assert "7.75" not in text and "Secret remark" not in text
    for url in (reverse("event_marks", args=[event.slug]), reverse("event_home", args=[event.slug]),
                reverse("event_export", args=[event.slug, "marks"]), reverse("event_export", args=[event.slug, "teams"]),
                reverse("event_marks_change", args=[event.slug, judged["assignment"].pk])):
        assert client.get(url).status_code == 403, url
    print_page = client.get(reverse("hackathon_floors", args=[event.slug]) + "?print=1").content.decode()
    assert "7.75" not in print_page and "Secret remark" not in print_page


def test_volunteer_switches_and_other_hackathons(client, judged, make_event):
    event, v = judged["event"], judged["volunteer"]
    client.force_login(v.person)
    mark = reverse("hackathon_attendance_mark", args=[event.slug])
    faculty = judged["faculty"][0]
    client.post(mark, {"round": judged["round"].pk, "faculty": faculty.pk, "present": "1"})
    live = Attendance.objects.get(faculty=faculty, undone_at__isnull=True)
    assert live.present and live.marked_by == v.person
    client.post(reverse("hackathon_attendance_undo", args=[event.slug, live.pk]), {"reason": ""})
    assert Attendance.objects.filter(faculty=faculty, undone_at__isnull=True).exists()  # a reason is required
    client.post(reverse("hackathon_attendance_undo", args=[event.slug, live.pk]), {"reason": "Wrong person"})
    assert not Attendance.objects.filter(faculty=faculty, undone_at__isnull=True).exists()

    change_job(v, switches={"take_attendance": False, "judge_attendance": False})
    assert client.post(mark, {"round": judged["round"].pk, "faculty": faculty.pk, "present": "1"}).status_code == 403
    change_job(v, switches={"see_progress": False})
    assert b"missing" not in client.get(reverse("hackathon_floors", args=[event.slug])).content
    change_job(v, switches={"see_floors": False})
    assert client.get(reverse("hackathon_floors", args=[event.slug])).status_code == 403
    assert client.get(reverse("hackathon_floors_export", args=[event.slug])).status_code == 403
    other = make_event(kind="hackathon")
    change_job(v, switches={"see_floors": True})
    assert client.get(reverse("hackathon_floors", args=[other.slug])).status_code == 403
    assert b"Floor Hack" in client.get(reverse("my_events")).content


def test_after_a_mark_the_page_is_the_same_but_never_another_website(client, judged):
    event = judged["event"]
    client.force_login(judged["volunteer"].person)
    mark = {"round": judged["round"].pk, "faculty": judged["faculty"][0].pk, "present": "1"}
    theirs = reverse("hackathon_volunteer_today", args=[event.slug])
    url = reverse("hackathon_attendance_mark", args=[event.slug])
    assert client.post(url, {**mark, "next": theirs})["Location"] == theirs
    rooms = f"{reverse('hackathon_floors', args=[event.slug])}?round={judged['round'].pk}"
    assert client.post(url, {**mark, "next": "https://example.com/"})["Location"] == rooms


def test_an_organisers_attendance_and_floor_switches(client, judged, organiser):
    event = judged["event"]
    row, _ = give_job(event, organiser, "organiser")
    client.force_login(organiser)
    assert client.get(reverse("hackathon_floors", args=[event.slug])).status_code == 200
    change_job(row, switches={"take_attendance": False, "see_floors": False})
    assert client.get(reverse("hackathon_floors", args=[event.slug])).status_code == 403
    faculty = judged["faculty"][0]
    response = client.post(reverse("hackathon_attendance_mark", args=[event.slug]), {"round": judged["round"].pk, "faculty": faculty.pk, "present": "1"})
    assert response.status_code == 403


def test_by_floor_says_how_attendance_was_taken_last(client, judged, admin_user):
    """On the page, on paper and in Excel, for each team."""
    event = judged["event"]
    team = Team.objects.filter(event=event, room__isnull=False).select_related("room").first()
    mate, _ = register(event=event, person=Person.objects.create_user(email="mate@example.com", full_name="Mate"))
    TeamMember.objects.create(team=team, registration=mate)
    first = team.members.exclude(registration=mate).get().registration
    client.force_login(admin_user)
    floors, excel = reverse("hackathon_floors", args=[event.slug]), reverse("hackathon_floors_export", args=[event.slug])

    def in_excel():
        header, *rows = rows_of(client.get(excel).content)
        return next(row for row in rows if row[header.index("Team")] == team.name)[header.index("Attendance (last taken)")]

    assert in_excel() == "Not taken"
    earlier = timezone.now() - timedelta(hours=2)
    for name, opens_at, here in (("Morning check", earlier, [first, mate]), ("After lunch", earlier + timedelta(hours=1), [first])):
        [on] = make_links(event, [team.room], name, opens_at, 60, by=admin_user)
        for registration in (first, mate):
            note(on, registration, registration in here, by=admin_user, how="link")
    assert in_excel() == "After lunch: 1 of 2"
    assert "After lunch: 1 of 2 here" in words(client.get(floors).content.decode())
    assert "After lunch: 1 of 2" in words(client.get(f"{floors}?print=1").content.decode())


def test_the_files_of_new_logins(client, judged, admin_user):
    client.force_login(admin_user)

    def names(who) -> list[str]:
        file = client.post(reverse("event_login_details", args=[judged["event"].slug, who]), {"file": "new"}).content
        return [row[0] for row in rows_of(file, "Logins")[1:]]

    assert names("people") == ["Vol Unteer"] and names("faculty") == ["Dr. A", "Dr. B", "Dr. C", "Dr. D"]


def _wizard(client, slug, kind, file):
    response = client.post(reverse("upload_file", args=[slug, kind]), {"file": file})
    return client.post(response["Location"], {"action": "import"}, follow=True)


def test_rooms_volunteers_and_member_allocations_import(client, hack, admin_user):
    event, round1 = hack["event"], hack["round"]
    client.force_login(admin_user)
    page = _wizard(client, event.slug, "rooms", xlsx([["Room", "Max teams", "Notes"], ["r 206", 4, "Projector"], ["Main hall", 10, ""], ["R207", "many", ""]]))
    assert b"1 room added" in page.content
    r206 = Room.objects.get(event=event, name="R206")
    assert (r206.capacity, r206.block, r206.floor) == (4, "R", "2")
    assert not Room.objects.filter(event=event, name__icontains="hall").exists()
    _wizard(client, event.slug, "people", xlsx([["Name", "Role", "KL ID", "Rooms", "See marking progress"], ["Vee", "Volunteer", "2300000801", "R206", "No"]]))
    vee = event.jobs.volunteers().get(person__student_id="2300000801")
    assert vee.rooms.get() == r206 and "take_attendance" in vee.parts and "see_progress" not in vee.parts
    _wizard(client, event.slug, "allocations", xlsx([["Round", "Faculty email", "Member email"], ["Round 1", "a@kluniversity.in", "m3@example.com"]]))
    assert Assignment.objects.get(round=round1).team.name == "T3"


def test_exports_have_block_floor_and_room(client, judged, admin_user):
    from home.exports import build_export

    event = judged["event"]
    rows = rows_of(build_export(event, "allocations", admin_user)[1], "Allocations")
    assert rows[0][:4] == ("Round", "Block", "Floor", "Room") and rows[1][1] == "R" and rows[1][2] == "2"


def test_room_form_asks_only_number_and_capacity(client, hack, admin_user):
    event = hack["event"]
    client.force_login(admin_user)
    rooms = reverse("event_rooms", args=[event.slug])
    form = client.get(rooms).content.decode()
    assert 'name="name"' in form and 'name="capacity"' in form
    for hidden in ("block", "floor", "building"):
        assert f'name="{hidden}"' not in form
    bad = client.post(rooms, {"name": "Main hall", "capacity": 3})
    assert b"Use a room number like L502" in bad.content
    client.post(rooms, {"name": "l502", "capacity": 3})
    room = Room.objects.get(event=event, name="L502")
    assert (room.block, room.floor, room.capacity) == ("L", "5", 3)
    dupe = client.post(rooms, {"name": "L 502", "capacity": 2})
    assert b"There is already a room L502" in dupe.content
    # Students see just the room number.
    team = Team.objects.filter(event=event).first()
    team.room = room
    team.save()
    student = team.members.first().registration.person
    client.force_login(student)
    page = client.get(reverse("own_team", args=[event.slug])).content.decode()
    assert "<dd>L502</dd>" in page and "Block L" not in page and "Floor 5" not in page
