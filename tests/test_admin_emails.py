"""The admins' pages about emails: what went out, what didn't, what one of them says, and one more try."""

from datetime import timedelta

import pytest
from django.utils import timezone

from admins.running import checks
from mailer.models import OutboxEmail
from ops.models import SiteSettings
from tests.reading import words

pytestmark = pytest.mark.django_db


@pytest.fixture
def email(db):
    """A new email in the queue: email("Bring a laptop", status="failed")."""

    def make(subject="Hello", **details):
        details = {"to_email": "asha@example.com", "text_body": f"All about {subject}", "kind": "message", **details}
        return OutboxEmail.objects.create(subject=subject, sent_at=timezone.now() if details.get("status") == "sent" else None, **details)

    return make


def subjects() -> dict[str, str]:
    return dict(OutboxEmail.objects.values_list("subject", "status"))


def test_every_email_is_in_the_list(page_of, admin_user, make_person, event, email):
    asha = make_person(full_name="Asha Rao")
    email("Your place", status="sent", person=asha, event=event)
    email("Your code", status="sent", kind="code", to_email="new@example.com")
    email("Bring a laptop", status="failed", last_error="No such mailbox")
    email("It starts soon")
    page = words(page_of(admin_user, "admin_emails"))
    assert "All 4" in page and "Didn't go out 1" in page and "Waiting 1" in page and "2 of 450" in page
    assert "Sign-in codes 1" in page and f"{event.title} 1" in page  # what the emails of a day were for
    for query, found in {"?show=failed": ["Bring a laptop"], "?show=waiting": ["It starts soon"], "?q=asha rao": ["Your place"], "?q=pitch": ["Your place"],
                         "?q=new@example": ["Your code"], "?q=asha@ laptop": ["Bring a laptop"], "?q=nobody": []}.items():
        page = words(page_of(admin_user, "admin_emails", query=query)).split("Waiting", 1)[1]
        assert [subject for subject in subjects() if subject in page] == found, query


def test_paused_emails_are_mentioned(page_of, admin_user):
    assert "paused" not in words(page_of(admin_user, "admin_emails"))
    SiteSettings.objects.update_or_create(defaults={"email_paused": True})
    assert "paused" in words(page_of(admin_user, "admin_emails"))


def test_what_did_not_go_out_can_be_tried_again_or_left(page_of, admin_user, email):
    def is_wrong():
        return next(check.is_wrong for check in checks() if check.title == "Emails")

    for n in range(2):
        email(f"Message {n}", status="failed")
    email("Your password", status="failed", kind="login")
    assert is_wrong()
    said = words(page_of(admin_user, "admin_emails_failed", send={"do": "again"}))
    assert "2 go out again in the next minutes. 1 stays as it is: it had a code or a password inside, or came too late." in said
    assert subjects() == {"Message 0": "queued", "Message 1": "queued", "Your password": "failed"} and is_wrong()
    assert "None of them can go out again." in words(page_of(admin_user, "admin_emails_failed", send={"do": "again"}))
    assert "nobody is told about them any more" in words(page_of(admin_user, "admin_emails_failed", send={"do": "leave"}))
    assert not is_wrong() and subjects()["Your password"] == "failed"
    assert page_of(admin_user, "admin_emails_failed") == 405


def test_one_email_with_its_buttons(page_of, admin_user, email):
    waiting = email("It starts soon", html_body="<b>Now</b>")
    page = page_of(admin_user, "admin_email", waiting.pk)
    assert "All about It starts soon" in page and 'value="stop"' in page and 'value="again"' not in page
    assert "It doesn't go out." in words(page_of(admin_user, "admin_email", waiting.pk, send={"do": "stop"}))
    assert "Too late, it went out already." in words(page_of(admin_user, "admin_email", email("Gone", status="sent").pk, send={"do": "stop"}))
    page = page_of(admin_user, "admin_email", waiting.pk)
    assert 'value="again"' in page and 'value="stop"' not in page
    assert "It is on its way to asha@example.com." in words(page_of(admin_user, "admin_email", waiting.pk, send={"do": "again"}))
    copy = OutboxEmail.objects.filter(subject="It starts soon").latest("pk")
    assert copy != waiting and (copy.status, copy.text_body, copy.html_body) == ("queued", waiting.text_body, waiting.html_body)
    late = email("Too late", status="failed", no_use_after=timezone.now() - timedelta(hours=1))
    assert "This one can't go out again." in words(page_of(admin_user, "admin_email", late.pk, send={"do": "again"}))
    assert page_of(admin_user, "admin_email", 0) == 404


def test_nobody_reads_a_code_or_a_password_here(page_of, admin_user, email):
    """With the code, an admin could sign in as whoever asked for it."""
    for kind in ("code", "login"):
        secret = email("For you alone", kind=kind, text_body="Open sesame", html_body="<p>Open sesame</p>")
        assert "For you alone" in page_of(admin_user, "admin_emails") and "For you alone" not in page_of(admin_user, "admin_emails", query="?q=sesame")
        assert "Open sesame" not in page_of(admin_user, "admin_email", secret.pk) + page_of(admin_user, "admin_emails")
        assert "This one can't go out again." in words(page_of(admin_user, "admin_email", secret.pk, send={"do": "again"}))


def test_only_admins_open_them(page_of, organiser, event, email):
    for name, args in (("admin_emails", []), ("admin_email", [email().pk])):
        assert page_of(organiser, name, *args) == 403
    assert page_of(organiser, "admin_emails_failed", send={"do": "again"}) == 403
