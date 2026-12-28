"""The Excel file with login details, for when an organiser hands them out without emails."""

from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from events.exports import about_this_file
from spreadsheets.writing import Book


def logins_file(event, title, issued, by) -> tuple[str, bytes]:
    """issued: [(person, their temporary password)]. No other place ever shows these passwords."""
    book, sign_in = Book(), settings.SITE_URL + reverse("signin")
    book.add(
        "Logins", ["Name", "Email", "Login ID", "Temporary password", "Works until", "Sign in at", "Note"],
        [[person.display_name, person.email or "", person.login_id, password, person.temp_password_expires_at, sign_in,
          "Sign in with your email or login ID. You choose your own password straight away."] for person, password in issued],
        text_columns=["Login ID", "Temporary password"],
    )
    about_this_file(book, event, f"Logins, {title} (keep this private: it has passwords in it)", by)
    return f"{event.slug}-logins-{timezone.localtime():%Y-%m-%d-%H%M}.xlsx", book.content()
