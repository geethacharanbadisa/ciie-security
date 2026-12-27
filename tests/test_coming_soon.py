"""A block of an event that isn't ready yet (events/blocks.py): an event can have it already, and the website says "Coming soon" there."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from access.models import EventJob
from access.rules import Rights
from access.services import give_job
from certificates.services import give_out
from events.models import Event
from home.behind import after_the_event, certificates_of
from home.stops import stops_of
from tests.reading import main_words, words
from tests.ticking import tick_here

pytestmark = pytest.mark.django_db


@pytest.fixture
def session(make_event, organiser):
    """A session that ended an hour ago. It has certificates, and they are not ready."""
    ends = timezone.now() - timedelta(hours=1)
    event = make_event(kind="session", title="Python for Beginners", slug="python", starts_at=ends - timedelta(hours=2), ends_at=ends)
    give_job(event, organiser, EventJob.Job.ORGANISER)
    return event


@pytest.fixture
def asha(session, place_of, organiser):
    """Somebody who was there."""
    place = place_of(session, "Asha Rao")
    tick_here(place, by=organiser)
    return place


def test_an_event_waits_for_a_block_that_is_not_ready(session, make_event):
    assert session.waits_for("certificates") and not session.has("certificates") and session.has("names") and not session.waits_for("names")
    assert not make_event().waits_for("certificates")  # it has none
    assert not Event.objects.with_block("certificates").exists() and list(Event.objects.with_block("feedback")) == [session]


@pytest.mark.usefixtures("certificates_are_ready")
def test_it_is_there_as_soon_as_the_block_is_ready(session):
    assert session.has("certificates") and not session.waits_for("certificates") and Event.objects.with_block("certificates").exists()


def test_the_organisers_read_coming_soon(session, asha, organiser, page_of):
    [stop] = [stop for stop in stops_of(session, Rights(organiser, session)) if stop.title == "Certificates"]
    assert (stop.says, stop.button, stop.links, stop.missing) == ("Coming soon.", "", [], False)
    assert "Certificates Coming soon." in words(page_of(organiser, "event_home", session.slug))


def test_whoever_was_there_reads_coming_soon(client, session, asha, make_person, place_of):
    client.force_login(asha.person)
    assert "See the event Attended Certificate: coming soon" in main_words(client.get(reverse("my_events")))
    assert "You were here You are on the list of who came. Say how it was Your certificate: coming soon" in main_words(client.get(session.get_absolute_url()))
    for person in (place_of(session, "Kiran").person, make_person()):  # who wasn't there, and who had no place
        client.force_login(person)
        for page in (reverse("my_events"), session.get_absolute_url()):
            assert "ertificate" not in main_words(client.get(page))


def test_nobody_waits_for_a_certificate_of_a_cancelled_event(client, session, asha):
    Event.objects.filter(pk=session.pk).update(status=Event.Status.CANCELLED)
    client.force_login(asha.person)
    for page in (reverse("my_events"), session.get_absolute_url()):
        assert "ertificate" not in main_words(client.get(page))


def test_its_pages_are_not_there_yet(client, session, asha, organiser):
    give_out(session, by=organiser)
    assert certificates_of(asha.person) == [] and [card.title for card in after_the_event(asha.person, [])] == ["How was it?"]
    client.force_login(organiser)
    for page in ("event_certificates", "event_certificates_who_signs", "event_certificates_pdf", "own_certificate"):
        assert client.get(reverse(page, args=[session.slug])).status_code == 404
    assert client.get(reverse("certificate_look_up")).status_code == 404
    for page in ("certificate_check", "certificate_pdf"):
        assert client.get(reverse(page, args=["ABCD-2345"])).status_code == 404


def test_its_switch_says_so_too(admin_user, session, page_of):
    page = words(page_of(admin_user, "event_blocks", session.slug))
    assert "Certificates Everyone who came can download one. Coming soon." in page and page.count("Coming soon.") == 1
