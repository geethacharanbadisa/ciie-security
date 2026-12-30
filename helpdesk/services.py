"""A team calls for help. Its mentor, an organiser or somebody who was picked for it says that they are on the way, and later somebody
says that it is solved.

The organisers and the picked ones see every call on a page of their own, so a team without a mentor is not lost. The mentors see those
of their own teams, unless an admin leaves them to the others. They hear of a call by email too, if they have an account: once an hour
for the same team at most, and not while they know of another call that waits.
"""

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from access.services import pick_for
from mailer.letters import Button, Facts, Words, send_letter
from ops.moments import CLOCK, in_words
from registrations.notify import way_in
from teams.selectors import membership_of

from .models import Call, HelpRules
from .selectors import ANSWERS, can_call, rules_of

EMAIL_HELPS_FOR = timedelta(hours=1)


class HelpError(Exception):
    """A call for help that can't be made or answered, with the reason to show."""


@transaction.atomic
def call(place, words) -> Call:
    """Somebody calls for help for their team. If somebody else in it was faster, that call stands."""
    event, member = place.event, membership_of(place)
    if member is None:
        raise HelpError("You're not in a team.")
    if not can_call(event):
        raise HelpError("Teams can call for help here while the event is on.")
    try:
        with transaction.atomic():
            made = Call.objects.create(team=member.team, asked_by=place.person, words=words)
    except IntegrityError:
        return member.team.calls.open().get()
    _tell_the_mentor(made, event)
    return made


def _tell_the_mentor(made, event) -> None:
    team, mentor = made.team, made.team.mentor
    if mentor is None or not rules_of(event).mentors_too:
        return
    if Call.objects.open().filter(team__event=event, team__mentor=mentor, taken_at=None).exclude(pk=made.pk).exists():
        return
    room = team.room.name if team.room else ""
    send_letter(
        mentor, f"{team.name} needs help{f' in {room}' if room else ''}", f"{team.name}, a team that you mentor at {event.title}, needs help:",
        Words(made.words), Facts([("Room", room)] if room else []), Button("Open my teams", way_in(mentor, reverse("mentor_teams", args=[event.slug]))),
        "Tap \"I'm coming\" there, and the team sees it.", event=event, about="needs-help", no_use_after=made.asked_at + EMAIL_HELPS_FOR,
        dedupe_key=f"help-{team.pk}-{in_words(made.asked_at, 'Y-m-d-H')}",
    )


@transaction.atomic
def take(made, by) -> Call:
    """Somebody is on the way to the team."""
    made = Call.objects.select_for_update(of=["self"]).select_related("team", "taken_by").get(pk=made.pk)
    if made.solved_at:
        raise HelpError(f"{made.team.name} doesn't need help any more.")
    if made.taken_by and made.taken_by != by:
        raise HelpError(f"{made.taken_by.display_name} is on the way to {made.team.name} already, since {in_words(made.taken_at, CLOCK)}.")
    if not made.taken_at:
        made.taken_by, made.taken_at = by, timezone.now()
        made.save(update_fields=["taken_by", "taken_at"])
    return made


@transaction.atomic
def solve(made) -> Call:
    """What was wrong is solved, says the team or whoever helped it."""
    if not made.solved_at:
        made.solved_at = timezone.now()
        made.save(update_fields=["solved_at"])
    return made


@transaction.atomic
def set_who_gets_them(event, people, *, mentors_too: bool) -> None:
    """These people get every call, besides the organisers. mentors_too: each mentor gets the calls of their own teams."""
    pick_for(ANSWERS, event, people)
    if rules_of(event).mentors_too != mentors_too:
        HelpRules.objects.update_or_create(event=event, defaults={"mentors_too": mentors_too})


def set_up_like(event, old, how_far) -> None:
    """At a new event the mentors get the calls of their teams if they did at another one. Whoever was picked there has no job here yet."""
    if chosen := HelpRules.objects.filter(event=old).first():
        HelpRules.objects.update_or_create(event=event, defaults={"mentors_too": chosen.mentors_too})
