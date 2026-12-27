"""What waits in the queue of emails, for the tests of who hears what."""

from mailer.models import OutboxEmail


def told(about="") -> set[str]:
    """The addresses that something about this is on its way to."""
    return set(OutboxEmail.objects.filter(about__startswith=about, status="queued").values_list("to_email", flat=True))


def read_by(person, about="") -> str:
    """The one email about this that is on its way to somebody, from its subject on."""
    email = OutboxEmail.objects.get(person=person, about__startswith=about, status="queued")
    return f"{email.title}\n{email.text_body}"
