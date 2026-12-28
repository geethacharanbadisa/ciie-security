"""What an admin does with somebody's account: correct it, switch it off and on again, and say who else is an admin.

An admin's account opens everything. So only a main admin (Django's superuser) changes the account of another admin, and nobody
switches off their own or says what they may do themselves: there is always a main admin left.
"""

from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib.auth.models import Group
from django.db import models, transaction
from django.urls import reverse

from mailer.letters import Button, send_letter

from .finder import kl_email_for
from .models import ADMINS, Person, normalise_email
from .services import keep_main_email


class NotAllowed(Exception):
    """Why an account stays as it is, in words for the admin."""


class Level(models.TextChoices):
    """What someone may do on the whole website."""

    JOBS = "jobs", "What their jobs at events allow"
    ADMIN = "admin", "Admin"
    MAIN = "main", "Main admin"


def level_of(person: Person) -> Level:
    return Level.MAIN if person.is_superuser else Level.ADMIN if person.is_portal_admin else Level.JOBS


def may_change(person: Person, by: Person) -> bool:
    return by.is_superuser or by == person or not person.is_portal_admin


def _refuse_unless_allowed(person, by) -> None:
    if not may_change(person, by):
        raise NotAllowed(f"{person.display_name} is an admin, so only a main admin changes their account.")


# --- Their details --------------------------------------------------------------------------------


@transaction.atomic
def save_details(person: Person) -> None:
    """Save what was corrected about them. A KL email goes with its KL ID, and an address that they don't have any more doesn't
    open their account any more either."""
    before = Person.objects.select_for_update().get(pk=person.pk)
    person.email, person.kl_email = normalise_email(person.email), normalise_email(person.kl_email)
    old, new = kl_email_for(before.student_id), kl_email_for(person.student_id)
    if old and new and old != new:
        person.email = new if person.email == old else person.email
        person.kl_email = new if person.kl_email == old else person.kl_email
    person.save()
    theirs = EmailAddress.objects.filter(user=person)
    theirs.filter(email__in={before.email, before.kl_email} - {person.email, person.kl_email, None}).delete()
    theirs.filter(primary=True).exclude(email=person.email or "").update(primary=False)
    keep_main_email(person)


# --- Whether anyone can sign in with it -----------------------------------------------------------


def switch(person: Person, *, on: bool, by: Person) -> None:
    """Off: nobody can sign in with it. Everything about them stays, and works again once it is on."""
    _refuse_unless_allowed(person, by)
    if person == by:
        raise NotAllowed("You can't switch off your own account.")
    person.is_active = on
    person.save(update_fields=["is_active"])


def unlock(person: Person, *, by: Person) -> None:
    """They may try their password again, after too many wrong ones."""
    _refuse_unless_allowed(person, by)
    person.failed_password_signins = 0
    person.save(update_fields=["failed_password_signins"])


# --- Admins ---------------------------------------------------------------------------------------


@transaction.atomic
def give_level(person: Person, level: str) -> None:
    group, _ = Group.objects.get_or_create(name=ADMINS)
    (person.groups.remove if level == Level.JOBS else person.groups.add)(group)
    person.__dict__.pop("is_portal_admin", None)
    person.is_superuser = level == Level.MAIN
    person.is_staff = level != Level.JOBS  # their history shows it, which the group doesn't have
    person.save(update_fields=["is_superuser", "is_staff"])


def change_level(person: Person, level: str, *, by: Person) -> None:
    """Whoever becomes an admin gets an email about it."""
    if not by.is_superuser:
        raise NotAllowed("Only a main admin says who is an admin.")
    if person == by:
        raise NotAllowed("You can't change what you may do yourself. Another main admin can.")
    before = level_of(person)
    give_level(person, level)
    if before == Level.JOBS and level != Level.JOBS:
        send_letter(person, "You are an admin now",
                    f"{by.display_name} made you an admin of the {settings.CLUB_NAME} portal. You can see and change every event, "
                    "everyone's account, the emails and the switches of the website.",
                    Button("Open the admin home", reverse("admin_home")))
