"""What an admin may do with somebody's account, who may open it afterwards, and what the website says about how they get in."""

import importlib
import logging
from datetime import timedelta

import pytest
from allauth.account.models import EmailAddress
from django.apps import apps
from django.contrib.auth.models import Group
from django.utils import timezone

from access.models import EventJob
from mailer.models import OutboxEmail
from people.accounts import Level, NotAllowed, change_level, give_level, level_of, may_change, save_details, switch, unlock
from people.finder import look_up
from people.logins import send_login_details, way_in
from people.models import Person
from people.services import CannotOpen, account_to_open, addresses_of, issue_temp_password, save_password
from tests.mailbag import read_by, told

JOBS, ADMIN, MAIN = Level


def test_only_a_main_admin_changes_the_account_of_another_admin(make_person, admin_user, superuser):
    asha, other_admin = make_person(full_name="Asha Rao"), make_person(full_name="Other Admin")
    give_level(other_admin, ADMIN)
    assert [may_change(person, admin_user) for person in (asha, admin_user, other_admin, superuser)] == [True, True, False, False]
    assert all(may_change(person, superuser) for person in (asha, admin_user, other_admin, superuser))
    with pytest.raises(NotAllowed, match="Other Admin is an admin, so only a main admin changes their account."):
        switch(other_admin, on=False, by=admin_user)
    switch(other_admin, on=False, by=superuser)
    assert not Person.objects.get(pk=other_admin.pk).is_active


def test_there_is_always_a_main_admin_left(admin_user, superuser):
    for person in (admin_user, superuser):
        with pytest.raises(NotAllowed, match="You can't switch off your own account."):
            switch(person, on=False, by=person)
    with pytest.raises(NotAllowed, match="You can't change what you may do yourself."):
        change_level(superuser, JOBS, by=superuser)
    with pytest.raises(NotAllowed, match="Only a main admin says who is an admin."):
        change_level(admin_user, MAIN, by=admin_user)
    assert (level_of(superuser), level_of(admin_user)) == (MAIN, ADMIN)


def test_whoever_becomes_an_admin_hears_of_it_once(make_person, superuser):
    asha = make_person(full_name="Asha Rao", email="asha@example.com")
    change_level(asha, ADMIN, by=superuser)
    assert level_of(asha) == ADMIN and "Root made you an admin" in read_by(asha)
    change_level(asha, MAIN, by=superuser)
    assert level_of(asha) == MAIN and asha.is_portal_admin
    change_level(asha, JOBS, by=superuser)
    assert level_of(Person.objects.get(pk=asha.pk)) == JOBS and not asha.is_portal_admin
    assert OutboxEmail.objects.count() == 1
    noted = Person.pgh_event_model.objects.filter(pgh_obj=asha, pgh_label="update").order_by("pgh_id")
    assert list(noted.values_list("is_staff", "is_superuser")) == [(True, False), (True, True), (False, False)]


# --- Which addresses open it ----------------------------------------------------------------------


def test_an_address_that_an_admin_corrects_does_not_open_the_account_any_more(make_person, visitor):
    """Whoever has the old address could still get a code to it."""
    asha = make_person(full_name="Asha Rao", email="wrong@example.com")
    EmailAddress.objects.create(user=asha, email="wrong@example.com", primary=True, verified=True)
    EmailAddress.objects.create(user=asha, email="also.asha@example.com", verified=True)
    save_password(asha, "Quiet-Harbour-Lamp-71")
    asha.email = " Right@Example.com "
    save_details(asha)
    asha.refresh_from_db()
    assert asha.email == "right@example.com" and addresses_of(asha) == ["right@example.com", "also.asha@example.com"]
    assert account_to_open("wrong@example.com") is None  # a code to it makes an account of its own
    assert account_to_open("right@example.com") == asha
    assert EmailAddress.objects.get(user=asha, primary=True).email == "right@example.com"


def test_a_kl_email_goes_with_its_kl_id(make_person):
    asha = make_person(email="2300011111@kluniversity.in", student_id="2300011111", kl_email="2300011111@kluniversity.in")
    asha.student_id = "2300022222"
    save_details(asha)
    asha.refresh_from_db()
    assert (asha.email, asha.kl_email) == ("2300022222@kluniversity.in", "2300022222@kluniversity.in")
    asha.student_id = ""
    save_details(asha)
    assert asha.email == "2300022222@kluniversity.in"  # without a new ID there is nothing to change it to
    ravi = make_person(email="ravi@example.com", student_id="2300033333")
    ravi.student_id = "2300044444"
    save_details(ravi)
    assert ravi.email == "ravi@example.com"  # no email of the ID


def test_nobody_opens_an_account_that_is_switched_off(make_person, admin_user):
    asha = make_person(email="asha@example.com")
    switch(asha, on=False, by=admin_user)
    with pytest.raises(CannotOpen, match="switched off"):
        account_to_open("asha@example.com")
    assert not send_login_details(asha) and not told()
    switch(asha, on=True, by=admin_user)
    assert account_to_open("asha@example.com") == asha


# --- How they get in ------------------------------------------------------------------------------


def test_the_website_says_how_somebody_gets_in_and_what_helps(make_person, admin_user):
    asha = make_person(email="asha@example.com")

    def way():
        found = way_in(Person.objects.get(pk=asha.pk))
        return found.is_open, found.says, found.helps

    assert way() == (True, "They have no password yet. The sign-in page emails them a code, and then they choose one.", "send")
    issue_temp_password(asha, timezone.now() + timedelta(days=1))
    is_open, says, helps = way()
    assert is_open and says.startswith("They have a temporary password until ") and helps == "send"
    send_login_details(asha)
    assert way()[0] and way()[1].endswith("The email with it still waits to go out.") and way()[2] == ""
    emails = OutboxEmail.objects.filter(kind="login")
    emails.update(status="sent", sent_at=timezone.now())
    assert way()[0] and "The last email with one went out on " in way()[1] and way()[2] == "send"
    emails.update(status="failed")
    assert not way()[0] and way()[1].endswith("The email with it didn't go out.") and way()[2] == "send"
    Person.objects.filter(pk=asha.pk).update(temp_password_expires_at=timezone.now() - timedelta(hours=1))
    assert not way()[0] and way()[1].startswith("Their temporary password ran out on ") and way()[2] == "send"
    asha.refresh_from_db()
    save_password(asha, "Quiet-Harbour-Lamp-71")
    assert way() == (True, "They have a password of their own.", "")
    Person.objects.filter(pk=asha.pk).update(failed_password_signins=8)
    assert not way()[0] and way()[1].startswith("Locked after 8 wrong passwords.") and way()[2] == "unlock"
    asha.refresh_from_db()
    unlock(asha, by=admin_user)
    assert way()[0]
    switch(asha, on=False, by=admin_user)
    assert way() == (False, "The account is switched off, so nobody can sign in with it.", "on")


def test_without_an_email_nothing_reaches_them(make_person):
    asha = make_person(email=None)
    assert (way_in(asha).is_open, way_in(asha).helps) == (False, "email")
    issue_temp_password(asha, None)  # told in person, with a login ID
    assert (way_in(asha).is_open, way_in(asha).says, way_in(asha).helps) == (True, "They have a temporary password.", "")


# --- Finding them ---------------------------------------------------------------------------------


def test_admins_find_everybody_by_anything_they_know_of_them(make_person):
    asha = make_person(full_name="Asha Rao", email="asha@example.com", student_id="2300011111", phone="98765 43210", contact_email="rao.family@example.com")
    kavya = make_person(full_name="Dr. Kavya Rao", email="kavya@example.com", employee_id="KLF100", kind="faculty", phone="91234 56789", is_active=False)
    issue_temp_password(kavya, None)
    EmailAddress.objects.create(user=asha, email="proved@example.com", verified=True)
    everyone = {asha, kavya}
    for typed, found in {
        "rao": everyone, "RAO asha": {asha}, "2300011111": {asha}, "230001": {asha}, "klf100": {kavya}, "family": {asha}, "proved@": {asha},
        "9876543210": {asha}, "98765 43210": {asha}, "56789": {kavya}, kavya.login_id.lower(): {kavya}, "example.com": everyone, "nobody": set(), "": everyone,
    }.items():
        assert set(look_up(typed)) == found, typed
    assert set(look_up("4321")) == set()  # four digits of a phone number say too little


def test_whoever_has_a_job_is_nobody_special_for_the_whole_website(make_person, event):
    organiser = EventJob.objects.get(event=event, job="organiser").person
    assert level_of(organiser) == JOBS and not organiser.is_staff


def test_the_accounts_from_before_became_students_or_faculty(make_person):
    migration = importlib.import_module("people.migrations.0003_person_kind")
    faculty, coordinators = [Group.objects.create(name=name) for name in ("Faculty", "Coordinator")]
    with_id, in_group, coordinator = make_person(employee_id="E1"), make_person(), make_person()
    in_group.groups.add(faculty, coordinators)
    coordinator.groups.add(coordinators)
    Person.objects.update(kind="student")
    migration.set_kinds(apps, None)
    assert [Person.objects.get(pk=person.pk).kind for person in (with_id, in_group, coordinator)] == ["faculty", "faculty", "student"]
    assert set(in_group.groups.values_list("name", flat=True)) == {"Faculty", "Coordinator"}


@pytest.fixture(autouse=True)
def quiet():
    logging.disable(logging.WARNING)
    yield
    logging.disable(logging.NOTSET)
