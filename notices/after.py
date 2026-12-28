"""The ready-made letters while the judges give marks, and after an event."""

from collections import defaultdict
from datetime import time, timedelta
from functools import cached_property

from django.urls import reverse
from django.utils import timezone
from django.utils.text import capfirst, get_text_list

from certificates.selectors import BLOCK as CERTIFICATES
from certificates.selectors import are_out, awards
from feedback.selectors import BLOCK as FEEDBACK
from feedback.selectors import closes_at
from judging.rubric import sheets_of
from mailer.letters import Button
from mailer.models import OutboxEmail
from ops.moments import in_words
from ops.words import counted
from registrations.notify import way_in
from registrations.selectors import everyone_at
from results.selectors import prizes

from .letter import Addressee, Letter, at, day, in_short, named, today

MORNING = time(10)  # when people are asked how it was
LONG_AFTER = timedelta(days=30)  # until then it still makes sense to tell the winners


class Marks(Letter):
    """For the judges who still have teams to mark in a round that is open."""

    key, name = "marks", "Teams wait for your marks"

    @cached_property
    def open_rounds(self) -> list:
        return [round_ for round_ in self.event.rounds.all() if round_.is_open()] if self.event.has("judges") else []

    def is_for_now(self):
        return bool(self.open_rounds)

    def everyone(self):
        """Each with the teams that are left, by round."""
        left = defaultdict(dict)
        for round_ in self.open_rounds:
            for sheet in sheets_of(round_).filter(submitted_at=None, faculty__is_active=True).select_related("faculty__person", "team"):
                left[sheet.faculty.person].setdefault(round_, []).append(sheet.team)
        return [Addressee(person, about=teams, version=today()) for person, teams in left.items()]

    def says(self, n):
        return f"{counted(n, 'judge still has', 'judges still have')} teams to mark."

    def subject(self, to):
        return f"Teams wait for your marks: {self.event.title}"

    def parts(self, to):
        lines = [f"In {round_.name} of {self.event.title} you still have {counted(len(teams), 'team')} to mark: {named(teams)}."
                 f"{f' It is open until {in_words(round_.closes_at)}.' if round_.closes_at else ''}" for round_, teams in to.about.items()]
        return [*lines, Button("Give marks", way_in(to.person, reverse("judge_teams", args=[self.event.slug])))]

    def no_use_after(self, to):
        ends = [round_.closes_at for round_ in to.about]
        return max(ends) if all(ends) else None


class Winners(Letter):
    """For the winners, once everyone can see them on the event's page."""

    key, name, button, kind = "winners", "You won!", "Tell them", OutboxEmail.Kind.RESULT

    def is_for_now(self):
        return self.event.has("winners") and timezone.now() < self.event.ends_at + LONG_AFTER

    def everyone(self):
        won = defaultdict(list)
        for prize in prizes(self.event, only_shown=True):
            for person in prize.people:
                won[person].append(prize)
        return [Addressee(person, about=theirs, version=in_short(*(prize.name for prize in theirs))) for person, theirs in won.items()]

    def says(self, n):
        return f"{counted(n, "winner hasn't", "winners haven't")} got an email about it."

    def subject(self, to):
        return f"You won! {self.event.title}"

    def parts(self, to):
        won = [f"{f'your team {prize.winner}' if prize.is_team else 'you'} won {prize.name}" for prize in to.about]
        return [f"{capfirst(get_text_list(won, 'and'))} at {self.event.title}. Congratulations!", Button("See the winners", self.event.get_absolute_url())]

    def no_use_after(self, to):
        return None


class HowWasIt(Letter):
    """For everyone who came and hasn't said how it was."""

    key, name, button, rule = "how-was-it", "How was it?", "Ask them", "morning_after"
    to_whom = "everyone who came"

    def is_for_now(self):
        return self.event.has(FEEDBACK) and self.event.is_over and timezone.now() < closes_at(self.event)

    def everyone(self):
        return [Addressee(place.person) for place in everyone_at(self.event).who_came().filter(feedback=None)]

    def says(self, n):
        return f"{counted(n, "person who came hasn't", "people who came haven't")} said how it was."

    def subject(self, to):
        return f"How was it? {self.event.title}"

    def parts(self, to):
        return [f"Thank you for coming to {self.event.title}. How was it?",
                "Give it one to five stars. It takes a minute, and the organisers read your answer without your name.",
                Button("Say how it was", way_in(to.person, reverse("say_how_it_was", args=[self.event.slug]))),
                f"You can do it until {day(closes_at(self.event))}."]

    def no_use_after(self, to):
        return closes_at(self.event)

    def fits(self):
        return self.event.has(FEEDBACK)

    def goes_out(self):
        """The morning after. Whoever is ticked later that day still gets it."""
        morning = at(timezone.localdate(self.event.ends_at) + timedelta(days=1), MORNING)
        return morning, morning + timedelta(hours=12)

    def example(self, organiser):
        return Addressee(organiser)


class CertificateReady(Letter):
    """For everyone who can open a certificate now."""

    key, name, button = "certificate", "Your certificate is ready", "Tell them"

    def is_for_now(self):
        return self.event.has(CERTIFICATES) and are_out(self.event)

    def everyone(self):
        return [Addressee(person) for person in dict.fromkeys(award.person for award in awards(self.event))]

    def says(self, n):
        return f"{counted(n, "person hasn't", "people haven't")} heard that their certificate is ready."

    def subject(self, to):
        return f"Your certificate is ready: {self.event.title}"

    def parts(self, to):
        return [f"Your certificate of {self.event.title} is ready. You can download it, or print it.",
                Button("Open it", way_in(to.person, reverse("own_certificate", args=[self.event.slug])))]

    def no_use_after(self, to):
        return None
