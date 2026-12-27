"""Messages from the organisers of an event to its people: to whom, how one goes out, who reads it on the website, and what the
Emails page says about everything that went out."""

from datetime import timedelta

import pytest
from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from access.models import EventJob
from access.services import give_job
from events.models import Event
from judging.models import RoundOutcome
from mailer.models import OutboxEmail
from notices.groups import group_at, groups_of
from notices.models import Notice
from notices.selectors import messages_for, newest_for, went_out
from notices.services import NoticeError, change, delete, send, to_share, write
from registrations.services import cancel
from teams.services import join
from tests.mailbag import read_by, told
from tests.marking import make_round
from tests.reading import words
from tests.ticking import tick_here

pytestmark = pytest.mark.django_db
Job = EventJob.Job


@pytest.fixture
def pitching(make_event):
    return make_event(kind="pitching", title="Pitch Night", slug="pitch-night", venue="Main hall")


@pytest.fixture
def writer(pitching, make_person):
    """An organiser who may write emails, which an admin has to switch on."""
    person = make_person(full_name="Meera Nair")
    give_job(pitching, person, Job.ORGANISER, switches={"email_people": True})
    return person


@pytest.fixture
def asha(pitching, place_of):
    return place_of(pitching, "Asha Rao")


def message(event, to="everyone", **what) -> Notice:
    return write(event, None, **{"to_group": to, "subject": "Bring your laptop", "text": "And its charger.\nhttps://example.com/map", **what})


def names(event, key) -> list[str]:
    return [person.full_name for person in group_at(event, key).people]


# --- To whom ----------------------------------------------------------------------------------------


def test_the_people_of_an_event_in_groups(pitching, writer, asha, place_of, team_of, judge_at, make_person, organiser):
    rocket, ravi = team_of(pitching, "Ravi Kumar", "Rocket")
    lotus, neha = team_of(pitching, "Neha Joshi", "Lotus")
    kiran = place_of(pitching, "Kiran Das")
    join(kiran, rocket)
    judge_at(pitching, "Prof. Sita Verma")
    give_job(pitching, asha.person, Job.VOLUNTEER)
    first, final = make_round(pitching, "First pitch"), make_round(pitching, "Final")
    for team, goes_on in ((rocket, True), (lotus, False)):
        RoundOutcome.objects.create(round=first, team=team, advanced=goes_on, decided_by=organiser)
    tick_here(neha, by=organiser)
    left = place_of(pitching, "Imran Khan")
    cancel(left, by=left.person)

    assert [group.name for group in groups_of(pitching)] == [
        "everyone who has a place", "everyone who has a place or helps", "everyone who came", "the leader of each team", "everyone without a team",
        "the teams that go on after First pitch", "the teams that stop after First pitch", "everyone who helps", "the organisers",
        "the volunteers", "the judges"]
    everyone = ["Asha Rao", "Kiran Das", "Neha Joshi", "Ravi Kumar"]
    assert names(pitching, "everyone") == everyone
    assert names(pitching, "all") == ["Asha Rao", "Kiran Das", "Meera Nair", "Neha Joshi", "Prof. Sita Verma", "Ravi Kumar"]  # each once
    assert names(pitching, "came") == ["Neha Joshi"]
    assert names(pitching, "leaders") == ["Neha Joshi", "Ravi Kumar"]
    assert names(pitching, "no-team") == ["Asha Rao"]
    assert names(pitching, f"in-{first.pk}") == ["Kiran Das", "Ravi Kumar"] and names(pitching, f"out-{first.pk}") == ["Neha Joshi"]
    assert group_at(pitching, f"in-{final.pk}") is None  # nobody has decided anything about it yet
    assert names(pitching, "helpers") == ["Asha Rao", "Meera Nair", "Prof. Sita Verma"]
    assert names(pitching, "organisers") == ["Meera Nair"] and names(pitching, "volunteers") == ["Asha Rao"]
    assert names(pitching, "judges") == ["Prof. Sita Verma"]


def test_a_session_has_no_groups_about_teams_or_judges(make_event):
    assert [group.key for group in groups_of(make_event(kind="session"))] == ["everyone", "all", "came", "helpers", "organisers", "volunteers"]
    assert "mentors" in [group.key for group in groups_of(make_event(kind="hackathon"))]


# --- One message ------------------------------------------------------------------------------------


def test_a_message_goes_out_once(pitching, asha, place_of, make_person):
    ravi = place_of(pitching, "Ravi Kumar")
    ravi.person.email = None
    ravi.person.save()
    notice = message(pitching)
    assert not told() and not messages_for(pitching, asha.person)
    assert send(notice) == (2, 1)  # two read it on the website, one of them can be emailed
    assert told(notice.about) == {asha.person.email}
    assert send(notice) == (2, 0) and OutboxEmail.objects.count() == 1
    letter = OutboxEmail.objects.get()
    assert (letter.kind, letter.event, letter.no_use_after) == ("message", pitching, pitching.ends_at)
    assert letter.subject == f"[{settings.CLUB_NAME}] Bring your laptop: Pitch Night"
    assert "The organisers of Pitch Night write:\n\nAnd its charger.\nhttps://example.com/map" in letter.text_body
    assert '<a href="https://example.com/map"' in letter.html_body and f"See the event: {settings.SITE_URL}/e/pitch-night/" in letter.text_body
    for person in (asha.person, ravi.person):
        assert messages_for(pitching, person) == [notice]


def test_a_message_can_stay_on_the_website_alone(pitching, asha):
    notice = message(pitching, by_email=False)
    assert send(notice) == (1, 0) and not OutboxEmail.objects.exists()
    assert messages_for(pitching, asha.person) == [notice]
    assert [(letter.name, letter.message, letter.sent) for letter in went_out(pitching)] == [("Bring your laptop", notice, 0)]


def test_nothing_goes_out_from_a_draft_or_to_nobody(pitching, asha):
    with pytest.raises(NoticeError, match="Nobody is in this group"):
        send(message(pitching, "judges"))
    with pytest.raises(NoticeError, match="Nobody is in this group"):
        send(message(pitching, "in-999"))  # its round was deleted
    Event.objects.filter(pk=pitching.pk).update(status=Event.Status.DRAFT)
    with pytest.raises(NoticeError, match="isn't on the website yet"):
        send(message(pitching))
    assert not OutboxEmail.objects.exists() and not Notice.objects.sent()


def test_after_the_event_a_message_can_take_its_time(pitching, asha):
    Event.objects.filter(pk=pitching.pk).update(starts_at=timezone.now() - timedelta(hours=3), ends_at=timezone.now() - timedelta(hours=1))
    send(message(pitching))
    assert OutboxEmail.objects.get().no_use_after is None


def test_only_a_draft_can_be_changed(pitching, asha):
    notice = message(pitching)
    assert change(notice, subject="Bring a charger").subject == "Bring a charger"
    send(notice)
    assert change(notice, subject="Something else").subject == "Bring a charger"


def test_who_reads_a_message_goes_by_the_group_as_it_is_now(pitching, asha, place_of, judge_at, make_person, client):
    judge = judge_at(pitching).person
    to_everyone, to_judges = message(pitching), message(pitching, "judges", subject="Meet at 9")
    send(to_everyone)
    send(to_judges)
    late = place_of(pitching, "Ravi Kumar").person  # signs up after it went out
    assert messages_for(pitching, late) == messages_for(pitching, asha.person) == [to_everyone]
    assert messages_for(pitching, judge) == [to_judges] and messages_for(pitching, make_person()) == []
    cancel(asha, by=asha.person)
    assert messages_for(pitching, asha.person) == []
    page = reverse("event_detail", args=["pitch-night"])
    assert "From the organisers" not in words(client.get(page).content.decode())  # not signed in
    client.force_login(late)
    shown = client.get(page).content.decode()
    assert "From the organisers Bring your laptop" in words(shown) and '<a href="https://example.com/map"' in shown and "Meet at 9" not in shown
    Event.objects.filter(pk=pitching.pk).update(status=Event.Status.DRAFT)
    pitching.refresh_from_db()
    assert messages_for(pitching, late) == []


def test_a_deleted_message_is_gone_from_the_website_and_from_the_queue(pitching, asha, place_of):
    ravi, notice = place_of(pitching, "Ravi Kumar"), message(pitching)
    send(notice)
    OutboxEmail.objects.filter(person=ravi.person).update(status="sent")
    delete(notice)
    assert not told() and not messages_for(pitching, asha.person)
    letter, = went_out(pitching)
    assert (letter.name, letter.sent, letter.taken_back, letter.message) == ("A message that was deleted", 1, 1, None)


def test_the_words_for_a_chat(pitching):
    assert to_share(message(pitching)) == (
        f"*Pitch Night: Bring your laptop*\n\nAnd its charger.\nhttps://example.com/map\n\n{settings.SITE_URL}/e/pitch-night/")


# --- The newest one on My events ----------------------------------------------------------------------


def test_my_events_names_the_newest_message_once_for_each_event(pitching, asha, make_event, place_of, page_of):
    give_job(pitching, asha.person, Job.VOLUNTEER)  # so the event is there twice: on a card and as the next one
    other = make_event(title="Rust in Two Hours", starts_at=pitching.starts_at + timedelta(days=1), ends_at=pitching.ends_at + timedelta(days=1))
    for subject in ("Bring your laptop", "Come at 9"):
        send(message(pitching, subject=subject))
    Notice.objects.filter(subject="Bring your laptop").update(sent_at=timezone.now() - timedelta(hours=1))
    assert {event: notice.subject for event, notice in newest_for(asha.person, [pitching, other]).items()} == {pitching.pk: "Come at 9"}
    page = page_of(asha.person, "my_events")
    assert page.count('data-testid="newest"') == 1 and "The organisers wrote: Come at 9" in words(page) and "/e/pitch-night/#messages" in page
    Notice.objects.update(sent_at=timezone.now() - timedelta(days=15))
    assert newest_for(asha.person, [pitching]) == {} and 'data-testid="newest"' not in page_of(asha.person, "my_events")


def test_my_events_names_it_on_every_kind_of_line(pitching, asha, make_event, place_of, page_of):
    """The next event, another one that is coming, and one that is over."""
    now = timezone.now()
    past = make_event(title="Last Week", starts_at=now - timedelta(days=2, hours=2), ends_at=now - timedelta(days=2))
    later = make_event(title="Later", starts_at=pitching.starts_at + timedelta(days=1), ends_at=pitching.ends_at + timedelta(days=1))
    for event in (past, later):
        place = place_of(event, f"Asha at {event.title}")
        type(place).objects.filter(pk=place.pk).update(person=asha.person)
    for event in (past, pitching, later):
        send(message(event, subject=f"About {event.title}"))
    page = words(page_of(asha.person, "my_events"))
    for title in ("Last Week", "Pitch Night", "Later"):
        assert f"The organisers wrote: About {title}" in page


# --- The pages --------------------------------------------------------------------------------------


def test_writing_a_message_from_the_first_box_to_the_queue(pitching, writer, asha, page_of, client):
    assert "Emails No email went out yet." in words(page_of(writer, "event_home", "pitch-night"))
    page = words(page_of(writer, "event_emails", "pitch-night"))
    assert "Write to people" in page and "What went out Nothing yet." in page
    form = page_of(writer, "event_message_write", "pitch-night", query="?to=organisers")
    assert "Everyone who has a place (1)" in form and '<option value="organisers" selected>' in form and "The judges" not in form  # there are none
    sent = {"to_group": "everyone", "subject": "Bring your laptop", "text": "And its charger.", "by_email": "on"}
    assert "This field is required." in page_of(writer, "event_message_write", "pitch-night", send={**sent, "text": ""})
    page = words(page_of(writer, "event_message_write", "pitch-night", send=sent))
    assert "Not sent yet, written by Meera Nair." in page and "Hi Meera Nair," in page and "To everyone who has a place (1) Asha Rao" in page
    assert "Send it to 1 person?" in page and not told()
    notice = Notice.objects.get()
    assert "Not sent yet Bring your laptop For everyone who has a place" in words(page_of(writer, "event_emails", "pitch-night"))

    form = page_of(writer, "event_message_change", "pitch-night", notice.pk)
    assert '<option value="everyone" selected>' in form and "And its charger." in form
    page_of(writer, "event_message_change", "pitch-night", notice.pk, send={**sent, "to_group": "all", "text": "And a mouse."})
    notice.refresh_from_db()
    assert (notice.to_group, notice.text) == ("all", "And a mouse.")

    assert f"It is on its way to {writer.email}." in words(page_of(writer, "event_message_do", "pitch-night", notice.pk, send={"do": "try"}))
    assert told() == {writer.email} and Notice.objects.drafts().exists()
    page = words(page_of(writer, "event_message_do", "pitch-night", notice.pk, send={"do": "send"}))
    assert "It is on the event's page now, for 2 people. The emails go out in the next minutes." in page
    assert "Everyone who has a place or helps can read it there: 2 people." in page and "Open WhatsApp with it" in page
    assert told(notice.about) == {writer.email, asha.person.email} and "And a mouse." in read_by(asha.person)
    assert page_of(writer, "event_message_change", "pitch-night", notice.pk) == 404  # people have read it like this
    assert "Bring your laptop" in words(page_of(writer, "event_emails", "pitch-night"))
    page = words(page_of(writer, "event_letter", "pitch-night", notice.about))
    assert "2 waiting" in page and "Asha Rao Waiting" in page and "Don't send the 2 that wait" in page
    page_of(writer, "event_message_do", "pitch-night", notice.pk, send={"do": "delete"})
    assert not Notice.objects.exists() and not told(notice.about)


def test_a_message_can_be_written_before_anybody_is_there(pitching, writer, place_of, page_of):
    """The one for the judges stays the one for the judges, also when the last judge is gone again."""
    form = page_of(writer, "event_message_write", "pitch-night")
    assert "Everyone who has a place (0)" in form and "The volunteers" not in form
    notice = message(pitching, "judges")
    assert '<option value="judges" selected>The judges (0)</option>' in page_of(writer, "event_message_change", "pitch-night", notice.pk)
    page = page_of(writer, "event_message", "pitch-night", notice.pk)
    assert 'value="send"' not in page and "Nobody" in words(page)


def test_a_message_from_a_draft_event_waits(pitching, writer, asha, page_of):
    Event.objects.filter(pk=pitching.pk).update(status=Event.Status.DRAFT)
    assert "This event is not on the website yet, so nobody gets an email." in words(page_of(writer, "event_emails", "pitch-night"))
    notice = message(pitching)
    page = page_of(writer, "event_message", "pitch-night", notice.pk)
    assert "You can send it once the event is on the website" in words(page) and 'value="send"' not in page and 'value="try"' in page
    assert "The event isn't on the website yet, so nobody hears of it." in words(
        page_of(writer, "event_message_do", "pitch-night", notice.pk, send={"do": "send"}))


def test_someone_without_an_address_only_reads_it_on_the_website(pitching, writer, asha, place_of, page_of):
    ravi = place_of(pitching, "Ravi Kumar").person
    ravi.email = None
    ravi.save()
    notice = message(pitching)
    assert "by email to the 1 who have an address on the website" in words(page_of(writer, "event_message", "pitch-night", notice.pk))
    assert "for 2 people. 1 of them has no email address here." in words(
        page_of(writer, "event_message_do", "pitch-night", notice.pk, send={"do": "send"}))
    writer.email = None
    writer.save()
    assert "The website doesn't know your email address." in words(
        page_of(writer, "event_message_do", "pitch-night", notice.pk, send={"do": "try"}))


def test_only_for_whoever_may_write_emails_at_this_event(pitching, writer, asha, make_event, make_person, admin_user, organiser, page_of):
    """An admin may, and an organiser for whom it is switched on. Nobody else, and nobody at another event."""
    give_job(pitching, organiser, Job.ORGANISER)
    volunteer, notice = make_person(), message(pitching)
    make_event(slug="talk")
    give_job(pitching, volunteer, Job.VOLUNTEER)
    pages = [("event_emails",), ("event_message_write",), ("event_message", notice.pk), ("event_message_change", notice.pk), ("event_letter_ready", "jobs")]
    for person in (organiser, volunteer, asha.person, make_person()):
        for name, *args in pages:
            assert page_of(person, name, "pitch-night", *args) in (403, 404), name
        for name, *args in (("event_message_do", notice.pk), ("event_letter_by_itself",)):
            assert page_of(person, name, "pitch-night", *args, send={"do": "send", "rule": "day_before", "on": "0"}) in (403, 404)
        assert reverse("event_emails", args=["pitch-night"]) not in str(page_of(person, "event_home", "pitch-night"))
    for person in (writer, admin_user):
        for name, *args in pages:
            assert isinstance(page_of(person, name, "pitch-night", *args), str), name
    assert page_of(writer, "event_emails", "talk") in (403, 404)
    assert page_of(admin_user, "event_message", "talk", notice.pk) == 404 and not told()


def test_the_emails_about_signing_in_are_found_there_too(pitching, writer, make_event, admin_user, organiser, page_of):
    """Whoever sees a link may open it. Passwords go out by an admin, and by an organiser who may make them for the judges."""
    hackathon, session = make_event(kind="hackathon", slug="hack-week"), make_event(kind="session", slug="talk")
    give_job(hackathon, organiser, Job.ORGANISER, switches={"email_people": True, "make_logins": True})
    give_job(session, organiser, Job.ORGANISER, switches={"email_people": True})
    pages = {"how to sign in": ["hackathon_invites"], **{who: ["hackathon_login_details", who] for who in ("students", "faculty", "people")}}
    for person, slug, links in (
        (admin_user, "hack-week", ["how to sign in", "students", "faculty", "people"]), (admin_user, "pitch-night", ["students", "faculty", "people"]),
        (organiser, "hack-week", ["how to sign in", "faculty"]), (writer, "pitch-night", []), (admin_user, "talk", []), (organiser, "talk", []),
    ):
        page = page_of(person, "event_emails", slug)
        assert ("Help with signing in" in page) == bool(links), slug
        for name, (address, *who) in pages.items():
            assert (f'href="{reverse(address, args=[slug, *who])}"' in page) == (name in links), (slug, name)
            assert name not in links or isinstance(page_of(person, address, slug, *who), str), (slug, name)


# --- What went out ----------------------------------------------------------------------------------


def test_what_became_of_the_emails(pitching, writer, asha, place_of, page_of):
    """Which ones didn't go out, and what can be done about them."""
    people = {name: place_of(pitching, name).person for name in ("Ravi Kumar", "Neha Joshi", "Kiran Das")}
    notice = message(pitching)
    send(notice)
    emails = OutboxEmail.objects.filter(about=notice.about)
    emails.filter(person=asha.person).update(status="sent", sent_at=timezone.now())
    emails.filter(person=people["Ravi Kumar"]).update(status="failed", last_error="SMTPError: no such address")
    letter, = went_out(pitching)
    assert (letter.sent, letter.waiting, letter.failed, letter.can_stop, letter.can_try_again) == (1, 2, 1, 2, 1)
    assert "Emails 1 email went out. 1 didn't." in words(page_of(writer, "event_home", "pitch-night"))
    page = page_of(writer, "event_letter", "pitch-night", notice.about)
    assert f"Ravi Kumar {people['Ravi Kumar'].email} Didn't go out" in words(page) and asha.person.email not in page  # only where it matters
    assert reverse("participant", args=["pitch-night", asha.pk]) in page
    assert "1 person gets it after all." in words(page_of(writer, "event_letter", "pitch-night", notice.about, send={"do": "again"}))
    assert "3 of them will not go out." in words(page_of(writer, "event_letter", "pitch-night", notice.about, send={"do": "stop"}))
    letter, = went_out(pitching)
    assert (letter.sent, letter.waiting, letter.taken_back, letter.can_stop) == (1, 0, 3, 0)
    assert page_of(writer, "event_letter", "pitch-night", "message-999") == 404


def test_what_can_not_be_sent_again(pitching, asha):
    """An email that came too late, and one with a password in it: people get a new one of those."""
    late = {"no_use_after": timezone.now() - timedelta(hours=1), "last_error": "Not sent in time"}
    for about, kind, more in (("before", "reminder", late), ("login", "login", {}), ("signed-up", "confirmation", {})):
        OutboxEmail.objects.create(to_email=asha.person.email, person=asha.person, subject="…", kind=kind, status="failed", event=pitching, about=about, **more)
    assert {letter.name: letter.can_try_again for letter in went_out(pitching)} == {
        "The day before": 0, "Login details": 0, "You're registered": 1}
    assert [email.came_too_late for email in OutboxEmail.objects.order_by("pk")] == [True, False, False]


def test_the_emails_of_one_person_stand_on_their_page(pitching, writer, asha, organiser, page_of):
    give_job(pitching, organiser, Job.ORGANISER)
    send(message(pitching))
    OutboxEmail.objects.create(to_email=asha.person.email, person=asha.person, subject="Your code", kind="code")
    page = words(page_of(writer, "participant", "pitch-night", asha.pk))
    assert "Emails about this event Bring your laptop: Pitch Night Waiting" in page and "Your code" not in page
    assert "Emails about this event" not in words(page_of(organiser, "participant", "pitch-night", asha.pk))
