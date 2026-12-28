"""A team calls for help: its mentor and the organisers see it with the room, and one of them comes."""

from datetime import timedelta
from importlib import import_module

import pytest
from django.apps import apps
from django.urls import reverse
from django.utils import timezone

from access.services import give_job
from events.models import Event, EventKind
from helpdesk import services
from helpdesk.models import Call
from helpdesk.selectors import can_call, open_calls
from helpdesk.services import HelpError
from mailer.models import OutboxEmail
from teams.models import Room
from teams.services import join, move_to_room, set_mentor
from tests.mailbag import read_by
from tests.reading import words


def at_hours(event, start, end) -> Event:
    """The same event, from this many hours after now until that many."""
    now = timezone.now()
    Event.objects.filter(pk=event.pk).update(starts_at=now + timedelta(hours=start), ends_at=now + timedelta(hours=end))
    return Event.objects.get(pk=event.pk)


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
    assert "Type what it is, and Dr. Rao or an organiser comes to you." in page_of(asha.person, "own_team", slug)
    assert "Dr. Rao, your mentor, and the organisers see it with your room, L502." in words(page_of(asha.person, "own_team_help", slug))
    page = words(page_of(asha.person, "own_team_help", slug, send={"words": "Our plug has no power."}))
    assert "You called for help" in page and "Dr. Rao and the organisers see it." in page

    letter = read_by(mentor, "needs-help")
    assert "Rockets needs help in L502\n" in letter and "Our plug has no power." in letter and "Room: L502" in letter
    page = words(page_of(mentor, "my_events"))
    assert "1 team needs you" in page and "Rockets in L502" in page
    page = words(page_of(mentor, "mentor_teams", slug))
    assert "Rockets L502 Nobody is on the way “Our plug has no power.”" in page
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
    assert "2 teams need help. Nobody is on the way to 2 of them yet." in page_of(organiser, "event_home", slug)
    page = words(page_of(organiser, "event_help", slug))
    assert "Rockets L502 Nobody is on the way “Our plug has no power.”" in page and "Mentor: Dr. Rao" in page
    page_of(organiser, "event_help_answer", slug, comets.pk, send={"do": "take"})
    assert [call.team.name for call in open_calls(hackathon)] == ["Rockets", "Comets"]  # whoever nobody helps comes first
    page = words(page_of(organiser, "event_help_answer", slug, comets.pk, send={"do": "solve"}))
    assert "Comets doesn't need help any more." in page and "1 earlier call" in page and "solved after 0 minutes · Organiser One" in page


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
