"""How was it? Who is asked, when, what they can answer, and what the organisers read."""

from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from access.models import EventJob
from access.services import give_job
from attendance.services import list_to_tick, untick
from certificates.services import give_out
from events.models import Event
from feedback.models import Feedback
from feedback.selectors import how_it_was, still_to_say
from feedback.services import say
from tests.reading import main_words, words
from tests.ticking import tick_here

pytestmark = pytest.mark.django_db
Job = EventJob.Job


@pytest.fixture
def session(make_event, organiser):
    """A session that ended an hour ago."""
    ends = timezone.now() - timedelta(hours=1)
    event = make_event(kind="session", title="Python for Beginners", starts_at=ends - timedelta(hours=2), ends_at=ends)
    give_job(event, organiser, Job.ORGANISER)
    return event


@pytest.fixture
def asha(session, place_of, organiser):
    """Somebody who was there."""
    place = place_of(session, "Asha Rao")
    tick_here(place, by=organiser)
    return place


def move(event, **to) -> Event:
    Event.objects.filter(pk=event.pk).update(**to)
    event.refresh_from_db()
    return event


def questions(client, event, person, send=None, query=""):
    client.force_login(person)
    url = reverse("say_how_it_was", args=[event.slug]) + query
    return client.get(url) if send is None else client.post(url, send)


# --- Who is asked, and when ---------------------------------------------------------------------------


def test_whoever_was_there_answers_three_questions(client, session, asha):
    page = questions(client, session, asha.person)
    assert "Python for Beginners How was it?" in main_words(page) and "The organisers read your answer without your name." in main_words(page)
    sent = questions(client, session, asha.person, {"stars": "4", "liked": " The exercises ", "better": ""})
    assert sent["Location"] == reverse("my_events")
    assert "Thank you!" in words(client.get(sent["Location"]).content.decode())
    said = Feedback.objects.get()
    assert (said.registration, said.stars, said.liked, said.better) == (asha, 4, "The exercises", "")


def test_only_the_stars_have_to_be_there(client, session, asha):
    page = questions(client, session, asha.person, {"liked": "Everything"})
    assert "Tap one to five stars." in main_words(page) and "Everything" in main_words(page)
    for wrong in ("0", "6", "many"):
        assert questions(client, session, asha.person, {"stars": wrong}).status_code == 200
    assert questions(client, session, asha.person, {"stars": "3", "liked": "x" * 501}).status_code == 200
    assert not Feedback.objects.exists()
    assert questions(client, session, asha.person, {"stars": "3"}).status_code == 302
    with pytest.raises(IntegrityError), transaction.atomic():
        Feedback.objects.update(stars=6)


def test_an_answer_can_be_changed(client, session, asha):
    say(asha, stars=2, liked="The tea")
    page = questions(client, session, asha.person).content.decode()
    assert "The tea" in page and "Change it" in page and 'value="2" required checked' in page
    questions(client, session, asha.person, {"stars": "5", "liked": "The tea", "better": "More of it"})
    said = Feedback.objects.get()  # still one
    assert (said.stars, said.better) == (5, "More of it")


def test_people_who_were_not_there_are_not_asked(client, session, asha, place_of, make_person):
    absent, stranger = place_of(session, "Kiran").person, make_person(student_id="2300012345")
    for person in (absent, stranger):
        assert "You are not on the list yet" in main_words(questions(client, session, person))
        assert questions(client, session, person, {"stars": "1"}).status_code == 200  # the same page again
        assert not still_to_say(person).exists()
    assert "Tell an organiser your KL ID, 2300012345" in main_words(questions(client, session, stranger))
    assert not Feedback.objects.exists()
    client.logout()
    asked = client.get(reverse("say_how_it_was", args=[session.slug]))
    assert reverse("signin") in asked["Location"] and session.slug in asked["Location"]  # and they come back here


def test_it_can_be_said_from_the_middle_of_the_event_until_two_weeks_after(client, session, asha):
    now = timezone.now()
    ask = lambda: main_words(questions(client, session, asha.person))  # noqa: E731
    move(session, starts_at=now - timedelta(minutes=50), ends_at=now + timedelta(minutes=70))
    assert "Not yet" in ask()
    assert questions(client, session, asha.person, {"stars": "5"}).status_code == 200 and not Feedback.objects.exists()
    move(session, starts_at=now - timedelta(minutes=70), ends_at=now + timedelta(minutes=50))
    assert "How many stars?" in ask() and not still_to_say(asha.person).exists()  # My events doesn't ask before the end
    move(session, starts_at=now - timedelta(days=13, hours=2), ends_at=now - timedelta(days=13))
    assert "How many stars?" in ask() and still_to_say(asha.person).get() == asha
    move(session, starts_at=now - timedelta(days=15, hours=2), ends_at=now - timedelta(days=15))
    assert "It is too late for this one" in ask() and not still_to_say(asha.person).exists()


def test_only_events_that_ask_have_these_pages(client, make_event, organiser, session, asha):
    ideathon = make_event(kind="ideathon")
    give_job(ideathon, organiser, Job.ORGANISER)
    client.force_login(organiser)
    for page in ("event_feedback", "say_how_it_was"):
        assert client.get(reverse(page, args=[ideathon.slug])).status_code == 404
    move(session, status=Event.Status.CANCELLED)
    assert questions(client, session, asha.person).status_code == 404 and not still_to_say(asha.person).exists()


@pytest.mark.usefixtures("certificates_are_ready")
def test_the_certificate_asks_on_the_way(client, session, asha, organiser):
    give_out(session, by=organiser)
    client.force_login(asha.person)
    own = reverse("own_certificate", args=[session.slug])
    page = client.get(own).content.decode()
    leads_to = f"{reverse('say_how_it_was', args=[session.slug])}?next={own}"
    assert leads_to in page and "Download" in page  # nobody has to answer first
    assert questions(client, session, asha.person, {"stars": "5"}, query=f"?next={own}")["Location"] == own
    assert leads_to not in client.get(own).content.decode()


# --- What the organisers read -------------------------------------------------------------------------


@pytest.fixture
def said(session, asha, place_of, organiser):
    """Four people were there, and three of them said how it was."""
    places = [asha, *(place_of(session, name) for name in ("Ravi Teja", "Kiran Das", "Divya Nair"))]
    for place in places[1:]:
        tick_here(place, by=organiser)
    say(places[0], stars=5, liked="The exercises", better="A longer break")
    say(places[1], stars=4, liked="Branches make sense now")
    say(places[2], stars=1, better="The room was too small")
    return places


def test_the_answers_are_added_up_without_names(client, session, said, organiser):
    client.force_login(organiser)
    page = main_words(client.get(reverse("event_feedback", args=[session.slug])))
    assert "3.3 of 5 stars, from 3 of the 4 people who came." in page
    assert "5 stars very good 1 4 stars good 1 3 stars okay 0 2 stars so-so 0 1 star not good 1" in page
    # The happiest first for what they liked, and the least happy first for what should be better.
    assert "What they liked The exercises 5 stars Branches make sense now 4 stars" in page
    assert "What should be better next time The room was too small 1 star A longer break 5 stars" in page
    for place in said:
        assert place.person.full_name not in page


def test_somebody_who_was_not_there_after_all_doesnt_count(session, said, organiser):
    untick(list_to_tick(session), said[2], by=organiser)
    how = how_it_was(session)
    assert (how.came, len(how.said), how.average) == (3, 2, "4.5") and [one.better for one in how.better] == ["A longer break"]


def test_the_qr_code_is_there_until_nobody_can_answer_any_more(client, session, asha, organiser):
    client.force_login(organiser)
    look = lambda: main_words(client.get(reverse("event_feedback", args=[session.slug])))  # noqa: E731
    assert f"/e/{session.slug}/how-was-it/" in look() and "Nobody answered" not in look()
    move(session, starts_at=timezone.now() - timedelta(days=16), ends_at=timezone.now() - timedelta(days=15))
    assert "/how-was-it/" not in look() and "Nobody answered" in look()


def test_only_whoever_runs_the_event_reads_them(client, session, asha, make_person, admin_user):
    volunteer = make_person()
    give_job(session, volunteer, Job.VOLUNTEER)
    for person, answer in ((volunteer, 403), (asha.person, 403), (admin_user, 200)):
        client.force_login(person)
        assert client.get(reverse("event_feedback", args=[session.slug])).status_code == answer
