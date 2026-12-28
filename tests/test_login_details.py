"""Emailing login details (temporary passwords) from a hackathon's Faculty and Students pages, and keeping count."""

import re

import pytest
from django.contrib.auth.hashers import PBKDF2PasswordHasher
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from access.services import change_job, give_job
from mailer.models import OutboxEmail
from mailer.services import LOGIN_BODY_REMOVED, send_pending
from people.logins import login_states
from people.models import Person
from people.services import issue_temp_password
from registrations.services import register
from teams.services import join
from tests.reading import main_words

PASSWORD = "Correct-Horse-Battery-9"


@pytest.fixture
def hack(make_event):
    return make_event(title="Login Hack", kind="hackathon")


def faculty(event, name, **kw):
    person = Person.objects.create_user(email=f"{name.lower()}@kluniversity.in", full_name=f"Dr. {name}", **kw)
    give_job(event, person, "judge")
    return person


def url(event, who):
    return reverse("event_login_details", args=[event.slug, who])


def login_emails(person=None):
    qs = OutboxEmail.objects.filter(kind=OutboxEmail.Kind.LOGIN)
    return qs.filter(person=person) if person else qs


def sent_password(capture, client, *args, **kwargs):
    """Post, run the on-commit sends, and return the temporary passwords in the emails sent."""
    before = len(mail.outbox)
    with capture(execute=True):
        response = client.post(*args, **kwargs)
    return response, [re.search(r"Temporary password: (\S+)", m.body).group(1) for m in mail.outbox[before:]]


def test_send_to_everyone_then_only_the_remaining(client, hack, admin_user, django_capture_on_commit_callbacks):
    a, _ = faculty(hack, "A"), faculty(hack, "B")
    client.force_login(admin_user)
    page = client.get(reverse("event_people", args=[hack.slug])).content.decode()
    assert url(hack, "faculty") in page and page.count("Email login</button>") == 2 and page.count("Login details: Not sent") == 2
    confirm = client.get(url(hack, "faculty")).content.decode()
    assert "Nobody has been sent one yet." in confirm and "Send to all 2" in confirm

    response, passwords = sent_password(django_capture_on_commit_callbacks, client, url(hack, "faculty"), {"scope": "remaining"})
    assert response["Location"] == reverse("event_people", args=[hack.slug]) and len(passwords) == 2
    email = login_emails(a).get()
    assert email.status == OutboxEmail.Status.SENT and email.text_body == LOGIN_BODY_REMOVED  # the password isn't kept
    assert "login details" in email.subject

    # A third faculty member is added; the page now says who already has theirs.
    c = faculty(hack, "C")
    confirm = client.get(url(hack, "faculty")).content.decode()
    assert "2 of 3 already have their login details" in confirm and "Send to the 1 without" in confirm and "Send to all 3" in confirm
    _, passwords = sent_password(django_capture_on_commit_callbacks, client, url(hack, "faculty"), {"scope": "remaining"})
    assert len(passwords) == 1 and login_emails(c).count() == 1 and login_emails(a).count() == 1

    # The emailed password works once, and must be changed straight away.
    client.logout()
    response = client.post(reverse("signin"), {"login": "c@kluniversity.in", "password": passwords[0]})
    assert response["Location"].startswith(reverse("password_change"))
    client.post(reverse("password_change"), {"password": PASSWORD})
    c.refresh_from_db()
    assert login_states([c])[c.pk].code == "own_password"


def test_send_to_all_again_replaces_passwords(client, hack, admin_user, django_capture_on_commit_callbacks):
    a = faculty(hack, "A")
    client.force_login(admin_user)
    _, first = sent_password(django_capture_on_commit_callbacks, client, url(hack, "faculty"), {"scope": "remaining"})
    OutboxEmail.objects.update(created_at=OutboxEmail.objects.first().created_at.replace(year=2020))  # not a double-click
    _, second = sent_password(django_capture_on_commit_callbacks, client, url(hack, "faculty"), {"scope": "all"})
    assert len(second) == 1 and first != second
    a.refresh_from_db()
    assert not a.check_password(first[0]) and a.check_password(second[0])
    state = login_states([a])[a.pk]
    assert state.code == "sent" and state.times_sent == 2
    assert "(2 times)" in client.get(url(hack, "faculty")).content.decode()


def test_one_person_from_the_list_and_no_double_send(client, hack, admin_user, django_capture_on_commit_callbacks):
    a, b = faculty(hack, "A"), faculty(hack, "B")
    client.force_login(admin_user)
    _, passwords = sent_password(django_capture_on_commit_callbacks, client, url(hack, "faculty"), {"person": a.pk})
    assert len(passwords) == 1 and login_emails(a).count() == 1 and not login_emails(b).exists()
    # A double-click moments later sends nothing more, so the emailed password stays the right one.
    _, again = sent_password(django_capture_on_commit_callbacks, client, url(hack, "faculty"), {"person": a.pk}, follow=True)
    assert again == [] and login_emails(a).count() == 1
    a.refresh_from_db()
    assert a.check_password(passwords[0])
    page = client.get(reverse("event_people", args=[hack.slug])).content.decode()
    assert "Email again" in page and "already has login details" in page  # a confirm before resending


def test_remaining_skips_own_passwords_and_people_without_email(client, hack, admin_user, django_capture_on_commit_callbacks):
    own = faculty(hack, "Own")
    own.set_password(PASSWORD)
    own.save()
    no_email = Person.objects.create_user(email=None, full_name="Dr. Nomail", employee_id="KLF1")
    give_job(hack, no_email, "judge")
    fresh = faculty(hack, "Fresh")
    client.force_login(admin_user)
    confirm = client.get(url(hack, "faculty")).content.decode()
    assert "1 has set their own password" in confirm and "Send to the 1 without" in confirm
    _, passwords = sent_password(django_capture_on_commit_callbacks, client, url(hack, "faculty"), {"scope": "remaining"})
    assert len(passwords) == 1 and login_emails(fresh).exists() and not login_emails(own).exists()
    own.refresh_from_db()
    assert own.check_password(PASSWORD)


def test_students_get_login_details_and_only_admins_send_them(client, hack, organiser, admin_user, make_person, django_capture_on_commit_callbacks):
    s1, s2 = make_person(email="s1@kluniversity.in"), make_person(email="s2@kluniversity.in")
    for s in (s1, s2):
        register(event=hack, person=s)
    give_job(hack, organiser, "organiser", switches={"make_logins": True})
    client.force_login(organiser)
    assert client.get(url(hack, "students")).status_code == 403
    assert "Email login details" not in client.get(reverse("participants", args=[hack.slug])).content.decode()

    client.force_login(admin_user)
    _, passwords = sent_password(django_capture_on_commit_callbacks, client, url(hack, "students"), {"scope": "remaining"})
    assert len(passwords) == 2
    assert reverse("own_team", args=[hack.slug]) in mail.outbox[-1].body
    assert client.get(url(hack, "students")).content.decode().count("Sent ") >= 2


def test_organisers_send_only_to_plain_faculty_and_never_to_themselves(client, hack, make_event, organiser, admin_user, django_capture_on_commit_callbacks):
    plain, bigger = faculty(hack, "Plain"), faculty(hack, "Bigger")
    give_job(make_event(), bigger, "organiser")
    row, _ = give_job(hack, organiser, "organiser")
    client.force_login(organiser)
    assert client.get(url(hack, "faculty")).status_code == 403
    change_job(row, switches={"make_logins": True})
    confirm = client.get(url(hack, "faculty")).content.decode()
    assert "bigger role" in confirm
    _, passwords = sent_password(django_capture_on_commit_callbacks, client, url(hack, "faculty"), {"scope": "all"})
    assert len(passwords) == 1 and login_emails(plain).exists() and not login_emails(bigger).exists()
    assert client.post(url(hack, "faculty"), {"person": bigger.pk}).status_code == 404

    # An admin who is also faculty never resets their own password from here.
    give_job(hack, admin_user, "judge")
    client.force_login(admin_user)
    assert "change your own password from your profile" in client.get(url(hack, "faculty")).content.decode()
    client.post(url(hack, "faculty"), {"scope": "all"})
    assert not login_emails(admin_user).exists()


def test_login_details_are_never_resent_as_copies_from_the_outbox(client, hack, admin_user, django_capture_on_commit_callbacks):
    faculty(hack, "A")
    client.force_login(admin_user)
    sent_password(django_capture_on_commit_callbacks, client, url(hack, "faculty"), {"scope": "remaining"})
    client.post(reverse("admin_email", args=[login_emails().get().pk]), {"do": "again"})
    assert login_emails().count() == 1


# --- Only the leaders of the teams ---------------------------------------------------------------


@pytest.fixture
def teams(hack, team_of, place_of):
    """Asha leads the Rockets with Ravi and Meena, Kabir is alone in a team, and Noor is in none. Returns their places by first name."""
    rockets, asha = team_of(hack, "Asha Rao", "Rockets")
    _, kabir = team_of(hack, "Kabir Das", "Comets")
    others = {name: place_of(hack, name) for name in ("Ravi Kumar", "Meena Iyer", "Noor Khan")}
    join(others["Ravi Kumar"], rockets)
    join(others["Meena Iyer"], rockets)
    return {"asha": asha, "kabir": kabir, "ravi": others["Ravi Kumar"], "meena": others["Meena Iyer"], "noor": others["Noor Khan"]}


def test_one_email_for_each_team_and_its_leader_tells_the_others(client, hack, teams, admin_user, django_capture_on_commit_callbacks):
    client.force_login(admin_user)
    page = client.get(url(hack, "students"))
    assert "Login details of the team leaders" in main_words(page) and "The leader of each team 2 Everyone 5" in main_words(page)
    assert "1 person is in no team, so no leader tells them. See who" in main_words(page) and "Send to all 2" in main_words(page)
    _, passwords = sent_password(django_capture_on_commit_callbacks, client, url(hack, "students"), {"scope": "remaining"})
    texts = {message.to[0]: " ".join(message.body.split()) for message in mail.outbox}
    assert set(texts) == {teams["asha"].person.email, teams["kabir"].person.email} and len(passwords) == 2
    assert ("Only you get this email for Rockets, so please tell Meena Iyer and Ravi Kumar. They can sign in too: the first time, they type their "
            "own KL email at ") in texts[teams["asha"].person.email]
    assert "Only you" not in texts[teams["kabir"].person.email]  # there is nobody else to tell


def test_everyone_stays_as_a_second_button(client, hack, teams, admin_user, django_capture_on_commit_callbacks):
    client.force_login(admin_user)
    everyone = url(hack, "students") + "?show=everyone"
    page = main_words(client.get(everyone))
    assert "Login details of the people who take part" in page and "Send to all 5" in page and "no leader tells them" not in page
    _, passwords = sent_password(django_capture_on_commit_callbacks, client, everyone, {"scope": "remaining"})
    assert len(passwords) == 5 and not any("Only you" in message.body for message in mail.outbox)


def test_many_emails_leave_the_page_to_the_worker(client, hack, make_person, admin_user, django_capture_on_commit_callbacks):
    for _ in range(6):
        register(event=hack, person=make_person())
    client.force_login(admin_user)
    _, passwords = sent_password(django_capture_on_commit_callbacks, client, url(hack, "students"), {"scope": "remaining"})
    assert passwords == [] and login_emails().filter(status=OutboxEmail.Status.QUEUED).count() == 6
    send_pending()
    assert login_emails().filter(status=OutboxEmail.Status.SENT).count() == 6


def test_a_temporary_password_is_quick_to_make_and_stored_again_at_the_first_sign_in(client, make_person):
    def rounds():
        return int(Person.objects.get(pk=person.pk).password.split("$")[1])

    person = make_person(email="asha@example.com")
    password = issue_temp_password(person, timezone.now() + timezone.timedelta(days=1))
    assert rounds() == 20_000 and not person.check_password(password.lower())
    client.post(reverse("signin"), {"login": "asha@example.com", "password": password})
    assert rounds() == PBKDF2PasswordHasher.iterations
    client.post(reverse("password_change"), {"password": PASSWORD})
    assert rounds() == PBKDF2PasswordHasher.iterations and Person.objects.get(pk=person.pk).check_password(PASSWORD)
