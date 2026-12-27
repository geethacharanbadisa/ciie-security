"""The Excel file with the login details that a hackathon hands out."""

from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from events.exports import about_this_file
from spreadsheets.writing import Book


def credentials_file(event, issued, user) -> tuple[str, bytes]:
    """issued: [(person, roles, password)]. The only place temporary passwords are ever shown."""
    book = Book()
    url = settings.SITE_URL + reverse("signin")
    book.add(
        "Logins",
        ["Name", "Role", "Email", "Login ID", "Temporary password", "Expires", "Sign in at", "Note"],
        [
            [p.display_name, roles, p.email or "", p.login_id, password, p.temp_password_expires_at, url,
             "Sign in with your email or login ID. You'll choose your own password straight away."]
            for p, roles, password in issued
        ],
        text_columns=["Login ID", "Temporary password"],
    )
    about_this_file(book, event, "Logins (keep private: these are passwords)", user)
    stamp = timezone.localtime().strftime("%Y-%m-%d-%H%M")
    return f"{event.slug}-logins-{stamp}.xlsx", book.content()
