"""The emails that the website writes for the organisers: who still has to get each one, what stands in it, and that nobody gets
the same one twice."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from access.models import EventJob
from access.services import give_job
from certificates.services import give_out
from events.models import Event, Question
from feedback.services import say
from judging.allocation import set_volunteer_rooms
from mailer.models import OutboxEmail
from notices.letters import LETTERS
from notices.selectors import to_send, who_waits
from notices.services import send_ready, stop
from registrations.services import cancel, save_answers
from results.services import choose, show
from teams import ideas
from teams.models import Problem, Room
from teams.services import join, set_mentor, set_rules
from tests.mailbag import read_by, told
from tests.marking import give, give_marks, make_round
from tests.reading import words
from tests.ticking import tick_here
from times.services import give_times, move_from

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


def waiting(event, key) -> list[str]:
    """Who still has to get this letter."""
    return sorted(to.person.full_name for to in LETTERS[key](event).still_to_go())


def send(event, key, note="") -> int:
    letter = LETTERS[key](event)
    return send_ready(letter, letter.still_to_go(), note)


def says(event, key) -> str:
    return who_waits(event, key).says


def move(event, **to) -> Event:
    Event.objects.filter(pk=event.pk).update(**to)
    return Event.objects.get(pk=event.pk)


def ask(event) -> None:
    """Everyone who takes part has to answer a question."""
    event.blocks = [*event.blocks, "questions"]
    event.save()
    Question.objects.create(event=event, key="food", label="Veg or non-veg?", required=True)


# --- For every letter --------------------------------------------------------------------------------


def test_nobody_gets_the_same_one_twice(pitching, place_of):
    ravi = place_of(pitching, "Ravi Kumar").person
    assert says(pitching, "added") == "1 person hasn't heard that they have a place."
    assert send(pitching, "added") == 1 and told("added") == {ravi.email}
    assert who_waits(pitching, "added") is None and send(pitching, "added") == 0
    place_of(pitching, "Neha Joshi")
    assert waiting(pitching, "added") == ["Neha Joshi"]
    assert OutboxEmail.objects.get().no_use_after is None  # a place is a place, also later


def test_whoever_has_no_address_or_no_account_any_more_is_left_out(pitching, place_of):
    for name, change in (("Asha Rao", {"email": None}), ("Kiran Das", {"is_active": False}), ("Ravi Kumar", {})):
        person = place_of(pitching, name).person
        type(person).objects.filter(pk=person.pk).update(**change)
    assert waiting(pitching, "added") == waiting(pitching, "before") == ["Ravi Kumar"]


@pytest.mark.parametrize("status", [Event.Status.DRAFT, Event.Status.CANCELLED])
def test_nobody_waits_for_an_event_that_is_not_on(pitching, place_of, status):
    place_of(pitching, "Ravi Kumar")
    assert [ready.letter.key for ready in to_send(pitching)] == ["added", "no-team", "ideas"][:2]
    assert to_send(move(pitching, status=status)) == []


def test_a_reminder_goes_once_a_day(pitching, place_of, monkeypatch):
    ravi, now = place_of(pitching, "Ravi Kumar").person, timezone.now()
    assert send(pitching, "no-team") == 1 and waiting(pitching, "no-team") == []
    monkeypatch.setattr(timezone, "now", lambda: now + timedelta(days=1))
    assert send(pitching, "no-team") == 1
    # The one of yesterday was still waiting. It says nothing that the new one doesn't say, so it is taken back.
    assert list(OutboxEmail.objects.order_by("pk").values_list("status", flat=True)) == ["cancelled", "queued"] and told() == {ravi.email}


def test_one_that_was_stopped_can_go_out_after_all(pitching, place_of):
    """Such as one with a mistake in the organisers' own line."""
    ravi, neha = (place_of(pitching, name).person for name in ("Ravi Kumar", "Neha Joshi"))
    send(pitching, "no-team", "Meet at 9 PM.")
    OutboxEmail.objects.filter(person=ravi).update(status="sent")
    assert stop(pitching, "no-team") == 1 and waiting(pitching, "no-team") == ["Neha Joshi"]
    assert send(pitching, "no-team", "Meet at 9 AM.") == 1 and "Meet at 9 AM." in read_by(neha)


# --- Before an event --------------------------------------------------------------------------------


def test_who_was_added_and_never_heard(pitching, place_of, make_event, make_person, organiser):
    """Whoever is on a sheet while the event is a draft hears of it when the organisers press the button."""
    asha, ravi = place_of(pitching, "Asha Rao"), place_of(pitching, "Ravi Kumar")
    OutboxEmail.objects.create(to_email=ravi.person.email, person=ravi.person, subject="Sign in", event=pitching, about="invite")
    left = place_of(pitching, "Imran Khan")
    cancel(left, by=organiser)
    assert waiting(pitching, "added") == ["Asha Rao"]  # Ravi has read how to sign in, which says the same
    assert send(pitching, "added", "Bring your laptop.") == 1
    letter = read_by(asha.person)
    assert "You've been added to Pitch Night\n" in letter and "\n\nBring your laptop.\n\nWhen: " in letter and "Where: Main hall" in letter
    asha.refresh_from_db()
    assert asha.added_email_at and OutboxEmail.objects.get(person=asha.person).kind == "confirmation"
    hackathon = make_event(kind="hackathon")
    place_of(hackathon, "Kiran Das")
    assert waiting(hackathon, "added") == []  # it has a page for its invites


def test_what_everyone_who_helps_does_there(pitching, writer, judge_at, team_of, make_person, organiser):
    sita, volunteer = judge_at(pitching, "Prof. Sita Verma"), make_person(full_name="Vikram Shah")
    give_job(pitching, volunteer, Job.VOLUNTEER)
    give_job(pitching, sita.person, Job.ORGANISER)
    (rocket, _), (lotus, _) = team_of(pitching, "Asha Rao", "Rocket"), team_of(pitching, "Ravi Kumar", "Lotus")
    final = make_round(pitching, "Final", opens_at=pitching.starts_at, closes_at=pitching.ends_at)
    give(sita, final, rocket)
    assert waiting(pitching, "jobs") == ["Meera Nair", "Prof. Sita Verma", "Vikram Shah"]
    assert send(pitching, "jobs") == 3
    assert "What you do at Pitch Night" in read_by(volunteer) and "You are: a volunteer\nWhen: " in read_by(volunteer)
    assert "You are: a judge and an organiser" in read_by(sita.person) and "10:00 AM to 1:00 PM: Rocket" in read_by(sita.person)
    assert waiting(pitching, "jobs") == []
    give(sita, final, lotus)
    assert waiting(pitching, "jobs") == ["Prof. Sita Verma"]  # there is something new for one of them
    assert says(pitching, "jobs") == "1 person who helps hasn't heard what they do here, or what is new about it."
    send(pitching, "jobs")
    assert ": Lotus and Rocket" in read_by(sita.person)  # and the first one, which still waited, was taken back


def test_mentors_and_volunteers_read_their_teams_and_rooms(make_event, make_person, team_of):
    hackathon = make_event(kind="hackathon", title="Hack Week")
    mentor, volunteer = make_person(full_name="Prof. Dev"), make_person(full_name="Vikram Shah")
    job, _ = give_job(hackathon, volunteer, Job.VOLUNTEER)
    set_volunteer_rooms(job, [Room.objects.create(event=hackathon, name=name) for name in ("R206", "R207")])
    for name, team_name in (("Asha Rao", "Rocket"), ("Ravi Kumar", "Lotus")):
        set_mentor(team_of(hackathon, name, team_name)[0], mentor)
    send(hackathon, "jobs")
    assert "You are: a mentor\nThe teams you help: Lotus and Rocket" in read_by(mentor)
    assert "You are: a volunteer\nYour rooms: R206, R207" in read_by(volunteer)


def test_who_still_has_a_question_to_answer(pitching, place_of):
    asha, ravi = place_of(pitching, "Asha Rao"), place_of(pitching, "Ravi Kumar")
    assert waiting(pitching, "answers") == []
    ask(pitching)
    save_answers(asha, {"food": "Veg"})
    assert waiting(pitching, "answers") == ["Ravi Kumar"] and says(pitching, "answers") == "1 person still has questions to answer."
    send(pitching, "answers")
    assert "The organisers have 1 question for you." in read_by(ravi.person) and "/signin/code/?next=/e/pitch-night/answers/" in read_by(ravi.person)


def test_who_has_no_team_yet(pitching, place_of, team_of):
    team_of(pitching, "Asha Rao", "Rocket")
    ravi = place_of(pitching, "Ravi Kumar").person
    set_rules(pitching, smallest=2, largest=4)
    assert waiting(pitching, "no-team") == ["Ravi Kumar"] and says(pitching, "no-team") == "1 person isn't in a team yet."
    send(pitching, "no-team")
    assert "in teams of 2 to 4, and you're not in one yet." in read_by(ravi)
    set_rules(pitching, people_make_teams=False)
    assert LETTERS["no-team"](pitching).is_for_now() is False  # only the organisers can change that now


def test_which_teams_still_have_something_to_send_in(pitching, team_of, place_of):
    """One email for each team, to whoever leads it, with what is left."""
    (rocket, asha), (_, ravi) = team_of(pitching, "Asha Rao", "Rocket"), team_of(pitching, "Ravi Kumar", "Lotus")
    join(place_of(pitching, "Kiran Das"), rocket)
    assert waiting(pitching, "ideas") == ["Asha Rao", "Ravi Kumar"] and says(pitching, "ideas") == "2 teams still have to send in an idea."
    water = Problem.objects.create(event=pitching, title="Water", position=1)
    assert says(pitching, "ideas") == "2 teams still have to pick a problem statement or send in an idea."
    ideas.pick(asha, water)
    ideas.send_idea(ravi, title="Clean water", words="A filter", links={})
    set_rules(pitching, ideas_until=pitching.starts_at - timedelta(days=1))
    assert send(pitching, "ideas") == 2
    assert "Don't forget your idea: Pitch Night\n" in read_by(asha.person) and "Rocket still has to send in an idea for Pitch Night." in read_by(asha.person)
    assert "Don't forget to pick a problem statement: Pitch Night\n" in read_by(ravi.person) and "Lotus still has to pick a problem statement for" in read_by(ravi.person)
    assert "You get this for your whole team. Please tell the others." in read_by(ravi.person)
    assert {email.no_use_after for email in OutboxEmail.objects.all()} == {pitching.starts_at - timedelta(days=1)}
    set_rules(pitching, ideas_until=timezone.now() - timedelta(minutes=1))
    assert not LETTERS["ideas"](pitching).is_for_now()


def test_a_hackathon_asks_for_projects_and_links_once_it_has_started(make_event, team_of):
    hackathon = make_event(kind="hackathon", title="Hack Week")
    (_, asha), (_, ravi) = team_of(hackathon, "Asha Rao", "Rocket"), team_of(hackathon, "Ravi Kumar", "Lotus")
    assert waiting(hackathon, "ideas") == []
    hackathon = move(hackathon, starts_at=timezone.now() - timedelta(hours=2), ends_at=timezone.now() + timedelta(hours=22))
    assert says(hackathon, "ideas") == "2 teams still have to send in a project."
    ravi.refresh_from_db()
    ideas.send_idea(ravi, title="Clean water", words="", links={"code_link": "https://example.com/code"})
    assert says(hackathon, "ideas") == "2 teams still have to send in a project or add a link."
    send(hackathon, "ideas")
    assert "Don't forget your project: Hack Week" in read_by(asha.person) and "Rocket still has to send in a project for Hack Week." in read_by(asha.person)
    assert "Lotus still has to add the link to a short video for Hack Week." in read_by(ravi.person)
    assert LETTERS["ideas"](hackathon).name == "Don't forget your project"


def test_when_a_team_is_on_and_again_when_that_changes(pitching, team_of, place_of):
    rocket, asha = team_of(pitching, "Asha Rao", "Rocket")
    team_of(pitching, "Ravi Kumar", "Lotus")
    join(place_of(pitching, "Kiran Das"), rocket)
    final = make_round(pitching, "Final", opens_at=pitching.starts_at, closes_at=pitching.ends_at)
    assert waiting(pitching, "times") == []
    first, second = sorted(give_times(pitching, final, start=pitching.starts_at, minutes=10, places=["Stage"]), key=lambda own: own.starts_at)
    assert waiting(pitching, "times") == ["Asha Rao", "Kiran Das", "Ravi Kumar"]
    assert says(pitching, "times") == "3 people haven't heard when their team is on, or that it is on at another time."
    send(pitching, "times")
    theirs = {first.team: "10:00 AM", second.team: "10:10 AM"}
    letter = read_by(asha.person)
    assert f"Your team is on at {theirs[rocket]}: Pitch Night\n" in letter and "This is when your team is on in Final at Pitch Night." in letter
    assert "Team: Rocket\nWhen: " in letter and "for 10 minutes\nWhere: Stage" in letter
    assert waiting(pitching, "times") == []
    move_from(second, 5)
    late = sorted(member.registration.person.full_name for member in second.team.members.all())
    assert waiting(pitching, "times") == late
    send(pitching, "times")
    for member in second.team.members.all():
        assert "Your team is on at 10:15 AM" in read_by(member.registration.person)
    assert OutboxEmail.objects.filter(status="queued").count() == 3  # nobody has an old and a new time waiting


# --- The day before ---------------------------------------------------------------------------------


def test_the_day_before_says_everything_for_the_day(pitching, writer, team_of, place_of):
    rocket, asha = team_of(pitching, "Asha Rao", "Rocket")
    neha = place_of(pitching, "Neha Joshi")
    ask(pitching)
    save_answers(neha, {"food": "Veg"})
    final = make_round(pitching, "Final", opens_at=pitching.starts_at, closes_at=pitching.ends_at)
    give_times(pitching, final, start=pitching.starts_at, minutes=10, places=["Stage"])
    give_job(pitching, neha.person, Job.VOLUNTEER)
    assert send(pitching, "before") == 3
    day = pitching.starts_at.strftime("%A")

    letter = read_by(asha.person)
    assert f"Pitch Night is on {day} " in letter and "See you there!" in letter and "Where: Main hall" in letter
    assert "Team: Rocket\nMembers: Asha Rao\nYour team is on: " in letter and "10:00 AM, Stage\nStill to do: Send in an idea, until " in letter
    assert "The organisers have 1 question for you." in letter and "Can't come? Then please " in letter

    letter = read_by(neha.person)
    assert "You are: a volunteer" in letter and "Team:" not in letter and "question for you" not in letter
    assert "Still to do: Find a team on the website, or start one" in letter
    assert "Can't come? Then please give your place back on the website." in letter

    letter = read_by(writer)
    assert "Thank you for helping!" in letter and "You are: an organiser" in letter and "Can't come?" not in letter
    assert {email.no_use_after for email in OutboxEmail.objects.all()} == {pitching.starts_at}


def test_the_day_before_goes_out_again_when_the_event_has_another_day(pitching, place_of):
    place_of(pitching, "Asha Rao")
    assert send(pitching, "before") == 1 and waiting(pitching, "before") == []
    later = move(pitching, starts_at=pitching.starts_at + timedelta(days=1), ends_at=pitching.ends_at + timedelta(days=1))
    assert waiting(later, "before") == ["Asha Rao"]
    assert waiting(move(pitching, starts_at=timezone.now() - timedelta(minutes=1)), "before") == []


# --- While the judges give marks, and after ----------------------------------------------------------


def test_which_judges_still_have_teams_to_mark(pitching, judge_at, team_of):
    sita, dev = judge_at(pitching, "Prof. Sita Verma"), judge_at(pitching, "Prof. Dev Mehta")
    rocket, lotus, comet = (team_of(pitching, f"Leader of {name}", name)[0] for name in ("Rocket", "Lotus", "Comet"))
    pitch = make_round(pitching, "First pitch")
    sheets, (dev_sheet,) = give(sita, pitch, rocket, lotus, comet), give(dev, pitch, rocket)
    give_marks(sheets[0])
    give_marks(sheets[1], submit=False)  # stars, and not handed in
    assert says(pitching, "marks") == "2 judges still have teams to mark."
    give_marks(dev_sheet)
    assert waiting(pitching, "marks") == ["Prof. Sita Verma"]
    send(pitching, "marks")
    letter = read_by(sita.person)
    assert "In First pitch of Pitch Night you still have 2 teams to mark: Comet and Lotus. It is open until " in letter and "Give marks: " in letter
    assert OutboxEmail.objects.get().no_use_after == pitch.closes_at
    pitch.closes_at = timezone.now() - timedelta(minutes=1)
    pitch.save()
    assert waiting(pitching, "marks") == []


def test_the_winners_hear_it_once_everyone_can_see_it(pitching, team_of, place_of, organiser, admin_user):
    rocket, asha = team_of(pitching, "Asha Rao", "Rocket")
    join(kiran := place_of(pitching, "Kiran Das"), rocket)
    choose(pitching, [("1st place", [asha, kiran]), ("Best speaker", [kiran])], by=organiser)
    assert waiting(pitching, "winners") == []
    show(pitching, by=admin_user)
    assert says(pitching, "winners") == "2 winners haven't got an email about it." and send(pitching, "winners") == 2
    assert "You won! Pitch Night\n" in read_by(asha.person) and "Your team Rocket won 1st place at Pitch Night. Congratulations!" in read_by(asha.person)
    assert "won 1st place and " in read_by(kiran.person) and "won Best speaker at Pitch Night" in read_by(kiran.person)
    long_ago = timezone.now() - timedelta(days=31)
    assert not LETTERS["winners"](move(pitching, starts_at=long_ago - timedelta(hours=3), ends_at=long_ago)).is_for_now()


def test_everyone_who_came_is_asked_how_it_was(make_event, place_of, organiser):
    ends = timezone.now() - timedelta(hours=1)
    session = make_event(kind="session", title="Git in Two Hours", starts_at=ends - timedelta(hours=2), ends_at=ends)
    asha, ravi, _ = (place_of(session, name) for name in ("Asha Rao", "Ravi Kumar", "Didn't Come"))
    for place in (asha, ravi):
        tick_here(place, by=organiser)
    say(ravi, stars=5)
    assert waiting(session, "how-was-it") == ["Asha Rao"] and says(session, "how-was-it") == "1 person who came hasn't said how it was."
    send(session, "how-was-it")
    assert "How was it? Git in Two Hours\n" in read_by(asha.person) and "without your name" in read_by(asha.person)
    assert OutboxEmail.objects.get().no_use_after > timezone.now() + timedelta(days=12)


def test_certificates_that_are_ready(certificates_are_ready, pitching, team_of, organiser):
    ends = timezone.now() - timedelta(hours=1)
    pitching = move(pitching, starts_at=ends - timedelta(hours=2), ends_at=ends)
    _, asha = team_of(pitching, "Asha Rao", "Rocket")
    tick_here(asha, by=organiser)
    assert waiting(pitching, "certificate") == []
    give_out(pitching, by=organiser)
    assert says(pitching, "certificate") == "1 person hasn't heard that their certificate is ready."
    send(pitching, "certificate")
    assert "Your certificate of Pitch Night is ready." in read_by(asha.person)


def test_nobody_hears_of_a_certificate_while_they_are_coming_soon(pitching):
    assert not LETTERS["certificate"](pitching).is_for_now()


# --- The pages --------------------------------------------------------------------------------------


def test_an_organiser_looks_at_a_letter_and_sends_it_with_a_line(pitching, writer, place_of, page_of):
    asha, ravi = (place_of(pitching, name).person for name in ("Asha Rao", "Ravi Kumar"))
    page = page_of(writer, "event_emails", "pitch-night")
    assert "Ready to send" in page and "2 people haven&#x27;t heard that they have a place." in page and page.count('data-testid="ready"') == 3
    assert "No email went out yet. 3 are ready for you to send." in words(page_of(writer, "event_home", "pitch-night"))
    page = words(page_of(writer, "event_letter_ready", "pitch-night", "added"))
    assert "How it arrives for Asha Rao" in page and "Who gets it (2)" in page and "Send it to 2 people" in page
    page = words(page_of(writer, "event_letter_ready", "pitch-night", "added", send={"do": "look", "note": "Bring your laptop."}))
    assert "Bring your laptop. When" in page and not told()
    page = words(page_of(writer, "event_letter_ready", "pitch-night", "added", send={"do": "send", "note": "Bring your laptop."}))
    assert "2 people get it. The emails go out in the next minutes." in page and told("added") == {asha.email, ravi.email}
    assert "You've been added" in page  # in the list of what went out
    assert "Bring your laptop." in read_by(asha)
    page = words(page_of(writer, "event_letter_ready", "pitch-night", "added"))
    assert "Nobody waits for this one now." in page and "Send it to" not in page
    assert "Nobody waits for this one any more." in words(page_of(writer, "event_letter_ready", "pitch-night", "added", send={"do": "send"}))
    assert page_of(writer, "event_letter_ready", "pitch-night", "love") == 404 and len(told()) == 2


def test_each_page_says_who_still_waits_for_its_letter(pitching, writer, team_of, place_of, organiser, page_of):
    """Only to whoever may write emails."""
    give_job(pitching, organiser, Job.ORGANISER)
    team_of(pitching, "Asha Rao", "Rocket")
    place_of(pitching, "Ravi Kumar")
    for name, hint, key in (
        ("participants", "2 people haven't heard that they have a place. Tell them", "added"),
        ("event_people", "2 people who help haven't heard what they do here", "jobs"),
        ("event_teams", "1 person isn't in a team yet. Remind them", "no-team"),
        ("event_ideas", "1 team still has to send in an idea. Remind them", "ideas"),
    ):
        page = page_of(writer, name, "pitch-night")
        assert hint in words(page) and reverse("event_letter_ready", args=["pitch-night", key]) in page, name
        assert 'data-testid="letter-hint"' not in str(page_of(organiser, name, "pitch-night")), name
