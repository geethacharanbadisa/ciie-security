"""What someone finds once an event is over: on My events, and on the page of the event."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from access.models import EventJob
from access.services import give_job
from attendance.services import list_to_tick, untick
from certificates.services import give_out, set_rules
from events.models import Event
from feedback.services import say
from home.behind import after_the_event, behind, certificates_of
from registrations.services import cancel
from reports.services import hand_in
from teams.models import Room
from tests.reading import main_words, words
from tests.ticking import tick_here

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("certificates_are_ready")]
Job = EventJob.Job


@pytest.fixture
def session(make_event, organiser):
    """A session that ended an hour ago."""
    ends = timezone.now() - timedelta(hours=1)
    event = make_event(kind="session", title="Python for Beginners", slug="python", starts_at=ends - timedelta(hours=2), ends_at=ends)
    give_job(event, organiser, Job.ORGANISER)
    return event


@pytest.fixture
def asha(session, place_of, organiser):
    """Somebody who was there."""
    place = place_of(session, "Asha Rao")
    tick_here(place, by=organiser)
    return place


def ended(event, **ago):
    ends = timezone.now() - timedelta(**ago)
    Event.objects.filter(pk=event.pk).update(starts_at=ends - timedelta(hours=2), ends_at=ends)


def cards(person) -> list[str]:
    return [card.title for card in after_the_event(person, certificates_of(person))]


def look(client, person, page="my_events", *args):
    client.force_login(person)
    return client.get(reverse(page, args=args))


# --- My events ----------------------------------------------------------------------------------------


def test_my_events_asks_how_it_was_and_then_has_the_certificate(client, session, asha, organiser):
    page = look(client, asha.person)
    assert "After the event How was it? Python for Beginners" in main_words(page) and "Your certificate" not in main_words(page)
    assert f'href="{reverse("say_how_it_was", args=["python"])}"' in page.content.decode()
    give_out(session, by=organiser)
    assert cards(asha.person) == ["How was it?", "Your certificate"]
    say(asha, stars=5)
    page = look(client, asha.person)
    assert "After the event Your certificate Python for Beginners" in main_words(page) and "How was it?" not in main_words(page)
    assert page.content.decode().count(f'href="{reverse("own_certificate", args=["python"])}"') == 2  # and on the line of the event


def test_after_two_weeks_the_certificate_is_only_on_the_line_of_the_event(client, session, asha, organiser):
    give_out(session, by=organiser)
    ended(session, days=15)
    assert cards(asha.person) == ["Your certificate"]  # they were given out late, a moment ago
    set_rules(session, given_at=timezone.now() - timedelta(days=15))
    assert cards(asha.person) == []
    page = main_words(look(client, asha.person))
    assert "After the event" not in page and "Python for Beginners" in page and "My certificate See the event Attended" in page


def test_someone_who_was_not_there_finds_neither(client, session, place_of, organiser):
    kiran = place_of(session, "Kiran")
    give_out(session, by=organiser)
    page = main_words(look(client, kiran.person))
    assert "After the event" not in page and "My certificate" not in page and "See the event Registered" in page


def test_whoever_helped_finds_the_certificate_too(client, session, asha, organiser, make_person):
    volunteer, _ = give_job(session, make_person(full_name="Vikram"), Job.VOLUNTEER)
    give_out(session, by=organiser)
    ended(session, days=1)  # nobody corrects the list any more
    hand_in(session, organiser)  # and the report is done
    assert "Past and cancelled" not in main_words(look(client, volunteer.person))
    set_rules(session, helpers_too=True)
    for person in (volunteer.person, organiser):
        page = main_words(look(client, person))
        assert "After the event Your certificate" in page and "No events yet" not in page
        assert page.split("Past and cancelled")[1].startswith(" Python for Beginners") and page.count("Python for Beginners") == 2


def test_an_event_has_one_line_whatever_someone_did_there(client, make_event, place_of, organiser):
    event = make_event(kind="hackathon", title="Big Hack")
    place = place_of(event, "Asha Rao")
    give_job(event, place.person, Job.VOLUNTEER)[0].rooms.add(Room.objects.create(event=event, name="L502"))
    gone, called_off = make_event(title="Left it"), make_event(title="Called off", starts_at=timezone.now() + timedelta(days=9), ends_at=timezone.now() + timedelta(days=10))
    for other in (gone, called_off):
        place_of_theirs = other.registrations.create(person=place.person)
        if other == gone:
            cancel(place_of_theirs, by=place.person)
    Event.objects.filter(pk=called_off.pk).update(status=Event.Status.CANCELLED)
    ended(event, days=1)
    page = main_words(look(client, place.person)).split("Past and cancelled")[1]
    assert page.count("Big Hack") == 1 and "Open my rooms My hackathon Registered" in page
    assert page.index("Called off") < page.index("Left it") < page.index("Big Hack")  # the last one first
    assert "Event cancelled" in page and "My certificate" not in page
    assert [line.event.title for line in behind([], [], certificates_of(place.person))] == []


# --- The page of the event ----------------------------------------------------------------------------


def test_the_page_of_an_event_says_who_was_there(client, session, asha, place_of, organiser):
    kiran = place_of(session, "Kiran")
    page = main_words(look(client, asha.person, "event_detail", "python"))
    assert "You were here You are on the list of who came. Say how it was" in page and "registered" not in page.lower()
    assert "My certificate" not in page
    page = main_words(look(client, kiran.person, "event_detail", "python"))
    assert "You had a place You are not on the list of who came. If you were there, tell an organiser." in page
    assert "Say how it was" not in page and "Cancel my place" not in page
    untick(list_to_tick(session), asha, by=organiser)
    assert "You had a place The event is over." in main_words(look(client, kiran.person, "event_detail", "python"))  # nobody was ticked


def test_a_cancelled_event_says_so_and_not_that_somebody_is_registered(client, make_event, place_of):
    event = make_event(kind="session", slug="soon")
    asha = place_of(event, "Asha Rao")
    Event.objects.filter(pk=event.pk).update(status=Event.Status.CANCELLED)
    page = main_words(look(client, asha.person, "event_detail", "soon"))
    assert "You had a place This event was cancelled." in page and "registered" not in page.lower() and "Starts in" not in page
    assert "Cancel my place" not in page and "Finished" not in page


def test_the_certificate_is_on_the_page_of_the_event(client, session, asha, organiser, make_person):
    give_out(session, by=organiser)
    set_rules(session, helpers_too=True)
    leads_to = f'href="{reverse("own_certificate", args=["python"])}"'
    page = look(client, asha.person, "event_detail", "python")
    assert "Say how it was My certificate" in main_words(page) and page.content.decode().count(leads_to) == 1
    say(asha, stars=4)
    assert look(client, asha.person, "event_detail", "python").content.decode().count(leads_to) == 2  # also in the bar on a phone
    assert "You helped here My certificate" in main_words(look(client, organiser, "event_detail", "python"))
    assert "certificate" not in main_words(look(client, make_person(), "event_detail", "python"))
    client.logout()
    assert "certificate" not in main_words(client.get(reverse("event_detail", args=["python"])))


def test_before_the_end_nothing_of_it_is_there(client, make_event, place_of, organiser):
    event = make_event(kind="session", slug="soon")
    asha = place_of(event, "Asha Rao")
    give_out(event, by=organiser)
    page = main_words(look(client, asha.person, "event_detail", "soon"))
    assert "You're registered" in page and "certificate" not in page and "You had a place" not in page
    assert "After the event" not in main_words(look(client, asha.person))


def test_the_menu_knows_where_these_pages_belong(client, session, asha):
    for page in ("own_certificate", "say_how_it_was"):
        menu = look(client, asha.person, page, "python").content.decode().split("<main")[0]
        assert f'<a href="{reverse("my_events")}" aria-current="page">' in menu, page
    assert "My events" in words(menu)
