# ruff: noqa: F811  (fixtures imported from test_hackathon)
"""Replacing a list with the one in a new sheet, and what happens to ticked people and teams at a hackathon. All names and IDs are
made up."""

import pytest
from django.contrib.messages import get_messages
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from access.models import EventJob
from access.services import give_job
from attendance.services import make_links, note
from judging.models import Round
from people.models import Person
from registrations.models import Registration
from registrations.services import register
from teams.models import Room, Team, TeamMember
from tests.excel import xlsx
from tests.marking import give_room
from tests.reading import words
from tests.test_hackathon import hack, make_faculty, setup  # noqa: F401


def student(event, sid, name, team=None):
    person = Person.objects.create_user(email=f"{sid}@kluniversity.in", full_name=name, student_id=sid)
    reg, _ = register(event=event, person=person)
    if team is not None:
        TeamMember.objects.create(team=team, registration=reg)
    return reg


def start(client, event, kind, rows):
    response = client.post(reverse("upload_start", args=[event.slug]), {"kind": kind, "file": xlsx(rows)})
    assert response.status_code == 302
    return response["Location"]


def said(response):
    return " ".join(str(m) for m in get_messages(response.wsgi_request))


# --- Replace the old list on import -------------------------------------------------------------------


def test_replace_students_removes_those_not_in_the_sheet_and_keeps_judged_ones(client, hack, admin_user):
    room = Room.objects.create(event=hack, name="L502")
    old_team, judged = Team.objects.create(event=hack, name="Old Team"), Team.objects.create(event=hack, name="Judged", room=room)
    gone = student(hack, "2500070001", "Gone Student", old_team)
    kept = student(hack, "2500070002", "Kept Student", judged)
    stays = student(hack, "2500070003", "Stays Student")
    give_room(Round.objects.get(event=hack, position=1), make_faculty(hack, "Panel"), room)
    client.force_login(admin_user)
    url = start(client, hack, "students", [["Name", "KL ID", "Team"], ["Stays Student", "2500070003", "New Team"],
                                           ["Fresh Student", "2500070004", "New Team"]])
    page = client.get(url).content.decode()
    assert 'name="old_list" value="replace"' in page
    page = client.post(url, {"action": "check", "old_list": "replace"}).content.decode()
    assert 'data-testid="replace-plan"' in page and "1 person not in this sheet will be removed" in page
    assert "Gone Student (2500070001)" in page and "Kept Student (2500070002): their team Judged has judges, marks or attendance" in page
    # Not ticked: nothing happens.
    response = client.post(url, {"action": "import", "old_list": "replace"})
    assert "Tick the box to confirm" in said(response) and not Registration.objects.filter(person__student_id="2500070004").exists()
    client.post(url, {"action": "import", "old_list": "replace", "confirm_replace": "1"})
    for reg, status in ((gone, Registration.Status.CANCELLED), (kept, Registration.Status.CONFIRMED),
                        (stays, Registration.Status.CONFIRMED)):
        reg.refresh_from_db()
        assert reg.status == status
    assert not Team.objects.filter(pk=old_team.pk).exists()  # emptied by the replace and never judged
    assert Team.objects.filter(pk=judged.pk).exists() and kept.team_membership.team == judged
    done = client.get(url).content.decode()
    assert 'data-testid="removed"' in done and "Gone Student" in done and "Not in the new sheet, but kept (1)" in done


def test_replace_students_keeps_whoever_was_marked_in_a_classroom(client, hack, admin_user):
    [on] = make_links(hack, [Room.objects.create(event=hack, name="L502")], "Morning check", timezone.now(), 60, by=admin_user)
    here, absent, unmarked = [student(hack, f"250007002{n}", name) for n, name in enumerate(("Was Here", "Was Absent", "Not Marked"))]
    note(on, here, True, by=admin_user)
    note(on, absent, False, by=admin_user)
    client.force_login(admin_user)
    url = start(client, hack, "students", [["Name", "KL ID"], ["Fresh Student", "2500070029"]])
    page = client.post(url, {"action": "check", "old_list": "replace"}).content.decode()
    assert "Was Here (2500070020): they have attendance" in page and "Was Absent (2500070021): they have attendance" in page
    client.post(url, {"action": "import", "old_list": "replace", "confirm_replace": "1"})
    assert set(Registration.objects.filter(event=hack, status=Registration.Status.CANCELLED)) == {unmarked}


def test_add_mode_is_the_default_and_removes_nothing(client, hack, admin_user):
    other = student(hack, "2500070011", "Other Student")
    client.force_login(admin_user)
    url = start(client, hack, "students", [["Name", "KL ID"], ["New Student", "2500070012"]])
    client.post(url, {"action": "import"})
    other.refresh_from_db()
    assert other.status == Registration.Status.CONFIRMED


def test_replace_faculty_keeps_those_with_allocations(client, setup, admin_user):
    event = setup["event"]
    a, b, c = setup["faculty"]
    give_room(setup["rounds"][0], b, setup["rooms"][0])
    Person.objects.filter(pk=a.person_id).update(employee_id="KLF7001")
    client.force_login(admin_user)
    url = start(client, event, "faculty", [["Name", "Email", "Employee ID"], ["Dr. A", "a@kluniversity.in", "KLF7001"],
                                           ["Dr. New", "new.f@kluniversity.in", "KLF7009"]])
    client.post(url, {"action": "import", "old_list": "replace", "confirm_replace": "1"})
    assert EventJob.objects.filter(pk=a.pk).exists() and EventJob.objects.filter(pk=b.pk).exists()
    assert not EventJob.objects.filter(pk=c.pk).exists()
    assert event.jobs.judges().filter(person__employee_id="KLF7009").exists()


def test_replace_teams_makes_them_again_and_keeps_judged_ones(client, setup, admin_user):
    event = setup["event"]
    give_room(setup["rounds"][0], setup["faculty"][0], setup["rooms"][0])  # Alpha and Beta are judged
    client.force_login(admin_user)
    url = start(client, event, "teams", [["Team", "Member 1 email", "Member 1 name"],
                                         ["Gamma", "g.new@kluniversity.in", "Gamma New"], ["Delta", "d.new@kluniversity.in", "Delta New"]])
    page = client.post(url, {"action": "check", "old_list": "replace"}).content.decode()
    assert "1 current team will be deleted" in page and "Alpha: it has judges" in page
    client.post(url, {"action": "import", "old_list": "replace", "confirm_replace": "1"})
    names = set(Team.objects.filter(event=event).values_list("name", flat=True))
    assert names == {"Alpha", "Beta", "Gamma", "Delta"}
    assert [m.registration.person.full_name for m in Team.objects.get(event=event, name="Gamma").members.all()] == ["Gamma New"]


def test_replace_needs_the_switch_to_remove(client, setup, organiser):
    event = setup["event"]
    give_job(event, organiser, "organiser", switches={"import": True, "edit_teams": False})
    client.force_login(organiser)
    url = start(client, event, "students", [["Name", "KL ID"], ["New Student", "2500070021"]])
    assert 'name="old_list"' not in client.get(url).content.decode()
    client.post(url, {"action": "import", "old_list": "replace", "confirm_replace": "1"})
    assert Registration.objects.filter(event=event, status=Registration.Status.CONFIRMED).count() == 4  # nobody removed


@pytest.mark.parametrize("kind", ["students", "teams", "faculty"])
def test_the_replace_choice_is_offered_on_each_import(client, hack, admin_user, kind):
    client.force_login(admin_user)
    url = start(client, hack, kind, [["Name", "KL ID", "Team", "Email"], ["Some One", "2500079999", "Some Team", "s.one@kluniversity.in"]])
    assert "The list you have now" in client.get(url).content.decode()


# --- Ticked rows ----------------------------------------------------------------------------------------


def tick(client, page, event, do, rows, **boxes):
    """Tick these people or teams, choose what happens to them, and say that it is meant."""
    return words(client.post(reverse(page, args=[event.slug]), {"do": do, "ids": [row.pk for row in rows], "sure": "1", **boxes}, follow=True).content.decode())


def test_ticked_people_get_a_team_or_an_email_or_leave(client, hack, admin_user, django_capture_on_commit_callbacks):
    one, two, three, four = places = [student(hack, f"25000710{n:02d}", f"Tick Student {n}") for n in range(1, 5)]
    client.force_login(admin_user)
    assert f'name="ids" value="{one.pk}"' in client.get(reverse("participants", args=[hack.slug])).content.decode()
    tick(client, "participants_ticked", hack, "team", [one, two], new_name="Ticked Team")
    team = Team.objects.get(event=hack, name="Ticked Team")
    assert team.members.count() == 2 and team.members.get(is_leader=True).registration == one
    tick(client, "participants_ticked", hack, "team", [three], team=team.pk)
    assert team.members.count() == 3
    assert "Choose an existing team or type a new name, not both." in tick(client, "participants_ticked", hack, "team", [four], team=team.pk, new_name="Both")
    with django_capture_on_commit_callbacks(execute=True):
        assert "Login details are on their way to 2 people." in tick(client, "participants_ticked", hack, "login", [one, four])
    assert sorted(m.to[0] for m in mail.outbox[-2:]) == ["2500071001@kluniversity.in", "2500071004@kluniversity.in"]
    tick(client, "participants_ticked", hack, "remove", [three, four])
    assert [Registration.objects.get(pk=place.pk).status for place in places] == ["confirmed", "confirmed", "cancelled", "cancelled"]
    assert team.members.count() == 2


def test_ticked_teams_move_to_a_room_or_are_deleted(client, setup, admin_user):
    event = setup["event"]
    alpha, beta, gamma = (setup["teams"][name] for name in ("Alpha", "Beta", "Gamma"))
    first, second = setup["rooms"]
    give_room(setup["rounds"][0], setup["faculty"][0], first)  # Dr. A judges Alpha and Beta there
    client.force_login(admin_user)
    assert f'name="ids" value="{alpha.pk}"' in client.get(reverse("event_teams", args=[event.slug])).content.decode()
    assert f"2 teams are in {second} now." in tick(client, "event_teams_ticked", event, "room", [alpha, beta], room=second.pk)
    assert set(second.teams.values_list("name", flat=True)) == {"Alpha", "Beta", "Gamma"}
    Room.objects.filter(pk=first.pk).update(capacity=1)
    assert f"{first} holds 1 team; 0 are already there and you picked 3." in tick(client, "event_teams_ticked", event, "room", [gamma, alpha, beta], room=first.pk)
    page = tick(client, "event_teams_ticked", event, "delete", [alpha, gamma])
    assert "Gamma is deleted." in page and "Alpha has judges, so it stays. Take the judges off it first." in page
    assert set(event.teams.values_list("name", flat=True)) == {"Alpha", "Beta"}


def test_ticking_needs_its_switch(client, setup, organiser):
    event, alpha = setup["event"], setup["teams"]["Alpha"]
    give_job(event, organiser, "organiser", switches={"edit_teams": False})
    client.force_login(organiser)
    for page in ("participants", "event_teams"):
        assert 'name="ids"' not in client.get(reverse(page, args=[event.slug])).content.decode()
    place = alpha.members.first().registration
    for page, row in (("participants_ticked", place), ("event_teams_ticked", alpha)):
        assert client.post(reverse(page, args=[event.slug]), {"do": "delete" if row == alpha else "remove", "ids": [row.pk], "sure": "1"}).status_code == 403
    place.refresh_from_db()
    assert place.is_confirmed and Team.objects.filter(pk=alpha.pk).exists()
