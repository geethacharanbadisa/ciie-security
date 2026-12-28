"""What the pages of a new event say, to look at once more before anyone else sees it."""

from dataclasses import dataclass

from django.utils import timezone

from events.models import Event
from ops.moments import WITH_THE_YEAR, in_words
from ops.words import counted
from registrations.notify import times_of_round
from teams.selectors import rules_of


@dataclass
class Answer:
    """What one of these pages says."""

    title: str
    page: str  # the name of the page's address, to change it there
    lines: list[str]
    warning: str = ""


def answers_of(event) -> list[Answer]:
    now = timezone.now()
    answers = [
        Answer("What", "event_what", [event.title, event.kind.name, event.summary]),
        Answer("When and where", "event_when", [event.when, event.venue],
               "That is in the past." if event.starts_at < now else "" if event.venue else "No place yet. You can add it later too."),
        Answer("Who can come", "event_who", _who_can_come(event),
               "Sign-up is over by then, so nobody can sign up." if event.registration_enabled and event.registration_closes < now else ""),
    ]
    if event.has("judges") and (rounds := event.rounds.all()):  # it is set up like an event from before
        answers.append(Answer("Judging", "event_rounds", [counted(len(rounds), "round"), *(
            f"{round_.name}: {times_of_round(round_) if round_.opens_at else 'no time yet'}" for round_ in rounds)]))
    return answers


def _who_can_come(event) -> list[str]:
    what, meaning = event.in_words(event.entry)
    lines = [what]
    if event.entry == Event.Entry.SIGN_UP:
        opens = in_words(event.registration_opens_at, WITH_THE_YEAR) if event.registration_opens_at else "right away"
        closes = in_words(event.registration_closes_at, WITH_THE_YEAR) if event.registration_closes_at else "when the event is over"
        lines += [f"Sign-up opens: {opens}", f"Sign-up closes: {closes}"]
    elif event.is_walk_in:
        lines.append(meaning)
    if event.has("teams"):
        lines.append(f"In teams of {rules_of(event).size}")
    return lines
