"""The admins' own start page: what waits for them, whether everything works, what is on, and the pages that look after the website."""

import re
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from access.models import FacultyRequest
from access.services import change_job, give_job
from admins.running import checks
from admins.waiting import waiting_for
from attendance.models import ChangeRequest
from attendance.services import decide, list_to_tick
from events.models import Event
from judging.models import RoundOutcome
from judging.services import close_round_now
from mailer.models import OutboxEmail
from ops.models import BackupRun, Heartbeat, SiteSettings
from ops.selectors import WORKER
from results.services import choose, show
from tests.marking import give, give_marks, make_round
from tests.reading import words

pytestmark = pytest.mark.django_db
HOUR, DAY = timedelta(hours=1), timedelta(days=1)


@pytest.fixture(autouse=True)
def worker_runs():
    """As it does on the server."""
    return Heartbeat.objects.create(program=WORKER)


def titles(person) -> list[str]:
    return [line.title for line in waiting_for(person)]


def check(title) -> tuple[str, str]:
    return next((check.state, check.says) for check in checks() if check.title == title)


def emails(count, status="sent", **details):
    now = timezone.now()
    OutboxEmail.objects.bulk_create(OutboxEmail(**{
        "to_email": "a@example.com", "subject": "Hello", "text_body": "x", "status": status, "sent_at": now if status == "sent" else None,
        "created_at": now, **details}) for _ in range(count))


# --- What waits for an admin ----------------------------------------------------------------------


@pytest.fixture
def sprint(make_event, organiser, judge_at, team_of):
    """An ideathon after its first round, with the marks of the only team, and with another round to come."""
    event, now = make_event(kind="ideathon", title="Idea Sprint"), timezone.now()
    first = make_round(event, "First look")
    make_round(event, "Final", opens_at=now + 5 * HOUR, closes_at=now + 6 * HOUR)
    team, _ = team_of(event, "Asha Rao", "Rocket")
    give_marks(give(judge_at(event), first, team)[0])
    close_round_now(first)
    return event


@pytest.fixture
def asked_change(event, place_of, organiser):
    return ChangeRequest.objects.create(list=list_to_tick(event), registration=place_of(event, "Kiran Das"), kind="late", want_here=True, requested_by=organiser)


def test_everything_that_waits_has_a_line_until_it_is_done(page_of, admin_user, organiser, make_event, make_person, sprint, asked_change, place_of):
    draft = make_event(kind="pitching", title="Pitch Night", status=Event.Status.DRAFT, asked_at=timezone.now(), asked_by=organiser)
    quiz = make_event(title="Quiz")
    choose(quiz, [("1st place", [place_of(quiz, "Ravi Kumar")])], by=organiser)
    FacultyRequest.objects.create(person=make_person(), full_name="Dr. Kavya", employee_id="E1", department="CSE", designation="AP", phone="9000000000")
    first = sprint.rounds.first()
    assert [(line.title, line.url) for line in waiting_for(admin_user)] == [
        ("Idea Sprint", reverse("event_who_goes_on", args=[sprint.slug, first.pk])), ("Pitch Day", reverse("classroom_lists", args=[asked_change.list.event.slug])),
        ("Pitch Night", reverse("event_check", args=[draft.slug])), ("Quiz", reverse("event_winners", args=[quiz.slug])),
        ("Faculty requests", reverse("faculty_requests"))]
    page = words(page_of(admin_user, "admin_home"))
    for said in ("Waiting for you (5)", "First look is over. Which teams go on to Final?", "1 change in who came, asked for today", "Organiser One asks for your yes.",
                 "The winners are chosen. Look at them once more", "Dr. Kavya asks to be faculty."):
        assert said in page, said

    RoundOutcome.objects.create(round=first, team=sprint.teams.get(), advanced=True, decided_by=admin_user)
    decide(asked_change, True, by=admin_user)
    Event.objects.filter(pk=draft.pk).update(asked_at=None)
    show(quiz, by=admin_user)
    FacultyRequest.objects.update(status=FacultyRequest.Status.APPROVED)
    assert titles(admin_user) == [] and "Nothing waits for you." in words(page_of(admin_user, "admin_home"))


def test_who_goes_on_is_asked_only_when_there_is_something_to_decide(admin_user, sprint):
    first, final = sprint.rounds.all()
    assert titles(admin_user) == ["Idea Sprint"]
    first.assignments.update(submitted_at=None)
    assert titles(admin_user) == []  # nobody has marked anything
    first.assignments.update(submitted_at=timezone.now())
    sprint.rounds.filter(pk=final.pk).update(opens_at=timezone.now() - HOUR / 2)
    assert titles(admin_user) == []  # the next round has begun with everyone
    sprint.rounds.filter(pk=final.pk).update(opens_at=timezone.now() + HOUR)
    Event.objects.filter(pk=sprint.pk).update(status=Event.Status.CANCELLED)
    assert titles(admin_user) == []


def test_a_mark_sheet_is_asked_of_the_admins_when_no_organiser_may_make_it(admin_user, make_event, organiser):
    event = make_event(kind="ideathon", title="Idea Sprint", starts_at=timezone.now() + DAY, ends_at=timezone.now() + 2 * DAY)
    job, _ = give_job(event, organiser, "organiser", switches={"edit_rounds": False})
    first, final = (event.rounds.create(name=name, position=n) for n, name in enumerate(("First look", "Final"), start=1))
    [line] = waiting_for(admin_user)
    assert line.says == "First look and Final have no mark sheet yet, so the judges can't give marks."
    assert line.url == reverse("event_round", args=[event.slug, first.pk])
    first.criteria.create(label="Idea", max_marks=10)
    assert waiting_for(admin_user)[0].says.startswith("Final has no mark sheet yet") and waiting_for(admin_user)[0].url.endswith(f"/{final.pk}/")
    change_job(job, switches={"edit_rounds": True})
    assert titles(admin_user) == []  # the organiser makes it
    change_job(job, switches={"edit_rounds": False})
    Event.objects.filter(pk=event.pk).update(status=Event.Status.DRAFT)
    assert titles(admin_user) == []  # and nobody needs it before the event is on the website


def test_winners_are_looked_at_by_somebody_else(admin_user, superuser, event, place_of):
    choose(event, [("1st place", [place_of(event, "Asha Rao")])], by=admin_user)
    assert titles(admin_user) == [] and titles(superuser) == ["Pitch Day"]


def test_many_faculty_requests_stand_in_one_line(admin_user, make_person):
    said = []
    for name in ("Asha", "Bala", "Chitra", "Dev", "Esha"):
        FacultyRequest.objects.create(person=make_person(), full_name=name, employee_id=name, department="CSE", designation="AP", phone="9000000000")
        said.append(waiting_for(admin_user)[0].says)
    assert said[0] == "Asha asks to be faculty." and said[2] == "Asha, Bala and Chitra ask to be faculty." and said[4] == "Asha, Bala and 3 more ask to be faculty."


# --- Whether everything works ---------------------------------------------------------------------


def test_the_check_of_the_emails(settings):
    settings.MAIL_DAILY_CAP, settings.MAIL_CODE_RESERVE = 10, 3
    emails(6)
    assert check("Emails") == ("fine", "6 of 10 went out in the last 24 hours.")
    emails(1)
    assert check("Emails") == ("wrong", "7 of 10 emails of a day are used. What is left is kept for codes.")
    emails(2, status="failed")
    emails(1, status="failed", created_at=timezone.now() - 8 * DAY)  # nobody can do anything about it any more
    emails(1, status="queued", created_at=timezone.now() - HOUR)
    assert check("Emails") == ("wrong", "2 didn't go out this week and 1 wait for too long.")
    emails(3)
    assert check("Emails") == ("wrong", "All 10 emails of a day are used. Until some of them are a day old, nobody new can get a code.")


def test_the_check_of_the_worker(worker_runs):
    assert check("Background work") == ("fine", "Emails and reminders go out by themselves.")
    Heartbeat.objects.update(seen_at=timezone.now() - DAY)
    state, says = check("Background work")
    assert state == "wrong" and says.startswith("No reminder has gone out by itself since ") and "the worker on the server isn't running" in says
    worker_runs.delete()
    assert check("Background work")[1].startswith("No reminder has gone out by itself yet")


def test_the_check_of_the_backups(settings):
    assert check("Backups") == ("note", "Switched off on the server. There is none yet.")
    settings.BACKUP_RCLONE_REMOTES, settings.BACKUP_AGE_RECIPIENT, settings.BACKUP_INTERVAL_MINUTES = ["s3:backups"], "age1", 60
    assert check("Backups") == ("wrong", "There is none yet.")
    good = BackupRun.objects.create(ok=True)
    BackupRun.objects.create(ok=False, error="No space left")
    assert check("Backups")[0] == "fine"
    BackupRun.objects.filter(pk=good.pk).update(started_at=timezone.now() - DAY)
    assert check("Backups")[0] == "wrong"


def test_the_check_of_the_switches():
    assert check("Switches") == ("fine", "Everything is as usual.")
    SiteSettings.objects.update_or_create(defaults={"email_paused": True, "registration_open": False})
    assert check("Switches") == ("note", "Not as usual: nobody can sign up for events and emails are paused.")


def test_what_went_on_in_the_last_hour(page_of, admin_user, place_of, event):
    place_of(event, "Asha Rao")
    emails(2, kind="code")
    BackupRun.objects.create(ok=False, error="No space left")
    page = words(page_of(admin_user, "admin_running"))
    for said in ("New accounts 3", "Codes asked for 2", "New places at events 1", "People marked as here 0", "No space left Didn't work", "Last seen"):
        assert said in page, said


# --- The page and the menu ------------------------------------------------------------------------


def test_the_menu_says_how_many_things_need_an_admin(page_of, admin_user, organiser, asked_change):
    def number(person):
        found = re.search(r'data-testid="menu-admin">(.*?)</a>', page_of(person, "event_list"), re.S)
        return found and words(found[1])

    def on_a_phone(person):
        """The number next to the button that opens the menu: one tap to what waits."""
        found = re.search(r'menu-waiting" href="/admin/">(.*?)</a>', page_of(person, "event_list"), re.S)
        return found and words(found[1])

    assert number(admin_user) == "Admin 1 thing needs a look" and number(organiser) is None
    assert on_a_phone(admin_user) == "1 thing needs a look" and on_a_phone(organiser) is None
    emails(1, status="failed")
    assert number(admin_user) == "Admin 2 things need a look"
    page = words(page_of(admin_user, "admin_home"))
    assert "Waiting for you (1)" in page and "1 thing needs a look" in page
    OutboxEmail.objects.all().delete()
    decide(asked_change, False, by=admin_user)
    assert number(admin_user) == "Admin" and on_a_phone(admin_user) is None
    assert "Everything works" in words(page_of(admin_user, "admin_home"))


def test_the_events_of_the_next_seven_days(page_of, admin_user, make_event):
    now = timezone.now()
    for title, starts_at, status in (("Goes on", now - HOUR, "published"), ("Soon", now + 2 * DAY, "published"), ("Still a draft", now + 6 * DAY, "draft"),
                                     ("Called off", now + 2 * DAY, "cancelled"), ("Later", now + 8 * DAY, "published"), ("Over", now - 2 * DAY, "published")):
        make_event(title=title, starts_at=starts_at, ends_at=starts_at + 3 * HOUR, status=status)
    week = page_of(admin_user, "admin_home").split('id="this-week"')[1].split("</section>")[0]
    assert re.findall(r"<strong>([^<]+)</strong>", week) == ["Goes on", "Soon", "Still a draft"]


def test_every_page_that_looks_after_the_website_opens(client, page_of, admin_user, superuser):
    def ways(person):
        return re.findall(r'class="way" href="([^"]+)"', page_of(person, "admin_home"))

    assert ways(superuser) == [*ways(admin_user), reverse("admin:index")]  # only main admins do repairs
    for person in (admin_user, superuser):
        for url in ways(person):
            assert client.get(url).status_code == 200, url


def test_nobody_but_admins_opens_them(client, page_of, organiser, event, make_person):
    volunteer = make_person()
    give_job(event, volunteer, "volunteer")
    pages = ("admin_home", "admin_running", "admin_changes", "admin_emails", "admin_switches", "admin_sql", "admin_people")
    for person in (organiser, volunteer, make_person()):
        assert [page_of(person, name) for name in pages] == [403] * len(pages)
    client.logout()
    for name in pages:
        assert client.get(reverse(name))["Location"] == f"{reverse('signin')}?next={reverse(name)}", name
