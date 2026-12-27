"""The emails that an event sends by itself: what is due at which moment, to whom, and how the organisers switch them off."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from access.models import EventJob
from access.services import give_job
from events.models import Event
from mailer.models import OutboxEmail
from notices.before import DayBefore
from notices.clock import send_what_is_due
from notices.selectors import by_themselves
from notices.services import stop, switch
from ops.management.commands.run_worker import Command
from registrations.models import Registration
from teams import ideas
from teams.services import set_rules
from tests.mailbag import read_by, told
from tests.reading import words
from tests.ticking import tick_here

pytestmark = pytest.mark.django_db
Job = EventJob.Job


@pytest.fixture
def pitching(make_event):
    """In three days, from 10 AM to 1 PM."""
    return make_event(kind="pitching", title="Pitch Night", slug="pitch-night", venue="Main hall")


@pytest.fixture
def writer(pitching, make_person):
    """An organiser who may write emails, which an admin has to switch on."""
    person = make_person(full_name="Meera Nair")
    give_job(pitching, person, Job.ORGANISER, switches={"email_people": True})
    return person


@pytest.fixture
def at(monkeypatch):
    """What goes out by itself at this moment: at(event.starts_at, days=-1, hour=17)."""

    def look(moment, *, days=0, **clock):
        moment, emails = timezone.localtime(moment).replace(**{"second": 0, **clock}) + timedelta(days=days), OutboxEmail.objects.order_by("-pk")
        monkeypatch.setattr(timezone, "now", lambda: moment)
        queued = send_what_is_due()
        OutboxEmail.objects.filter(pk__in=emails[:queued].values("pk")).update(created_at=moment)  # the queue goes by the real clock
        return queued

    return look


def move(event, **to) -> Event:
    Event.objects.filter(pk=event.pk).update(**to)
    return Event.objects.get(pk=event.pk)


# --- The day before ---------------------------------------------------------------------------------


def test_the_day_before_at_five(pitching, writer, place_of, at):
    asha = place_of(pitching, "Asha Rao").person
    assert at(pitching.starts_at, days=-1, hour=16, minute=59) == 0
    assert at(pitching.starts_at, days=-1, hour=17) == 2 and told("before") == {asha.email, writer.email}
    assert at(pitching.starts_at, days=-1, hour=17, minute=1) == 0
    assert at(pitching.starts_at) == 0 and OutboxEmail.objects.count() == 2


def test_whoever_comes_in_after_that_moment_has_just_read_it(pitching, writer, place_of, make_person, at):
    asha, ravi, helper = place_of(pitching, "Asha Rao"), place_of(pitching, "Ravi Kumar"), make_person()
    give_job(pitching, ravi.person, Job.VOLUNTEER)  # who has helped for days, and signs up in the evening
    give_job(pitching, helper, Job.VOLUNTEER)
    evening = pitching.starts_at - timedelta(hours=16)  # 6 PM
    Registration.objects.filter(pk__in=[asha.pk, ravi.pk]).update(created_at=evening)
    EventJob.objects.filter(person=helper).update(created_at=evening)
    assert at(evening, hour=20) == 2 and told() == {writer.email, ravi.person.email}


def test_an_event_that_is_made_on_the_same_day_sends_no_reminder(make_event, organiser, place_of, at):
    now = timezone.now()
    today = make_event(starts_at=now + timedelta(minutes=5), ends_at=now + timedelta(hours=2))
    give_job(today, organiser, Job.ORGANISER)
    place_of(today, "Asha Rao")
    assert at(now + timedelta(minutes=1)) == 0


@pytest.mark.parametrize("status", [Event.Status.DRAFT, Event.Status.CANCELLED])
def test_nothing_goes_out_for_an_event_that_is_not_on(pitching, place_of, at, status):
    place_of(pitching, "Asha Rao")
    move(pitching, status=status)
    assert at(pitching.starts_at, days=-1, hour=17) == 0
    move(pitching, status=Event.Status.PUBLISHED)
    assert at(pitching.starts_at, days=-1, hour=21) == 1  # on the website again in time


def test_an_event_that_moves_says_it_again(pitching, place_of, at):
    place_of(pitching, "Asha Rao")
    assert at(pitching.starts_at, days=-1, hour=17) == 1
    move(pitching, starts_at=pitching.starts_at + timedelta(days=2), ends_at=pitching.ends_at + timedelta(days=2))
    assert at(pitching.starts_at, days=-1, hour=18) == 0
    assert at(pitching.starts_at, days=1, hour=17) == 1


def test_a_big_event_starts_some_days_earlier(pitching, place_of, at, monkeypatch):
    """So many people don't fit into the emails of one day. Whoever signs up after that is reminded a day later."""
    monkeypatch.setattr("notices.before.for_many_a_day", lambda: 2)
    pitching = move(pitching, starts_at=pitching.starts_at + timedelta(days=3), ends_at=pitching.ends_at + timedelta(days=3))
    for n in range(4):
        place_of(pitching, f"Person {n}")
    late = place_of(pitching, "Asha Rao")
    Registration.objects.filter(pk=late.pk).update(created_at=pitching.starts_at - timedelta(days=2))  # at 10 AM
    assert at(pitching.starts_at, days=-3, hour=16) == 0 and at(pitching.starts_at, days=-3, hour=17) == 4
    assert at(pitching.starts_at, days=-1, hour=9) == 0 and at(pitching.starts_at, days=-1, hour=10) == 1
    assert told("before") >= {late.person.email} and at(pitching.starts_at, days=-1, hour=17) == 0


# --- Before the last moment for ideas ----------------------------------------------------------------


def test_the_evening_before_the_last_moment(pitching, team_of, at):
    team_of(pitching, "Asha Rao", "Rocket")
    _, ravi = team_of(pitching, "Ravi Kumar", "Lotus")
    last = pitching.starts_at - timedelta(days=1)
    set_rules(pitching, ideas_until=last)
    ideas.send_idea(ravi, title="Clean water", words="A filter", link="")
    assert at(last, days=-1, hour=16) == 0
    assert at(last, days=-1, hour=17) == 1 and OutboxEmail.objects.get().about == "ideas"
    assert "Rocket still has to send in an idea" in OutboxEmail.objects.get().text_body
    assert at(last, days=-1, hour=22) == 0 and at(last, hour=0, minute=1) == 0  # once is enough, also on the next day


def test_not_twice_in_the_same_evening(pitching, team_of, at):
    """Where the last moment is on the day of the event, the letter of the evening before says what is left."""
    _, asha = team_of(pitching, "Asha Rao", "Rocket")
    set_rules(pitching, ideas_until=pitching.starts_at)
    assert [one.letter.key for one in by_themselves(pitching)] == ["before"]
    assert at(pitching.starts_at, days=-1, hour=17) == 1 and "Still to do: Send in an idea, until " in read_by(asha.person)


# --- The morning after -------------------------------------------------------------------------------


def test_how_was_it_the_morning_after(make_event, place_of, organiser, at):
    session = make_event(kind="session", title="Git in Two Hours")
    asha, ravi, _ = (place_of(session, name) for name in ("Asha Rao", "Ravi Kumar", "Didn't Come"))
    at(session.starts_at)
    OutboxEmail.objects.all().delete()
    tick_here(asha, by=organiser)
    assert at(session.ends_at, days=1, hour=9, minute=59) == 0
    assert at(session.ends_at, days=1, hour=10) == 1 and told("how-was-it") == {asha.person.email}
    tick_here(ravi, by=organiser)  # the paper list comes a day late
    assert at(session.ends_at, days=1, hour=11) == 1 and told("how-was-it") == {asha.person.email, ravi.person.email}
    tick_here(place_of(session, "Kiran Das"), by=organiser)
    assert at(session.ends_at, days=1, hour=22, minute=1) == 0  # not at night, and not any more after that


def test_only_where_people_are_asked(pitching, place_of, organiser, at):
    at(pitching.starts_at)
    tick_here(place_of(pitching, "Asha Rao"), by=organiser)
    assert at(pitching.ends_at, days=1, hour=10) == 0


# --- The switches ------------------------------------------------------------------------------------


def test_switched_off_it_stays_at_home(pitching, place_of, at):
    place_of(pitching, "Asha Rao")
    switch(pitching, day_before=False)
    assert at(pitching.starts_at, days=-1, hour=17) == 0
    switch(pitching, day_before=True)
    assert at(pitching.starts_at, days=-1, hour=18) == 1


def test_a_hackathon_sends_nothing_until_its_organisers_want_it(make_event, place_of, at):
    hackathon = make_event(kind="hackathon", title="Hack Week")
    place_of(hackathon, "Asha Rao")
    assert at(hackathon.starts_at, days=-1, hour=17) == 0
    switch(hackathon, day_before=True)
    assert not hackathon.email_rules.last_moment and at(hackathon.starts_at, days=-1, hour=18) == 1


def test_an_organiser_reads_when_it_goes_out_and_switches_it_off(pitching, writer, place_of, page_of, at):
    asha, eve = place_of(pitching, "Asha Rao").person, timezone.localtime(pitching.starts_at) - timedelta(days=1)
    set_rules(pitching, ideas_until=pitching.starts_at - timedelta(days=1))
    page = page_of(writer, "event_emails", "pitch-night")
    assert page.count('data-testid="by-itself"') == 2
    assert f"The day before Goes out on {eve:%a} {eve.day} {eve:%b}, 5:00 PM, to everyone who has a place or helps. Switch it off" in words(page)
    looks = words(page_of(writer, "event_letter_ready", "pitch-night", "before"))
    assert "Goes out on " in looks and "How it arrives for Asha Rao" in looks and "Whoever gets it now doesn't get it again then." in looks

    page = words(page_of(writer, "event_letter_by_itself", "pitch-night", send={"rule": "day_before", "on": "0"}))
    assert '"The day before" does not go out by itself any more.' in page and "The day before Off It would go out on " in page
    assert at(pitching.starts_at, days=-1, hour=17) == 0
    assert "Switched on, it goes out right away" in words(page_of(writer, "event_emails", "pitch-night"))
    page = words(page_of(writer, "event_letter_by_itself", "pitch-night", send={"rule": "day_before", "on": "1"}))
    assert '"The day before" goes out by itself now.' in page and "It went out on " in page
    assert at(pitching.starts_at, days=-1, hour=17, minute=5) == 2 and asha.email in told("before")
    assert page_of(writer, "event_letter_by_itself", "pitch-night", send={"rule": "written_by", "on": "1"}) == 404


def test_a_letter_that_an_organiser_sent_doesnt_go_out_again(pitching, writer, place_of, page_of, at):
    place_of(pitching, "Asha Rao")
    page_of(writer, "event_letter_ready", "pitch-night", "before", send={"do": "send", "note": "Bring your laptop."})
    assert len(told("before")) == 2 and at(pitching.starts_at, days=-1, hour=17) == 0


def test_what_an_organiser_stopped_stays_stopped(pitching, place_of, at):
    place_of(pitching, "Asha Rao")
    assert at(pitching.starts_at, days=-1, hour=17) == 1 and stop(pitching, "before") == 1
    assert at(pitching.starts_at, days=-1, hour=17, minute=1) == 0 and not told()


# --- The clock itself --------------------------------------------------------------------------------


def test_a_fault_at_one_event_does_not_stop_the_others(pitching, make_event, place_of, at, monkeypatch, caplog):
    other = make_event(title="Rust in Two Hours")
    for event in (pitching, other):
        place_of(event, f"Somebody at {event.title}")
    everyone = DayBefore.everyone
    monkeypatch.setattr(DayBefore, "everyone", lambda self: 1 / 0 if self.event == pitching else everyone(self))
    assert at(pitching.starts_at, days=-1, hour=17) == 1
    assert OutboxEmail.objects.get().event == other and "The emails of Pitch Night didn't go out" in caplog.text


def test_the_worker_looks_once_a_minute(pitching, place_of, monkeypatch):
    now, worker = timezone.localtime(pitching.starts_at).replace(hour=16, minute=59, second=30) - timedelta(days=1), Command()
    place_of(pitching, "Asha Rao")
    worker.letters_from = now
    for seconds, queued in ((0, 0), (45, 0), (60, 1), (65, 1)):
        monkeypatch.setattr(timezone, "now", lambda moment=now + timedelta(seconds=seconds): moment)
        worker._maybe_letters()
        assert OutboxEmail.objects.count() == queued, seconds


def test_a_scheduler_can_do_it_where_there_is_no_worker(pitching, place_of, settings, client, monkeypatch):
    settings.OPS_TICK_TOKEN = "secret-token"
    place_of(pitching, "Asha Rao")
    evening = timezone.localtime(pitching.starts_at).replace(hour=17) - timedelta(days=1)
    monkeypatch.setattr(timezone, "now", lambda: evening)
    assert client.post(reverse("ops_tick"), headers={"X-Tick-Token": "wrong"}).status_code == 403 and not OutboxEmail.objects.exists()
    assert client.post(reverse("ops_tick"), headers={"X-Tick-Token": "secret-token"}).json() == {"emails_tried": 1, "queued": 0}
