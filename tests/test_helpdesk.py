"""A team calls for help: its mentor, the organisers and whoever was picked for it see it with the room, and one of them comes."""

import re
from datetime import timedelta
from importlib import import_module

import pytest
from django.apps import apps
from django.urls import reverse
from django.utils import timezone

from access.services import change_job, give_job, pick_for
from admins.waiting import waiting_for
from events.models import EventKind
from helpdesk import services
from helpdesk.models import Call
from helpdesk.selectors import can_call, helpers_of, open_calls, rules_of
from helpdesk.services import HelpError
from home.again import once_more
from mailer.models import OutboxEmail
from notices.before import what_they_do
from teams.models import Room
from teams.services import join, move_to_room, set_mentor
from tests.clock import at_hours
from tests.mailbag import read_by
from tests.reading import words


@pytest.fixture
def hackathon(make_event, organiser):
    """It has been on for an hour."""
    event = at_hours(make_event(kind="hackathon", title="Build Day", teams=(1, 3)), -1, 23)
    give_job(event, organiser, "organiser")
    return event


@pytest.fixture
def mentor(make_person):
    return make_person(full_name="Dr. Rao", email="rao@example.com", kind="faculty")


@pytest.fixture
def rockets(hackathon, team_of, mentor):
    """(the team Rockets in L502, mentored by Dr. Rao, and the place of its leader)"""
    team, asha = team_of(hackathon, "Asha Rao", "Rockets")
    set_mentor(team, mentor)
    move_to_room([team], Room.objects.create(event=hackathon, name="L502"))
    asha.refresh_from_db()
    return team, asha


def test_a_team_calls_and_its_mentor_comes(hackathon, rockets, mentor, place_of, page_of):
    team, asha = rockets
    ravi, slug = place_of(hackathon, "Ravi Kumar"), hackathon.slug
    join(ravi, team)
    assert "Type what it is, and somebody comes to you." in page_of(asha.person, "own_team", slug)
    assert "Dr. Rao, your mentor, and the others who help here see it with your room, L502." in words(page_of(asha.person, "own_team_help", slug))
    page = words(page_of(asha.person, "own_team_help", slug, send={"words": "Our plug has no power."}))
    assert "You called for help" in page and "Dr. Rao, your mentor, and the others who help here see it." in page

    letter = read_by(mentor, "needs-help")
    assert "Rockets needs help in L502\n" in letter and "Our plug has no power." in letter and "Room: L502" in letter
    page = words(page_of(mentor, "my_events"))
    assert "1 team needs you" in page and "Rockets in L502" in page
    page = words(page_of(mentor, "mentor_teams", slug))
    assert "Rockets L502 Nobody is on the way “Our plug has no power.”" in page and ", just now" in page
    page = words(page_of(mentor, "mentor_help", slug, Call.objects.get().pk, send={"do": "take"}))
    assert "Rockets sees that you are coming." in page and "You are on the way" in page and "I'm coming" not in page
    assert "1 team needs you" not in page_of(mentor, "my_events")

    page = page_of(ravi.person, "own_team", slug)  # everyone in the team sees it
    assert "Dr. Rao is coming" in page
    page = words(page_of(ravi.person, "own_team_help_solved", slug, send={}))
    assert "Good! The others see that it is solved." in page and "We need help" in page
    assert "Nobody right now." in page_of(mentor, "mentor_teams", slug)


def test_the_organisers_see_every_call(hackathon, rockets, organiser, team_of, page_of):
    """A team without a mentor is not lost, and two people don't walk to the same team."""
    team, asha = rockets
    _, kiran = team_of(hackathon, "Kiran Das", "Comets")
    slug = hackathon.slug
    assert "On the day, a team that is stuck calls for help on its page." in page_of(organiser, "event_home", slug)
    assert "Nobody needs help right now" in page_of(organiser, "event_help", slug)
    services.call(asha, "Our plug has no power.")
    comets = services.call(kiran, "Where do we sit?")
    assert OutboxEmail.objects.filter(about="needs-help").count() == 1  # Comets has nobody to write to
    assert "2 teams need help. Nobody is on the way yet." in page_of(organiser, "event_home", slug)
    page = words(page_of(organiser, "event_help", slug))
    assert "Rockets L502 Nobody is on the way “Our plug has no power.”" in page and "Mentor: Dr. Rao" in page
    page_of(organiser, "event_help_answer", slug, comets.pk, send={"do": "take"})
    assert [call.team.name for call in open_calls(hackathon)] == ["Rockets", "Comets"]  # whoever nobody helps comes first
    page = words(page_of(organiser, "event_help_answer", slug, comets.pk, send={"do": "solve"}))
    assert "Comets doesn't need help any more." in page and "1 earlier call" in page and "solved after 0 minutes · Organiser One" in page


def test_an_admin_picks_who_else_sees_every_call(hackathon, rockets, mentor, admin_user, team_of, make_person, page_of):
    """A volunteer, a judge or a mentor of other teams: from then on they see the calls of all teams, and find the page on My events."""
    team, asha = rockets
    comets, kiran = team_of(hackathon, "Kiran Das", "Comets")
    vikram, iyer = make_person(full_name="Vikram Volunteer"), make_person(full_name="Dr. Iyer", kind="faculty")
    give_job(hackathon, vikram, "volunteer")[0].rooms.add(hackathon.rooms.get())
    for job in ("judge", "mentor"):
        give_job(hackathon, iyer, job)
    slug = hackathon.slug
    assert "Answer calls for help" not in page_of(vikram, "my_events")

    page = words(page_of(admin_user, "event_help", slug))
    assert "The organisers and the admins see every call. A mentor sees those of their own teams. You can pick volunteers, judges or mentors" in page
    page = words(page_of(admin_user, "event_help_people", slug))
    assert "Vikram Volunteer Volunteer in L502" in page and "Dr. Iyer Judge and mentor" in page and "Organiser One" not in page
    page = words(page_of(admin_user, "event_help_people", slug, send={"ids": [vikram.pk, iyer.pk], "mentors": "1"}))
    assert "Saved. The organisers and 2 other people see every call. They find the page on My events." in page
    assert "These people see every call too: Vikram Volunteer Volunteer in L502 Dr. Iyer Judge and mentor" in page
    assert [helper.picked for helper in helpers_of(hackathon)] == [True, True, False]  # Dr. Rao isn't

    page = words(page_of(vikram, "my_events"))
    assert "Answer calls for help" in page and "Nobody needs help right now." in page
    services.call(asha, "Our plug has no power.")
    made = services.call(kiran, "Where do we sit?")
    page = words(page_of(vikram, "my_events"))
    assert "2 teams need help" in page and "Rockets in L502 · Comets" in page and "See who needs help" in page
    assert page_of(iyer, "my_events").count("2 teams need help") == 1  # one card, also for somebody with two jobs
    page = page_of(vikram, "event_help", slug)
    assert "(2) Who needs help" in page and "Comets" in page and "Mentor: Dr. Rao" in page and "Who gets the calls" not in page
    assert reverse("event_team", args=[slug, team.pk]) not in page  # the page of a team is only for whoever runs the event
    page = words(page_of(vikram, "event_help_answer", slug, made.pk, send={"do": "take"}))
    assert "Comets sees that you are coming." in page and "You are on the way" in page
    assert "Vikram Volunteer is coming" in page_of(kiran.person, "own_team", slug)
    assert "1 team needs help" in page_of(iyer, "my_events")
    assert "Vikram Volunteer is on the way" in page_of(iyer, "event_help", slug)

    page_of(admin_user, "event_help_people", slug, send={"mentors": "1"})  # nobody is ticked any more
    assert "needs help" not in page_of(iyer, "my_events") and not any(helper.picked for helper in helpers_of(hackathon))


def test_a_mentor_who_was_picked_sees_a_call_once(hackathon, rockets, mentor, page_of):
    pick_for("answer_calls", hackathon, [mentor])
    services.call(rockets[1], "Our plug has no power.")
    page = words(page_of(mentor, "my_events"))
    assert "1 team needs help" in page and "1 team needs you" not in page and "Mentor my teams" in page
    page = page_of(mentor, "mentor_teams", hackathon.slug)
    assert "All calls for help" in page and "Our plug has no power." in page


def test_an_admin_can_leave_the_calls_to_the_others(hackathon, rockets, mentor, admin_user, organiser, page_of, client):
    """The mentors then don't see them, and get no email."""
    slug = hackathon.slug
    assert rules_of(hackathon).mentors_too
    page_of(admin_user, "event_help_people", slug, send={})
    hackathon.refresh_from_db()
    assert not rules_of(hackathon).mentors_too and "A mentor sees those" not in page_of(organiser, "event_help", slug)
    page = words(page_of(rockets[1].person, "own_team_help", slug, send={"words": "Our plug has no power."}))
    assert "The people who help here see it." in page and "Dr. Rao, your mentor" not in page
    assert not OutboxEmail.objects.filter(about="needs-help").exists()
    assert "needs you" not in page_of(mentor, "my_events") and "Who needs you" not in page_of(mentor, "mentor_teams", slug)
    client.force_login(mentor)
    assert client.post(reverse("mentor_help", args=[slug, Call.objects.get().pk]), {"do": "take"}).status_code == 404
    assert "Our plug has no power." in page_of(organiser, "event_help", slug)
    day = {"starts_at": hackathon.starts_at + timedelta(days=30), "ends_at": hackathon.ends_at + timedelta(days=30)}
    assert not rules_of(once_more(hackathon, admin_user, title="Build Day 2", venue="", **day)).mentors_too  # the next one is made like this one


def test_an_admin_and_an_organiser_hear_of_a_call_wherever_they_look(hackathon, rockets, admin_user, organiser, page_of):
    assert not waiting_for(admin_user) and "needs help" not in page_of(organiser, "my_events")
    made = services.call(rockets[1], "Our plug has no power.")
    assert "1 team needs help, and nobody is on the way: Rockets in L502." in page_of(admin_user, "admin_home")
    for person in (admin_user, organiser):
        page = words(page_of(person, "my_events"))
        assert "1 team needs help" in page and "Rockets in L502" in page
    services.take(made, organiser)
    assert not waiting_for(admin_user) and "needs help" not in page_of(organiser, "my_events")


def test_whoever_was_picked_reads_it_with_the_other_jobs(hackathon, mentor, make_person):
    vikram = make_person(full_name="Vikram Volunteer")
    for person, job in ((vikram, "volunteer"), (mentor, "judge"), (mentor, "mentor")):
        give_job(hackathon, person, job)
    pick_for("answer_calls", hackathon, [vikram, mentor])
    told = what_they_do(hackathon)
    assert [word for word, _ in told[vikram]] == ["You are", "Calls for help"] and [word for word, _ in told[mentor]].count("Calls for help") == 1


def test_only_an_admin_picks(hackathon, organiser, mentor, make_person, client):
    vikram = make_person(full_name="Vikram Volunteer")
    row, _ = give_job(hackathon, vikram, "volunteer")
    change_job(row, switches={"answer_calls": True})
    who = reverse("event_help_people", args=[hackathon.slug])
    for person in (organiser, vikram, mentor):
        client.force_login(person)
        assert client.get(who).status_code == client.post(who, {}).status_code == 403
    client.force_login(organiser)
    page = client.get(reverse("event_help", args=[hackathon.slug])).content.decode()
    assert who not in page and "Vikram Volunteer" in page


def test_only_one_of_them_goes(rockets, mentor, organiser):
    team, asha = rockets
    call = services.call(asha, "Our plug has no power.")
    services.take(call, mentor)
    services.take(call, mentor)  # a second tap
    with pytest.raises(HelpError, match="Dr. Rao is on the way to Rockets already, since "):
        services.take(call, organiser)
    services.solve(call)
    with pytest.raises(HelpError, match="Rockets doesn't need help any more."):
        services.take(call, organiser)


def test_a_team_has_one_open_call(hackathon, rockets, place_of):
    team, asha = rockets
    ravi = place_of(hackathon, "Ravi Kumar")
    join(ravi, team)
    first = services.call(asha, "Our plug has no power.")
    assert services.call(ravi, "Our plug!") == first and Call.objects.count() == 1
    services.solve(first)
    assert services.call(ravi, "Again") != first
    assert OutboxEmail.objects.filter(about="needs-help").count() == 1  # not twice in one hour for the same team


def test_one_email_while_the_mentor_knows_that_somebody_waits(hackathon, rockets, mentor, team_of):
    team, asha = rockets
    comets, kiran = team_of(hackathon, "Kiran Das", "Comets")
    lotus, neha = team_of(hackathon, "Neha Joshi", "Lotus")
    for other in (comets, lotus):
        set_mentor(other, mentor)
    first, _ = services.call(asha, "Our plug has no power."), services.call(kiran, "Ours too.")
    assert "Rockets needs help in L502" in read_by(mentor, "needs-help")
    services.take(first, mentor)
    services.solve(Call.objects.get(team=comets))
    services.call(neha, "Where do we sit?")
    assert OutboxEmail.objects.filter(about="needs-help", person=mentor).count() == 2
    assert all(email.no_use_after < timezone.now() + timedelta(hours=1, minutes=1) for email in OutboxEmail.objects.filter(about="needs-help"))


@pytest.mark.parametrize(("start", "end", "can"), [(-1, 23, True), (1, 25, True), (3, 27, False), (-25, -1, False)])
def test_teams_can_call_while_the_event_is_on(hackathon, rockets, page_of, start, end, can):
    """From two hours before its start until its end."""
    team, asha = rockets
    event = at_hours(hackathon, start, end)
    asha.refresh_from_db()
    assert can_call(event) is can and ("We need help" in page_of(asha.person, "own_team", event.slug)) is can
    if not can:
        with pytest.raises(HelpError, match="Teams can call for help here while the event is on."):
            services.call(asha, "Help!")


def test_nobody_waits_once_the_event_is_over(hackathon, rockets, mentor, organiser, page_of):
    services.call(rockets[1], "Our plug has no power.")
    event = at_hours(hackathon, -25, -1)
    assert open_calls(event) == [] and "You called for help" not in page_of(rockets[1].person, "own_team", event.slug)
    page = page_of(organiser, "event_help", event.slug)
    assert "The event is over." in page and "1 earlier call" in page and "solved after" not in page
    assert "1 call for help, and nobody waits any more." in page_of(organiser, "event_home", event.slug)


def test_who_may_not(hackathon, rockets, client, make_person, team_of, place_of):
    """Another team, a mentor of other teams, a volunteer, and an event without the button."""
    team, asha = rockets
    call, slug = services.call(asha, "Our plug has no power."), hackathon.slug
    comets, kiran = team_of(hackathon, "Kiran Das", "Comets")
    other_mentor, volunteer = make_person(full_name="Dr. Iyer"), make_person(full_name="Vikram Volunteer")
    set_mentor(comets, other_mentor)
    give_job(hackathon, volunteer, "volunteer")

    def refused(person, name, *args):
        client.force_login(person)
        return client.post(reverse(name, args=[slug, *args]), {"do": "solve"}).status_code

    assert refused(other_mentor, "mentor_help", call.pk) == 404 and refused(kiran.person, "mentor_help", call.pk) == 404
    assert refused(volunteer, "event_help_answer", call.pk) == refused(kiran.person, "event_help_answer", call.pk) == 403
    client.post(reverse("own_team_help_solved", args=[slug]))  # Kiran's own team has no call
    call.refresh_from_db()
    assert call.solved_at is None
    alone = place_of(hackathon, "Neha Joshi")
    with pytest.raises(HelpError, match="You're not in a team."):
        services.call(alone, "Help!")
    hackathon.blocks.remove("help")
    hackathon.save()
    assert refused(asha.person, "own_team_help") == 404


def test_an_event_can_have_it_or_not(make_event):
    assert make_event(kind="hackathon").has("help") and not make_event(kind="ideathon").has("help")
    assert "help" in EventKind.objects.get(slug="hackathon").blocks


def test_the_hackathons_that_are_not_over_get_it(make_event):
    """What the migration does with the events that are there already."""
    migration = import_module("events.migrations.0016_teams_can_call_for_help")
    old = ["signup", "teams", "mentors", "judges", "report"]
    ahead, over = make_event(kind="hackathon", blocks=old), at_hours(make_event(kind="hackathon", blocks=old), -30, -6)
    ideathon = make_event(kind="ideathon", blocks=old)
    migration.add_it(apps, None)
    for event in (ahead, over, ideathon):
        event.refresh_from_db()
    assert ahead.blocks == ["signup", "teams", "mentors", "help", "judges", "report"] and over.blocks == ideathon.blocks == old
    migration.take_it_out(apps, None)
    ahead.refresh_from_db()
    assert ahead.blocks == old


def test_a_picked_volunteer_finds_the_calls_from_their_rooms(hackathon, rockets, admin_user, make_person, page_of):
    vikram, slug = make_person(full_name="Vikram Volunteer"), hackathon.slug
    give_job(hackathon, vikram, "volunteer")[0].rooms.add(hackathon.rooms.get())
    assert "All calls for help" not in page_of(vikram, "hackathon_volunteer_today", slug)
    pick_for("answer_calls", hackathon, [vikram])
    assert "All calls for help" in page_of(vikram, "hackathon_volunteer_today", slug)
    page = page_of(vikram, "event_help", slug)
    assert re.search(r'href="/me/" aria-current="page"[^>]*>My events', page) and "Run events" not in page
    assert "Can do 5 things" in page_of(admin_user, "event_people", slug)
