"""The emails to whoever takes part in an event: after signing up, "you've been added", and how to sign in.

All of them go through the queue of the mailer app, so the limits of a day and a minute hold, and sign-in codes go first.
"""

from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from django.utils.text import get_text_list

from events.notify import when_and_where
from mailer.letters import Button, Facts, Words, send_letter, send_letters
from mailer.models import OutboxEmail
from ops.moments import CLOCK, in_words
from ops.words import counted
from people.models import is_kl_email
from people.navigation import with_next
from people.services import has_own_password
from teams.selectors import fetch_people

from .answers import unanswered
from .models import Registration
from .selectors import why_they_stay


def times_of_round(round_) -> str:
    opens, closes = round_.opens_at, round_.closes_at
    return in_words(opens) + (f" to {in_words(closes, CLOCK)}" if closes else "")


def about_the_team(registration) -> list[tuple[str, str]]:
    """Their team and, once it has a room, the room and the times of the rounds."""
    event = registration.event
    if not event.has("teams") or not registration.is_in_a_team:
        return []
    team = fetch_people([registration.team])[0]
    members = [member.registration.person.display_name for member in team.members.all()]
    facts = [("Team", team.name), ("Members", ", ".join(members))]
    if team.project_title:
        facts.append((event.idea_word.capitalize(), team.project_title))
    if team.room:
        facts.append(("Room", team.room.name))
        facts += [(round_.name, times_of_round(round_)) for round_ in event.rounds.exclude(opens_at=None)]
    return facts


def way_in(person, page: str) -> str:
    """The address of this page for someone who is not signed in. The first time, an emailed code takes them there."""
    return page if has_own_password(person) else with_next("signin_code", page)


def own_page(registration) -> list:
    """The button to the page about their place at the event, and how they get in."""
    person, event, home = registration.person, registration.event, registration.home
    if not (event.has("teams") or event.has("pass")):  # that is the page of the event, which everyone sees
        home = {"label": "My events", "url": reverse("my_events")}
    address = f"your {'KL email' if is_kl_email(person.email) else 'email'} ({person.email})"
    return [
        Button(home["label"], way_in(person, home["url"])),
        f"Sign in with {address} and your password." if has_own_password(person) else
        f"To sign in for the first time, type {address} there. We send you a code, and then you choose a password.",
    ]


def their_questions(registration) -> list:
    """What everyone at the event has to answer, and nobody has answered for them."""
    missing = len(unanswered(registration, registration.event.questions_asked()))
    if not missing:
        return []
    page = reverse("my_answers", args=[registration.event.slug])
    return [f"The organisers have {counted(missing, 'question')} for you.",
            Button("Answer", way_in(registration.person, page))]


def notify_signed_up(registration) -> bool:
    """Email whoever signed up something to keep: their pass, or where they find their room later. At other events their place
    shows on the website right away, and every email counts for the limit of a day. True if queued."""
    event, has_pass, has_rooms = registration.event, registration.event.has("pass"), registration.event.has("rooms")
    if not (has_pass or has_rooms):
        return False
    parts, facts = [], when_and_where(event)
    if has_pass:
        facts.append(("Your pass code", registration.pass_code_display))
        parts += [Button("Show my pass", registration.get_pass_url()), "Show the QR at the door, or read out the code. A screenshot works too."]
    if has_rooms:
        no_pass = "" if has_pass else " There's no pass to show at this event."
        parts += [Button(registration.home["label"], registration.get_home_url()),
                  f"It shows your team, your room and the times of the rounds as the organisers set them up.{no_pass}"]
    sent = send_letter(registration.person, f"You're registered: {event.title}", f"You're registered for {event.title}.", Facts(facts), *parts,
                       kind=OutboxEmail.Kind.CONFIRMATION, event=event, about="signed-up")
    if sent:
        _remember(registration)
    return sent


def added_letter(registration, note="") -> tuple[str, list]:
    """(the subject, the parts) of the email to someone who was added to an event. note: a line from the organisers."""
    person, event, by = registration.person, registration.event, registration.created_by
    by_leader = registration.source == Registration.Source.ONLINE and by not in (None, person)
    can_leave = not why_they_stay(registration)
    return f"You've been added to {event.title}", [
        f"{by.display_name} added you to their team at {event.title}." if by_leader else f"You've been added to {event.title}.",
        Words(note),
        Facts(about_the_team(registration) + ([] if event.has("rooms") else when_and_where(event))),
        *own_page(registration),
        *their_questions(registration),
        "Can't come? You can give your place back on the website." if can_leave else "",
    ]


def _about_a_place(registration) -> dict:
    event = registration.event
    return {"kind": OutboxEmail.Kind.CONFIRMATION, "event": event, "about": "added", "dedupe_key": f"added-{event.pk}-{registration.person_id}"}


def notify_added(registration) -> bool:
    """Tell someone that they were added to an event: once, and not while the event is a draft. True if queued."""
    if registration.event.is_draft or registration.added_email_at:
        return False
    subject, parts = added_letter(registration)
    sent = send_letter(registration.person, subject, *parts, **_about_a_place(registration))
    if sent:
        _remember(registration)
    return sent


def tell_all_added(places, note="") -> int:
    """The same to all of these people, who haven't heard yet. Returns how many get an email."""
    n = send_letters((place.person, *added_letter(place, note), _about_a_place(place)) for place in places)
    Registration.objects.filter(pk__in=[place.pk for place in places if place.person.email]).update(added_email_at=timezone.now())
    return n


def _remember(registration) -> None:
    """This person knows about their place, so no upload tells them again."""
    registration.added_email_at = timezone.now()
    registration.save(update_fields=["added_email_at"])


def _their_address(event) -> str:
    return "KL email" if event.needs_kl_ids else "email"


def how_to_sign_in(registration) -> str:
    """What a leader sends to the others in the team, in a chat."""
    event = registration.event
    page = settings.SITE_URL + with_next("signin_code", reverse("own_team", args=[event.slug]))
    return f"*{event.title}*\nOur team's page: {page}\nThe first time, you type your {_their_address(event)} there and get a code."


def for_the_others(registration) -> str:
    """What to say to the only one of a team who hears how to sign in."""
    others = [member.registration.person.display_name for member in registration.team.members.all() if member.registration_id != registration.pk]
    if not others:
        return ""
    return (f"Only you get this email for {registration.team.name}, so please tell {get_text_list(others, 'and')}. They can sign in too: the "
            f"first time, they type their own {_their_address(registration.event)} at {settings.SITE_URL}{reverse('signin_code')} and get a code.")


def invite_key(registration, attempt: int) -> str:
    return f"invite-{registration.event_id}-{registration.pk}-{attempt}"


def send_invite(registration, attempt: int = 1, more: str = "") -> bool:
    """Queue the "you can sign in now" email, for the worker to send. attempt > 1 is a confirmed resend. more: what else to tell them."""
    event = registration.event
    if event.has("judges"):
        room = ", room" if event.has("rooms") else ""
        about = "your team and marks"
        sees = (f"your team{room} and round timings, whether your marks are submitted for each round, and your marks once "
                "they're released")
    elif event.has("teams"):
        about = sees = "your team"
    else:
        about, sees = "your place", "when and where it is"
    return send_letter(
        registration.person, f"{event.title}: sign in to see {about}",
        f"You can now sign in to the {settings.CLUB_NAME} portal to see your place in {event.title}: {sees}.",
        *own_page(registration), more, kind=OutboxEmail.Kind.MESSAGE, event=event, about="invite",
        dedupe_key=invite_key(registration, attempt), send_now=False,
    )
