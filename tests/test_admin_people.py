"""The admins' pages about people: finding somebody, adding and correcting them, helping them sign in, and saying who else is an admin.
And the forms at a hackathon, where the same clashes of emails and IDs can come up."""

import re
from datetime import timedelta

import pytest
from django.core import mail
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from access.services import give_job
from admins.forms import PersonForm
from mailer.models import OutboxEmail
from people.accounts import Level, give_level, level_of
from people.models import Person
from people.services import has_own_password, save_password
from registrations.services import register
from teams.models import Room, Team
from tests.reading import words


def filled(person, **changes) -> dict:
    """What the page with somebody's details sends when only these boxes are changed."""
    return {name: getattr(person, name) or "" for name in PersonForm.Meta.fields} | changes


def names(page) -> list[str]:
    return re.findall(r'data-testid="person">.*?class="tick-name">([^<]*)<', page, re.S)


# --- Finding and adding ---------------------------------------------------------------------------


def test_everybody_is_on_one_page_in_lists(page_of, admin_user, organiser, event, make_person):
    make_person(full_name="Asha Rao", student_id="2300011111")
    make_person(full_name="Dr. Kavya", kind="faculty", employee_id="KLF100")
    make_person(full_name="Gone Away", is_active=False)
    make_person(full_name="", student_id="2300099999", email=None)  # typed at an event, not signed in yet
    page = page_of(admin_user, "admin_people")
    for tab in ("Everyone 6", "Students 5", "Faculty 1", "Admins 1", "Organisers 1", "Switched off 1"):
        assert tab in words(page), tab
    assert names(page) == ["Admin Example", "Asha Rao", "Dr. Kavya", "Gone Away", "Organiser One", "2300099999"]
    for show, found in {"admins": ["Admin Example"], "organisers": ["Organiser One"], "off": ["Gone Away"], "faculty": ["Dr. Kavya"], "nonsense": names(page)}.items():
        assert names(page_of(admin_user, "admin_people", query=f"?show={show}")) == found, show
    assert names(page_of(admin_user, "admin_people", query="?q=klf100")) == ["Dr. Kavya"]
    page = page_of(admin_user, "admin_people", query="?q=Neha")
    assert 'Nobody found for "Neha"' in words(page) and reverse("admin_person_add") + "?q=Neha" in page


def test_only_admins_open_these_pages(page_of, client, organiser, event, make_person):
    asha = make_person()
    for person in (organiser, asha):
        for name, args in (("admin_people", []), ("admin_person_add", []), *((name, [asha.pk]) for name in (
                "admin_person", "admin_person_details", "admin_person_level"))):
            assert page_of(person, name, *args) == 403, name
        assert page_of(person, "admin_person_do", asha.pk, send={"do": "off"}) == 403
    client.logout()
    assert client.get(reverse("admin_people"))["Location"].startswith(reverse("signin"))


def test_someone_is_added_once(page_of, admin_user):
    def add(**boxes):
        return words(page_of(admin_user, "admin_person_add", send={"kind": "student", "name": "Asha Rao", "id_number": "", "email": "", "phone": "", **boxes}))

    page = add(id_number="2300011111")
    assert "Asha Rao has an account now." in page and "They can sign in" in page
    asha = Person.objects.get(student_id="2300011111")
    assert (asha.kind, asha.email) == ("student", "2300011111@kluniversity.in")
    assert "Asha Rao was here already. This is their account." in add(name="A. Rao", id_number="2300011111")
    assert "Dr. Kavya has an account now." in add(kind="faculty", name="Dr. Kavya", id_number="KLF100", email="kavya@example.com")
    kavya = Person.objects.get(employee_id="KLF100")
    assert (kavya.kind, kavya.email) == ("faculty", "kavya@example.com")
    assert "These details belong to different people" in add(id_number="2300011111", email="kavya@example.com")
    assert "This field is required." in add(name="Nobody")
    assert Person.objects.exclude(pk=admin_user.pk).count() == 2
    assert 'value="2300033333"' in page_of(admin_user, "admin_person_add", query="?q=2300033333")  # what they searched for is typed already


def test_one_page_says_what_there_is_to_know_about_somebody(page_of, admin_user, make_person, event, make_event):
    asha = make_person(full_name="Asha Rao", email="asha@example.com", student_id="2300011111")
    volunteer_at = make_event(title="Pitch Night")
    give_job(volunteer_at, asha, "volunteer")
    place = register(event=event, person=asha)[0]
    for n in range(7):
        OutboxEmail.objects.create(to_email="asha@example.com", person=asha, subject=f"Letter {n}", text_body="x")
    page = page_of(admin_user, "admin_person", asha.pk)
    text = words(page)
    for said in ("Asha Rao", "KL ID 2300011111", "They have never signed in.", "Pitch Night", "Volunteer", "Has a place", "Letter 6", "All emails to them", "Not an admin"):
        assert said in text, said
    assert "Letter 1 " not in text and reverse("event_people", args=[volunteer_at.slug]) in page and reverse("participant", args=[event.slug, place.pk]) in page
    assert reverse("admin_person_level", args=[asha.pk]) not in page  # only a main admin says who is an admin
    assert page_of(admin_user, "admin_person", 0) == 404


# --- Correcting their details ---------------------------------------------------------------------


def test_details_are_put_right(page_of, admin_user, make_person):
    asha = make_person(full_name="Asha Roa", email="asah@example.com", designation="Left as it was")
    page = words(page_of(admin_user, "admin_person_details", asha.pk, send=filled(
        asha, full_name="  Asha   Rao ", email="Asha@Example.com", student_id="2300011111", kl_email="2300011111@kluniversity.in")))
    assert "Saved Asha Rao. They sign in with asha@example.com now." in page
    asha.refresh_from_db()
    assert (asha.full_name, asha.email, asha.student_id, asha.designation) == ("Asha Rao", "asha@example.com", "2300011111", "Left as it was")
    assert asha.is_kl_verified
    assert "Saved Asha Rao." in words(page_of(admin_user, "admin_person_details", asha.pk, send=filled(asha, phone="98765 43210")))


def test_an_email_or_an_id_belongs_to_one_person(page_of, admin_user, make_person):
    kavya = make_person(full_name="Dr. Kavya", email="kavya@example.com", kind="faculty", employee_id="KLF100", student_id="2300022222")
    asha = make_person(full_name="Asha Rao", email="asha@example.com")

    def refused(**changes):
        page = page_of(admin_user, "admin_person_details", asha.pk, send=filled(asha, **changes))
        assert Person.objects.get(pk=asha.pk).email == "asha@example.com" and "Saved" not in words(page)
        return page

    for changes, what in (({"email": "KAVYA@example.com"}, "email"), ({"kl_email": "kavya@example.com"}, "email"),
                          ({"student_id": "2300022222"}, "KL ID"), ({"kind": "faculty", "employee_id": "klf100"}, "Employee ID")):
        page = refused(**changes)
        assert f"Someone already uses this {what}: Dr. Kavya (Faculty). Open their page ." in words(page), what
        assert reverse("admin_person", args=[kavya.pk]) in page
    assert "Faculty need an employee ID." in refused(kind="faculty")
    assert "A KL ID is a number of 8 to 12 digits" in refused(student_id="ABC")
    assert "This isn&#x27;t an email of KL University." in refused(kl_email="asha.rao@gmail.com")
    with pytest.raises(IntegrityError), transaction.atomic():  # and the database has the last word
        make_person(email="c@example.com", employee_id="klf100")


def test_an_old_clash_does_not_stop_other_changes(page_of, admin_user, make_person):
    """Two accounts from before share an address. Their other details can still be changed; the address can't be given out again."""
    first = make_person(full_name="First", email="first@gmail.com", kl_email="shared@kluniversity.in")
    second = make_person(full_name="Second", email="shared@kluniversity.in")
    assert "Saved Second Name." in words(page_of(admin_user, "admin_person_details", second.pk, send=filled(second, full_name="Second Name")))
    page = page_of(admin_user, "admin_person_details", first.pk, send=filled(first, email="second@gmail.com", student_id="2300012345"))
    assert "Saved First. They sign in with second@gmail.com now." in words(page)
    assert "Someone already uses this email" in page_of(admin_user, "admin_person_details", second.pk, send=filled(second, email="second@gmail.com"))


def test_somebody_who_was_faster_is_a_message_and_no_error_page(page_of, admin_user, make_person, monkeypatch):
    def too_late(form):
        raise IntegrityError("duplicate key value violates unique constraint")

    monkeypatch.setattr(PersonForm, "save", too_late)
    asha = make_person()
    page = page_of(admin_user, "admin_person_details", asha.pk, send=filled(asha, email="new@example.com"))
    assert "Not saved: someone else already uses this email, KL ID or employee ID." in words(page)


# --- Who is an admin ------------------------------------------------------------------------------


def test_main_admins_say_who_is_an_admin(page_of, admin_user, superuser, make_person):
    asha = make_person(full_name="Asha Rao")
    assert "Only a main admin says who is an admin." in words(page_of(admin_user, "admin_person_level", asha.pk, send={"level": "main"}))
    assert level_of(asha) == Level.JOBS
    assert reverse("admin_person_level", args=[asha.pk]) in page_of(superuser, "admin_person", asha.pk)
    for level, said in (("admin", "Asha Rao is an admin now."), ("main", "Asha Rao is a main admin now."), ("jobs", "Asha Rao is not an admin now.")):
        assert said in words(page_of(superuser, "admin_person_level", asha.pk, send={"level": level})), level
    assert "You can't change what you may do yourself." in words(page_of(superuser, "admin_person_level", superuser.pk, send={"level": "jobs"}))
    assert level_of(superuser) == Level.MAIN


def test_an_admin_never_gets_into_the_account_of_another_one(page_of, admin_user, superuser):
    """A changed email or a new password would open it, with all that a main admin may do."""
    save_password(superuser, "Quiet-Harbour-Lamp-71")
    Person.objects.filter(pk=superuser.pk).update(failed_password_signins=8)
    before = Person.objects.filter(pk=superuser.pk).values().get()
    page = page_of(admin_user, "admin_person", superuser.pk)
    assert reverse("admin_person_details", args=[superuser.pk]) not in page and 'name="do"' not in page
    said = "Only a main admin changes the account of another admin."
    assert said in words(page_of(admin_user, "admin_person_details", superuser.pk, send=filled(superuser, email="mine@example.com")))
    for do in ("off", "unlock", "send", "show"):
        assert "is an admin" in words(page_of(admin_user, "admin_person_do", superuser.pk, send={"do": do})), do
    assert Person.objects.filter(pk=superuser.pk).values().get() == before and not OutboxEmail.objects.exists()


# --- Helping them sign in -------------------------------------------------------------------------


def test_a_new_password_by_email(page_of, client, admin_user, make_person, django_capture_on_commit_callbacks):
    asha = make_person(full_name="Asha Rao", email="asha@example.com")
    with django_capture_on_commit_callbacks(execute=True):
        page = page_of(admin_user, "admin_person_do", asha.pk, send={"do": "send"})
    assert "An email with a new password is on its way to asha@example.com." in words(page)
    password = re.search(r"Temporary password: (\S+)", mail.outbox[-1].body)[1]
    assert "Nothing was sent." in words(page_of(admin_user, "admin_person_do", asha.pk, send={"do": "send"}))  # the button was pressed twice
    client.logout()
    assert client.post(reverse("signin"), {"login": "asha@example.com", "password": password})["Location"].startswith(reverse("password_change"))


def test_a_new_password_to_read_out(page_of, client, admin_user, make_person):
    asha = make_person(full_name="Asha Rao", email=None, student_id="2300011111")
    page = page_of(admin_user, "admin_person_do", asha.pk, send={"do": "show"})
    login, password = re.findall(r"<dd[^>]*>([^<]+)</dd>", page.split('data-testid="new-password"')[1])[:2]
    asha.refresh_from_db()
    assert login == asha.login_id and asha.check_password(password) and not has_own_password(asha)
    assert timedelta(days=6) < asha.temp_password_expires_at - timezone.now() < timedelta(days=8)
    assert password not in page_of(admin_user, "admin_person", asha.pk) and not OutboxEmail.objects.exists()
    client.logout()
    assert client.post(reverse("signin"), {"login": login, "password": password}).status_code == 302


def test_switched_off_and_on_again(page_of, admin_user, make_person):
    asha = make_person(full_name="Asha Rao", email="asha@example.com")
    page = words(page_of(admin_user, "admin_person_do", asha.pk, send={"do": "off"}))
    assert "The account of Asha Rao is switched off." in page and "They can't sign in" in page and "Switch it on" in page
    assert "Nothing was sent." in words(page_of(admin_user, "admin_person_do", asha.pk, send={"do": "show"}))
    assert "They can sign in" in words(page_of(admin_user, "admin_person_do", asha.pk, send={"do": "on"}))
    Person.objects.filter(pk=asha.pk).update(failed_password_signins=8)
    assert "Unlock it" in page_of(admin_user, "admin_person", asha.pk)
    assert "Asha Rao can try their password again." in words(page_of(admin_user, "admin_person_do", asha.pk, send={"do": "unlock"}))
    assert "You can't switch off your own account." in words(page_of(admin_user, "admin_person_do", admin_user.pk, send={"do": "off"}))


# --- The same clashes at a hackathon --------------------------------------------------------------


def test_a_hackathons_forms_turn_clashes_into_messages(client, admin_user, make_person, make_event):
    event = make_event(kind="hackathon")
    client.force_login(admin_user)
    slug = event.slug
    make_person(email="taken@example.com", student_id="2300099999", employee_id="KLF77")
    # A KL ID and an email that belong to two different people.
    make_person(email="other@example.com", full_name="Other One")
    page = client.post(reverse("hackathon_manage_student_add", args=[slug]), {"d-f_name": "New", "d-f_email": "other@example.com", "d-f_student_id": "2300099999", "t-team": ""})
    assert page.status_code == 200 and b"These details belong to different people: the KL ID to" in page.content
    # A KL ID already on the portal reuses that profile; a new email is kept as a contact address.
    page = client.post(reverse("hackathon_manage_student_add", args=[slug]), {"d-f_name": "New", "d-f_email": "new@example.com", "d-f_student_id": "2300099999", "t-team": ""})
    taken = Person.objects.get(student_id="2300099999")
    assert page.status_code == 302 and taken.email == "taken@example.com" and taken.contact_email == "new@example.com"
    assert not Person.objects.filter(email="new@example.com").exists()
    # Faculty with an employee ID someone already has (in other capitals): adding uses that person, editing is refused.
    page = client.post(reverse("hackathon_manage_faculty_add", args=[slug]), {"d-f_name": "Dr. X", "d-f_email": "x@example.com", "d-f_employee_id": "klf77", "a-is_active": "on"}, follow=True)
    assert b"was already on the portal, so that account was added here" in page.content
    assert taken.jobs.judges().filter(event=event).exists() and not Person.objects.filter(email="x@example.com").exists()
    role, _ = give_job(event, make_person(email="y@example.com", full_name="Dr. Y", employee_id="KLF78"), "judge")
    page = client.post(reverse("hackathon_manage_faculty_edit", args=[slug, role.pk]), {"d-f_name": "Dr. Y", "d-f_email": "y@example.com", "d-f_employee_id": "klf77", "a-is_active": "on"})
    assert page.status_code == 200 and b"Someone already uses this Employee ID" in page.content
    # Rooms and teams with names already used (in other capitals).
    Room.objects.create(event=event, name="R206")
    page = client.post(reverse("hackathon_manage_room_add", args=[slug]), {"name": "r206"})
    assert b"There is already a room R206 in this event." in page.content
    Team.objects.create(event=event, name="Rocket")
    page = client.post(reverse("hackathon_manage_team_add", args=[slug]), {"name": "ROCKET", "project_title": "", "project_description": "", "room": "", "mentor": "", "mentor_name": ""})
    assert b"Another team already has this name." in page.content


def test_the_email_of_an_admin_is_closed_to_others_at_a_hackathon_too(client, admin_user, superuser, make_event):
    """The page about a judge has the same boxes."""
    event = make_event(kind="hackathon")
    row, _ = give_job(event, superuser, "judge")
    give_level(superuser, Level.MAIN)
    client.force_login(admin_user)
    page = reverse("hackathon_manage_faculty_edit", args=[event.slug, row.pk])
    assert b"They are an admin, so only a main admin can change this." in client.get(page).content
    client.post(page, {"d-f_name": "Root", "d-f_email": "mine@example.com", "d-f_employee_id": "KLF1", "a-is_active": "on"})
    superuser.refresh_from_db()
    assert superuser.email != "mine@example.com"
