"""Writing an email once for both of its versions, plain text and HTML in the colours of the website.

    send_letter(person, "You have a place", "You have a place at Rust & Go.", Facts([("Team", "Rocket")]), Button("My team", url))

The parts stand between the greeting and the name of the club, in this order: a text is a paragraph of its own. A part with
nothing in it is left out, so a letter can name every part it might have. as_it_arrives() is for a look at one before it goes out.
"""

from dataclasses import dataclass

from django.conf import settings
from django.template.loader import render_to_string

from .services import enqueue_email, enqueue_many


@dataclass(frozen=True)
class Facts:
    """A few things to look up, such as when and where: [(what it is, what it says)]."""

    rows: list[tuple[str, str]]

    def __bool__(self):
        return bool(self.rows)

    def __str__(self):
        return "\n".join(f"{label}: {value}" for label, value in self.rows)


@dataclass(frozen=True)
class Button:
    """Something to open. path: one of our pages."""

    label: str
    path: str

    @property
    def url(self) -> str:
        return settings.SITE_URL + self.path

    def __str__(self):
        return f"{self.label}: {self.url}"


@dataclass(frozen=True)
class Words:
    """What an organiser wrote. It stands apart from the rest, and web addresses in it can be opened."""

    text: str

    def __bool__(self):
        return bool(self.text)

    def __str__(self):
        return self.text


def as_it_arrives(person, subject: str, *parts) -> dict:
    """What this person reads, for templates/email/_letter.html."""
    return {
        "subject": f"[{settings.CLUB_NAME}] {subject}", "name": person.full_name or "there", "parts": [part for part in parts if part],
        "club_name": settings.CLUB_NAME, "club": f"{settings.CLUB_NAME} student team", "questions": settings.CLUB_CONTACT_EMAIL,
    }


def _written(person, subject, parts, options) -> dict:
    """This letter as enqueue_email takes it."""
    letter = as_it_arrives(person, subject, *parts)
    paragraphs = [f"Hi {letter['name']},", *map(str, letter["parts"]), f"{letter['club']}\nQuestions: {letter['questions']}"]
    return {"to": person.email, "subject": letter["subject"], "text": "\n\n".join(paragraphs) + "\n",
            "html": render_to_string("email/letter.html", letter), "person": person, **options}


def send_letter(person, subject: str, *parts, **options) -> bool:
    """Put an email to someone in the queue. Nothing to send it to: False. options: kind, event, about, no_use_after, dedupe_key
    and send_now, as for enqueue_email."""
    if not person.email:
        return False
    enqueue_email(**_written(person, subject, parts, options))
    return True


def send_letters(letters) -> int:
    """The same to many people at once: [(person, subject, parts, options)]. The worker sends them. Returns how many get one."""
    return enqueue_many([_written(*letter) for letter in letters if letter[0].email])
