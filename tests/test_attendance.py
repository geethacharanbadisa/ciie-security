"""Attendance in classrooms: an admin opens it for some minutes, volunteers tick who is there, admins add whoever came late and
correct it, volunteers ask them to; the Excel file, and logins for volunteers without an email. The lists of a whole event are in
test_who_came.py. All names and IDs are made up."""

import re
from datetime import timedelta

import pytest
from django.contrib.messages import get_messages
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from access.services import change_job, give_job
from attendance import services
from attendance.models import AttendanceList, ChangeRequest, Presence
from attendance.selectors import classrooms, noted_about, times_in_rooms, usual_name
from home.clearing import remove_everyone
from home.exports import build_export
from judging.models import Round
from people.models import Person
from registrations.models import Registration
from registrations.services import register
from reports.selectors import numbers_of
from teams.models import Room, Team, TeamMember
from tests.excel import rows_of
from tests.reading import main_words, words

PASSWORD = "Quiet-Harbour-Lamp-71"
How = Presence.How


@pytest.fixture
def hack(make_event):
    """L502 with team 1 (two students) and team 2 (one), L503 with team 3 (one); a volunteer for each room."""
    event = make_event(title="Attendance Hack", kind="hackathon")
    l502, l503 = Room.objects.create(event=event, name="L502"), Room.objects.create(event=event, name="L503")
    regs = {}
    for number, room, names in (("1", l502, ["Asha Example", "Bala Example"]), ("2", l502, ["Chitra Example"]),
                                ("3", l503, ["Dev Example"])):
        team = Team.objects.create(event=event, name=f"Team {number}", number=number, room=room)
        for name in names:
            sid = f"25000900{len(regs) + 1:02d}"
            person = Person.objects.create_user(email=f"{sid}@kluniversity.in", full_name=name, student_id=sid)
            reg, _ = register(event=event, person=person)
            TeamMember.objects.create(team=team, registration=reg)
            regs[name.split()[0]] = reg
    vols = {}
    for name, room in (("Vol 502", l502), ("Vol 503", l503)):
        row, _ = give_job(event, Person.objects.create_user(email=f"{name.replace(' ', '').lower()}@example.com", full_name=name), "volunteer")
        row.rooms.set([room])
        vols[room.name] = row
    return {"event": event, "rooms": (l502, l503), "regs": regs, "vols": vols}


def said(response) -> str:
    return " ".join(str(m) for m in get_messages(response.wsgi_request))


def make(hack, admin, room, minutes=60, opens=None) -> AttendanceList:
    return services.make_links(hack["event"], [room], "Morning check", opens or timezone.now(), minutes, by=admin)[0]


def expire(on) -> None:
    now = timezone.now()
    AttendanceList.objects.filter(pk=on.pk).update(opens_at=now - timedelta(hours=1), closes_at=now - timedelta(minutes=1))
    on.refresh_from_db()


class Page:
    """The page of a classroom as somebody has it open: what it showed them, and the ticks on it."""

    def __init__(self, client, on):
        self.client, self.url = client, on.get_absolute_url()
        html = client.get(self.url).content.decode()
        self.shown, self.before = (re.search(rf'name="{name}" value="([^"]*)"', html)[1] for name in ("shown", "before"))
        self.ticked = {int(pk) for pk in self.before.split(",") if pk}

    def save(self, *, tick=(), untick=()):
        self.ticked = (self.ticked | {place.pk for place in tick}) - {place.pk for place in untick}
        return self.client.post(self.url, {"action": "take", "shown": self.shown, "before": self.before, "here": sorted(self.ticked)})


def ask(client, on, place, kind="late", want="1", note=""):
    return client.post(reverse("attendance_ask", args=[on.token]), {"registration": place.pk, "kind": kind, "want_here": want, "note": note})


def here_on(on) -> set[str]:
    return set(on.presences.filter(is_here=True).values_list("registration__person__full_name", flat=True))


def test_an_admin_opens_the_attendance_in_every_room_with_teams(client, hack, admin_user):
    """One button, and the page says which rooms aren't done yet and who looks after them."""
    event, regs = hack["event"], hack["regs"]
    Room.objects.create(event=event, name="L601")  # nobody is in there
    client.force_login(admin_user)
    url = reverse("classroom_lists", args=[event.slug])
    page = client.get(url)
    form = page.context["form"]
    assert "It opens at once in all 2 rooms with teams." in main_words(page) and "Nobody looks after" not in main_words(page)
    assert set(form.fields["rooms"].initial) == {room.pk for room in hack["rooms"]} and form.fields["minutes"].initial == 60
    refused = client.post(url, {"name": "Morning", "minutes": "0", "opens_at": ""})
    assert set(refused.context["form"].errors) == {"rooms", "minutes"} and not AttendanceList.objects.exists()
    said_so = said(client.post(url, {"name": "Morning", "rooms": [room.pk for room in hack["rooms"]], "minutes": "45", "opens_at": ""}))
    assert "Morning is open in 2 rooms until" in said_so
    lists = {on.room.name: on for on in AttendanceList.objects.filter(event=event)}
    assert set(lists) == {"L502", "L503"} and len({on.token for on in lists.values()}) == 2
    assert all(on.is_open() and (on.closes_at - on.opens_at) == timedelta(minutes=45) for on in lists.values())
    now = main_words(client.get(url))
    assert "0 of 2 rooms are done 0 of 4 people are here so far. Not done yet L502 Vol 502 L503 Vol 503" in now
    client.force_login(hack["vols"]["L502"].person)
    Page(client, lists["L502"]).save(tick=[regs["Asha"], regs["Bala"]])
    client.force_login(admin_user)
    assert "1 of 2 rooms are done 2 of 4 people are here so far. Not done yet L503 Vol 503" in main_words(client.get(url))
    # The event's page says it too, also to organisers, who can't open the attendance themselves.
    assert "Morning: 1 of 2 rooms are done, and 2 people are here so far." in main_words(client.get(reverse("event_home", args=[event.slug])))


def test_a_room_that_nobody_looks_after_shows_before_the_attendance_opens(client, hack, admin_user):
    hack["vols"]["L503"].rooms.clear()
    change_job(hack["vols"]["L502"], switches={"take_attendance": False})
    client.force_login(admin_user)
    url = reverse("classroom_lists", args=[hack["event"].slug])
    assert "Nobody looks after L502 and L503 yet. Add volunteers" in main_words(client.get(url))
    make(hack, admin_user, hack["rooms"][0])
    assert "Not done yet L502 nobody looks after it" in main_words(client.get(url))


def test_nothing_opens_while_no_team_has_a_room(client, hack, admin_user):
    hack["event"].teams.update(room=None)
    client.force_login(admin_user)
    page = client.get(reverse("classroom_lists", args=[hack["event"].slug]))
    assert "First the rooms" in main_words(page) and "Open it" not in main_words(page)


@pytest.mark.parametrize("clock, name", [((9, 15), "Morning"), ((13, 0), "Afternoon"), ((18, 0), "Evening"), ((2, 0), "Night")])
def test_the_attendance_has_a_name_that_fits_the_time_of_the_day(hack, admin_user, monkeypatch, clock, name):
    """Not the same one twice on a day, because lists with the same name count as one time. With a round on, it is the round."""
    now = timezone.localtime().replace(hour=clock[0], minute=clock[1], second=0, microsecond=0) + timedelta(days=1)
    monkeypatch.setattr(timezone, "now", lambda: now)
    event = hack["event"]
    assert usual_name(event) == name
    for expected in (f"{name} 2", f"{name} 3"):
        services.make_links(event, hack["rooms"], usual_name(event), now, 10, by=admin_user)
        assert usual_name(event) == expected
    Round.objects.create(event=event, name="Round 1", position=1, opens_at=now + timedelta(minutes=50), closes_at=now + timedelta(hours=3))
    assert usual_name(event) == "Round 1"


def test_lists_of_one_name_and_day_are_one_time(hack, admin_user):
    """Whoever opens it for one more room later gets that room into the same time."""
    event, (l502, l503) = hack["event"], hack["rooms"]
    noon = timezone.localtime().replace(hour=12, minute=0, second=0, microsecond=0)
    for room, name, at in ((l503, "Morning", noon), (l502, "Morning", noon + timedelta(minutes=5)), (l502, "Evening", noon + timedelta(hours=6)),
                           (l502, "Morning", noon + timedelta(days=1))):
        services.make_links(event, [room], name, at, 30, by=admin_user)
    times = times_in_rooms(event)
    assert [(time.name, [row.list.room.name for row in time.rooms]) for time in times] == [
        ("Morning", ["L502"]), ("Evening", ["L502"]), ("Morning", ["L502", "L503"])]
    assert (times[2].opens_at, times[2].closes_at) == (noon, noon + timedelta(minutes=35))


def test_a_taker_sees_and_marks_only_their_classroom(client, hack, admin_user):
    l502, l503 = hack["rooms"]
    on, other = make(hack, admin_user, l502), make(hack, admin_user, l503)
    url = reverse("attendance_take", args=[on.token])
    assert client.get(url)["Location"].startswith(reverse("signin"))  # sign in first
    vol, regs = hack["vols"]["L502"].person, hack["regs"]
    client.force_login(vol)
    page = client.get(url).content.decode()
    assert "Asha Example" in page and "Chitra Example" in page and "Dev Example" not in page
    assert client.get(reverse("attendance_take", args=[other.token])).status_code == 403
    assert "Saved: 2 of 3 are here" in said(Page(client, on).save(tick=[regs["Asha"], regs["Chitra"]]))
    marks = {mark.registration_id: mark for mark in on.presences.all()}
    assert marks[regs["Asha"].pk].is_here and not marks[regs["Bala"].pk].is_here and marks[regs["Chitra"].pk].is_here
    assert all(mark.by == vol and mark.at and mark.how == How.LINK for mark in marks.values())
    assert marks[regs["Asha"].pk].team.number == "1"
    # Saving again changes the marks; nobody is counted twice.
    Page(client, on).save(tick=[regs["Bala"]], untick=[regs["Asha"], regs["Chitra"]])
    assert on.presences.count() == 3 and here_on(on) == {"Bala Example"}
    with pytest.raises(IntegrityError), transaction.atomic():
        Presence.objects.create(list=on, registration=regs["Bala"], is_here=True, how=How.LINK, by=vol)
    # The volunteer's own pages lead to the attendance of their room only, and say how it stands.
    mine = client.get(reverse("my_events"))
    assert url in mine.content.decode() and "1 of 3 are here" in main_words(mine)
    floors = client.get(reverse("hackathon_volunteer_today", args=[hack["event"].slug])).content.decode()
    assert url in floors and reverse("attendance_take", args=[other.token]) not in floors


def test_a_student_of_another_classroom_cant_be_slipped_in(client, hack, admin_user):
    """And the ticks of the others are saved all the same."""
    on, regs = make(hack, admin_user, hack["rooms"][0]), hack["regs"]
    client.force_login(hack["vols"]["L502"].person)
    answer = Page(client, on).save(tick=[regs["Asha"], regs["Dev"]])
    assert "1 of the people you ticked is not in this room any more, so nothing was saved about them." in said(answer)
    assert here_on(on) == {"Asha Example"} and not regs["Dev"].presences.exists()


def test_two_takers_in_one_classroom_dont_undo_each_other(client, hack, admin_user, make_person):
    on, regs = make(hack, admin_user, hack["rooms"][0]), hack["regs"]
    another, _ = give_job(hack["event"], make_person(full_name="Another Taker"), "volunteer")
    client.force_login(another.person)
    old_page = Page(client, on)  # opened before the first one saved
    client.force_login(hack["vols"]["L502"].person)
    Page(client, on).save(tick=[regs["Asha"], regs["Bala"]])
    client.force_login(another.person)
    assert "Saved: 3 of 3 are here" in said(old_page.save(tick=[regs["Chitra"]]))
    assert here_on(on) == {"Asha Example", "Bala Example", "Chitra Example"}
    assert on.presences.get(registration=regs["Asha"]).by == hack["vols"]["L502"].person
    # Taking a tick away is a change too, and is kept.
    Page(client, on).save(untick=[regs["Asha"]])
    assert here_on(on) == {"Bala Example", "Chitra Example"}


def test_whoever_comes_into_the_classroom_later_isnt_absent(client, hack, admin_user):
    """A team moves in while the page is open: nobody has looked for them yet."""
    (l502, _), regs = hack["rooms"], hack["regs"]
    on = make(hack, admin_user, l502)
    client.force_login(hack["vols"]["L502"].person)
    page = Page(client, on)
    Team.objects.filter(number="3").update(room=l502)
    answer = page.save(tick=[regs["Asha"]])
    assert "New in this room since you opened the page, and not looked for yet: Dev Example." in said(answer)
    assert not regs["Dev"].presences.exists() and on.presences.count() == 3
    Page(client, on).save(tick=[regs["Dev"]])
    assert regs["Dev"].presences.get().is_here


def test_a_team_that_moves_on_stays_on_the_lists_it_was_on(client, hack, admin_user):
    """What was noted in the morning doesn't change when the classrooms do."""
    (l502, l503), regs = hack["rooms"], hack["regs"]
    on = make(hack, admin_user, l502)
    client.force_login(hack["vols"]["L502"].person)
    Page(client, on).save(tick=[regs["Asha"], regs["Bala"], regs["Chitra"]])
    expire(on)
    Team.objects.filter(number="1").update(room=l503)
    Team.objects.filter(number="3").update(room=l502)
    [row] = classrooms(hack["event"])
    assert (row.here, row.total) == (3, 3)
    header, line = rows_of(build_export(hack["event"], "attendance", admin_user)[1], "By session")
    assert dict(zip(header, line))["Present"] == 3
    client.force_login(admin_user)
    page = client.get(reverse("classroom_list", args=[hack["event"].slug, on.pk])).content.decode()
    before, later = page.split('data-testid="came-later"')
    assert "Asha Example" in before and "Dev Example" not in before and "Dev Example" in later
    # Someone who was here after all: an admin can say so.
    client.post(reverse("classroom_list", args=[hack["event"].slug, on.pk]), {"action": "present", "registration": regs["Dev"].pk})
    assert regs["Dev"].presences.get().how == How.LATE


def test_when_the_time_is_up_the_attendance_is_final(client, hack, admin_user):
    l502, regs = hack["rooms"][0], hack["regs"]
    on = make(hack, admin_user, l502)
    client.force_login(hack["vols"]["L502"].person)
    page = Page(client, on)
    expire(on)
    html = client.get(on.get_absolute_url()).content.decode()
    assert "so this is final" in html and "<fieldset disabled>" in html and ">Save<" not in html
    assert "The time is up, so nothing was saved." in said(page.save(tick=[regs["Asha"]])) and not Presence.objects.exists()
    later = make(hack, admin_user, l502, opens=timezone.now() + timedelta(hours=1))
    assert "isn't open yet" in said(Page(client, later).save(tick=[regs["Asha"]]))
    # Only admins add whoever came late.
    detail = reverse("classroom_list", args=[hack["event"].slug, on.pk])
    assert client.post(detail, {"action": "present", "registration": regs["Asha"].pk}).status_code == 403
    client.force_login(admin_user)
    client.post(detail, {"action": "present", "registration": regs["Asha"].pk})
    mark = on.presences.get(registration=regs["Asha"])
    assert mark.is_here and mark.how == How.LATE and mark.by == admin_user
    client.post(detail, {"action": "absent", "registration": regs["Asha"].pk})
    mark.refresh_from_db()
    assert not mark.is_here and mark.how == How.CORRECTION
    response = client.post(detail, {"action": "present", "registration": regs["Dev"].pk})
    assert "Dev Example is not in L502." in said(response)
    # While no volunteer has saved it, everyone in the room is still on the list.
    assert [row.total for row in classrooms(hack["event"]) if row.list == on] == [3]


def test_an_admin_can_end_it_early_in_one_room(client, hack, admin_user):
    on, other = (make(hack, admin_user, room) for room in hack["rooms"])
    client.force_login(admin_user)
    page = reverse("classroom_list", args=[hack["event"].slug, on.pk])
    assert "End it now" in main_words(client.get(page)) and on.get_absolute_url() in client.get(page).content.decode()
    client.post(page, {"action": "end"})
    on.refresh_from_db()
    other.refresh_from_db()
    assert on.is_final() and other.is_open() and "End it now" not in main_words(client.get(page))


def test_an_admin_ends_it_in_all_rooms_at_once(client, hack, admin_user, organiser):
    """What was planned for later doesn't open at all, and leaves nothing behind."""
    event, regs = hack["event"], hack["regs"]
    now, later = [make(hack, admin_user, room) for room in hack["rooms"]], make(hack, admin_user, hack["rooms"][0], opens=timezone.now() + timedelta(days=1))
    client.force_login(hack["vols"]["L502"].person)
    Page(client, now[0]).save(tick=[regs["Asha"]])
    url, end = reverse("classroom_lists", args=[event.slug]), reverse("classroom_lists_end", args=[event.slug])
    give_job(event, organiser, "organiser")
    client.force_login(organiser)
    assert client.post(end, {"list": [on.pk for on in now]}).status_code == 403
    client.force_login(admin_user)
    assert client.get(url).content.decode().count('data-testid="end-now"') == 2
    assert "It is final now." in said(client.post(end, {"list": [on.pk for on in now]}))
    assert all(on.is_final() for on in AttendanceList.objects.filter(pk__in=[on.pk for on in now]))
    page = client.get(url)
    assert "Earlier Morning check" in main_words(page) and "1 room not done 1 of 4 L502 1 of 3 L503 not done" in main_words(page)
    assert "It doesn't open any more." in said(client.post(end, {"list": [later.pk]}))
    assert not AttendanceList.objects.filter(pk=later.pk).exists() and 'data-testid="end-now"' not in client.get(url).content.decode()
    # Of another event, nothing ends from here.
    assert AttendanceList.objects.count() == 2


def test_an_admin_ticks_one_name_and_sees_it_change(client, hack, admin_user):
    """The room isn't done by that: nobody has looked for the others."""
    on, regs = make(hack, admin_user, hack["rooms"][0]), hack["regs"]
    client.force_login(admin_user)
    url = reverse("classroom_list", args=[hack["event"].slug, on.pk])
    row = lambda: words(re.search(rf'<li id="place-{regs["Asha"].pk}">.*?</li>', client.get(url).content.decode(), re.S)[0])  # noqa: E731
    assert row() == "Asha Example 2500090001"
    client.post(url, {"action": "present", "registration": regs["Asha"].pk})
    assert "1 of 3 are here Team 1 1 of 2" in main_words(client.get(url)) and admin_user.display_name in row()
    assert not classrooms(hack["event"])[0].is_taken
    # A tap changes only that name on the page, without loading all of it again.
    answer = client.post(url, {"action": "absent", "registration": regs["Asha"].pk}, headers={"HX-Request": "true"})
    assert answer.status_code == 200 and "Asha Example 2500090001 · Not here" in main_words(answer) and "Not here" in row()
    expire(on)
    client.post(url, {"action": "present", "registration": regs["Asha"].pk})
    assert "Came late" in row()


def test_correction_requests(client, hack, admin_user):
    regs, vol, event = hack["regs"], hack["vols"]["L502"].person, hack["event"]
    on = make(hack, admin_user, hack["rooms"][0])
    client.force_login(vol)
    Page(client, on).save(tick=[regs["Asha"]])
    expire(on)
    assert "Sent. An admin looks at it: Bala Example." in said(ask(client, on, regs["Bala"], note="Came at 10:20"))
    assert "An admin was asked about Bala Example already" in main_words(ask(client, on, regs["Bala"]))
    assert ask(client, on, regs["Dev"]).context["form"].errors.keys() == {"registration"}  # not in this room
    ask(client, on, regs["Chitra"], kind="details", note="Name spelt wrong")
    late, details = (ChangeRequest.objects.get(registration=regs[name]) for name in ("Bala", "Chitra"))
    assert late.status == "pending" and late.requested_by == vol
    # Volunteers can't answer themselves.
    decide = lambda request, decision, note="": client.post(  # noqa: E731
        reverse("classroom_request", args=[event.slug, request.pk]), {"decision": decision, "note": note})
    assert decide(late, "approve").status_code == 403
    client.force_login(admin_user)
    page = client.get(reverse("classroom_lists", args=[event.slug])).content.decode()
    assert 'data-testid="pending-requests"' in page and "Came at 10:20" in page
    decide(late, "approve", "OK")
    decide(details, "reject")
    late.refresh_from_db()
    details.refresh_from_db()
    assert late.status == "approved" and late.decided_by == admin_user and details.status == "rejected"
    bala = on.presences.get(registration=regs["Bala"])
    assert bala.is_here and bala.how == How.LATE
    assert on.presences.get(registration=regs["Chitra"]).is_here is False  # details: no change
    assert "Somebody has answered this already." in said(decide(late, "reject"))
    client.force_login(vol)
    assert "What you asked an admin Bala Example Approved Missed: the student arrived late. “OK”" in main_words(client.get(on.get_absolute_url()))


def test_excel_report_session_student_and_classroom_wise(client, hack, admin_user):
    (l502, l503), regs, event = hack["rooms"], hack["regs"], hack["event"]
    for room, here in ((l502, ["Asha", "Bala"]), (l503, [])):
        on = make(hack, admin_user, room)
        client.force_login(hack["vols"][room.name].person)
        Page(client, on).save(tick=[regs[name] for name in here])
    client.force_login(admin_user)
    response = client.get(reverse("event_export", args=[event.slug, "attendance"]))
    assert response.status_code == 200
    header, *lines = rows_of(response.content, "By session")
    assert next(line for line in lines if line[1] == "L502")[5:9] == (3, 2, 1, 0)
    header, *lines = rows_of(response.content, "By student")
    students = {line[0]: dict(zip(header, line)) for line in lines}
    asha, dev = students["Asha Example"], students["Dev Example"]
    assert (asha["KL ID"], asha["Team no"], asha["Present %"]) == ("2500090001", "1", 100)
    assert asha["Morning check · L502"] == "Present" and asha["Morning check · L503"] in ("", None)
    assert dev["Morning check · L503"] == "Absent"
    assert any(line[0] == "L502" and line[3:7] == (3, 2, 1, 0) for line in rows_of(response.content, "By classroom"))
    marks = rows_of(response.content, "Every mark")
    assert len(marks) == 1 + 4 and all(line[8] in ("Vol 502", "Vol 503") for line in marks[1:])
    assert rows_of(response.content, "Requests")[0][0] == "Session"
    # Volunteers can't download it.
    client.force_login(hack["vols"]["L502"].person)
    assert client.get(reverse("event_export", args=[event.slug, "attendance"])).status_code == 403


def test_who_came_to_an_event_with_classrooms_counts_like_everywhere(client, hack, admin_user):
    """In the report, on My events, and when somebody wants to leave."""
    regs, event = hack["regs"], hack["event"]
    noon = timezone.localtime().replace(hour=12, minute=0, second=0, microsecond=0) - timedelta(days=1)  # both on one day, also when it is 1 AM now
    for hours, here in ((3, ["Asha", "Bala"]), (1, ["Asha"])):
        on = services.make_links(event, [hack["rooms"][0]], f"{hours} hours before noon", noon - timedelta(hours=hours), 30, by=admin_user)[0]
        for name in ("Asha", "Bala", "Chitra"):
            services.note(on, regs[name], name in here, by=admin_user, how=How.LINK)
    numbers = numbers_of(event)
    assert (numbers.came, numbers.each_time) == (2, [("3 hours before noon", 2), ("1 hours before noon", 1)])
    assert [str(presence) for presence in noted_about(regs["Bala"])] == [
        "Bala Example: here (3 hours before noon · L502)", "Bala Example: not here (1 hours before noon · L502)"]
    type(event).objects.filter(pk=event.pk).update(starts_at=timezone.now() - timedelta(days=1), ends_at=timezone.now() - timedelta(minutes=1))
    client.force_login(regs["Bala"].person)
    assert "Attended" in client.get(reverse("my_events")).content.decode()
    client.force_login(regs["Chitra"].person)
    assert "Attended" not in client.get(reverse("my_events")).content.decode()


def test_a_classroom_goes_with_its_links_unless_attendance_was_taken_there(client, hack, admin_user):
    (l502, l503), regs, event = hack["rooms"], hack["regs"], hack["event"]
    for room in (l502, l503):
        make(hack, admin_user, room)
    services.note(AttendanceList.objects.get(room=l502), regs["Asha"], True, by=admin_user, how=How.LINK)
    client.force_login(admin_user)
    remove = lambda room: client.post(reverse("event_room_delete", args=[event.slug, room.pk]))  # noqa: E731
    assert "Attendance was taken in L502, so the room stays." in said(remove(l502))
    assert Room.objects.filter(pk=l502.pk).exists() and AttendanceList.objects.filter(room=l502).exists()
    remove(l503)
    assert not Room.objects.filter(pk=l503.pk).exists() and not AttendanceList.objects.exclude(room=l502).exists()


def test_removing_everyone_takes_their_attendance_along(client, hack, admin_user, make_event, make_person):
    regs, event = hack["regs"], hack["event"]
    on = make(hack, admin_user, hack["rooms"][0])
    client.force_login(hack["vols"]["L502"].person)
    Page(client, on).save(tick=[regs["Asha"]])
    ask(client, on, regs["Bala"])
    assert remove_everyone(event)["attendance"] == 3
    assert not Presence.objects.exists() and not ChangeRequest.objects.exists() and not event.registrations.exists()
    assert AttendanceList.objects.get() == on  # the link stays, for the next list of students
    # The same at an event where names are ticked.
    talk = make_event()
    asha = register(event=talk, person=make_person())[0]
    services.note(services.list_to_tick(talk), asha, True, by=admin_user)
    remove_everyone(talk)
    assert not Registration.objects.filter(event=talk).exists()


def test_an_admin_makes_logins_for_volunteers_without_an_email(client, hack, admin_user):
    event, l502 = hack["event"], hack["rooms"][0]
    client.force_login(admin_user)
    url = reverse("attendance_takers", args=[event.slug])
    page = client.post(url, {"action": "make", "names": "Taker One\nTaker Two\n", "rooms": [l502.pk], "days": "7"}).content.decode()
    assert 'data-testid="new-logins"' in page
    one = Person.objects.get(full_name="Taker One")
    assert one.login_id and one.email is None and one.must_change_password
    row = event.jobs.volunteers().get(person=one)
    assert list(row.rooms.all()) == [l502] and "take_attendance" in row.parts and "see_progress" not in row.parts
    password = re.search(rf"{one.login_id}</code></td><td><code>([^<]+)</code>", page).group(1)
    on = make(hack, admin_user, l502)
    client.logout()
    response = client.post(reverse("signin"), {"login": one.login_id, "password": password})
    assert response["Location"].startswith(reverse("password_change"))
    response = client.post(reverse("password_change"), {"password": PASSWORD})
    assert response["Location"] == reverse("my_events")
    assert on.get_absolute_url() in client.get(reverse("my_events")).content.decode()
    assert client.get(on.get_absolute_url()).status_code == 200
    # A new password for one of them, shown once. Whoever has an email gets a login on the event's People page.
    client.force_login(admin_user)
    assert {job.person.full_name for job in client.get(url).context["takers"]} == {"Taker One", "Taker Two"}
    page = client.post(url, {"action": "reset", "volunteer": row.pk}).content.decode()
    one.refresh_from_db()
    assert one.login_id in page and not one.check_password(PASSWORD)
    page = client.post(url, {"action": "make", "names": "   ", "days": "7"}).content.decode()
    assert "Type at least one name" in page


def test_who_can_reach_the_attendance_pages(client, hack, admin_user, organiser):
    event = hack["event"]
    on = make(hack, admin_user, hack["rooms"][0])
    running, _ = give_job(event, organiser, "organiser")
    client.force_login(organiser)
    for name, args in (("classroom_lists", [event.slug]), ("attendance_takers", [event.slug]), ("classroom_list", [event.slug, on.pk])):
        assert client.get(reverse(name, args=args)).status_code == 403
    assert client.get(on.get_absolute_url()).status_code == 200  # "take attendance" switch
    change_job(running, switches={"take_attendance": False})
    assert client.get(on.get_absolute_url()).status_code == 403
    vol = hack["vols"]["L502"]
    change_job(vol, switches={"take_attendance": False})
    client.force_login(vol.person)
    assert client.get(on.get_absolute_url()).status_code == 403
    client.force_login(hack["regs"]["Asha"].person)
    assert client.get(on.get_absolute_url()).status_code == 403
    assert client.get(reverse("attendance_take", args=["not-a-real-token"])).status_code == 404


def test_the_addresses_from_before_lead_to_these_pages(client, hack, admin_user, make_event):
    event, talk = hack["event"], make_event()
    on = make(hack, admin_user, hack["rooms"][0])
    client.force_login(admin_user)
    for old, new in ((f"/door/{talk.slug}/list/", reverse("who_came_print", args=[talk.slug])),
                     (f"/door/{talk.slug}/walk-in/", reverse("who_came", args=[talk.slug])),
                     (f"/manage/{event.slug}/hackathon/attendance/sessions/{on.pk}/", reverse("classroom_list", args=[event.slug, on.pk])),
                     (f"/manage/{event.slug}/hackathon/attendance/report/", reverse("event_export", args=[event.slug, "attendance"]))):
        response = client.get(old, follow=True)
        assert response.redirect_chain == [(new, 302)] and response.status_code == 200


def test_the_page_of_a_hackathon_leads_to_the_attendance_of_its_classrooms(client, hack, admin_user, organiser):
    home, url = reverse("event_home", args=[hack["event"].slug]), reverse("classroom_lists", args=[hack["event"].slug])
    client.force_login(admin_user)
    assert f'href="{url}">Attendance</a>' in client.get(home).content.decode()
    give_job(hack["event"], organiser, "organiser")
    client.force_login(organiser)
    assert url not in client.get(home).content.decode()  # admins only


def test_a_volunteer_with_no_rooms_can_use_any_page_given_to_them(client, hack, admin_user):
    on = make(hack, admin_user, hack["rooms"][0])
    person = Person.objects.create_user(email="free.vol@example.com", full_name="Free Volunteer")  # not registered for the event
    row, _ = give_job(hack["event"], person, "volunteer")
    client.force_login(person)
    url = on.get_absolute_url()
    page = client.get(url).content.decode()
    assert "Asha Example" in page and "Dev Example" not in page  # it shows only its own classroom
    Page(client, on).save(tick=[hack["regs"]["Asha"]])
    assert on.presences.get(registration=hack["regs"]["Asha"]).by == person
    assert url in client.get(reverse("my_events")).content.decode()
    # Once they have rooms, only those.
    row.rooms.set([hack["rooms"][1]])
    assert client.get(url).status_code == 403
    row.rooms.clear()
    change_job(row, is_active=False)
    assert client.get(url).status_code == 403


def test_footer_credit_links_to_the_developer(client, db):
    page = client.get(reverse("home")).content.decode()
    assert 'Developed by <a href="https://www.linkedin.com/in/sufian0/" target="_blank" rel="noopener noreferrer">Sufian</a>' in page
