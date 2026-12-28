"""Finding a team: somebody who has a place at an event and no team asks one that has room, and its leader says yes or no.

- All that others see of a team is its name, how many are in it and who it looks for. Its leader sees the name, the branch and the
  year of whoever asks, and what they wrote.
- Somebody can wait for three teams at once. A no is for good, but the leader can still add them.
- A question is open until the leader answers it, until it is taken back, or until whoever asked is in a team.
"""

from django.db import transaction
from django.db.models import Count, QuerySet
from django.utils import timezone

from events.models import Event
from mailer.letters import Facts, Words, send_letter
from registrations.models import Registration
from registrations.notify import about_the_team, own_page

from .models import JoinRequest, Team, team_number_order
from .selectors import closed_reason, membership_of, rules_of, size_limits, who_speaks_for
from .services import TeamError, add_teammate, team_they_lead

AT_ONCE = 3  # teams that somebody can wait for


def can_ask(event) -> bool:
    """Whether people who have no team can ask one to take them."""
    return bool(event.status == Event.Status.PUBLISHED and not event.is_over and rules_of(event).people_can_ask
                and size_limits(event)[1] > 1 and not closed_reason(event))


def teams_with_room(event) -> list[Team]:
    """The teams that somebody can ask, each with its .size. Those that say who they look for come first."""
    teams = event.teams.filter(takes_people=True).annotate(size=Count("members")).filter(size__gt=0, size__lt=size_limits(event)[1])
    return sorted(teams, key=lambda team: (not team.looks_for, team_number_order(team)))


def asked_by(place) -> list[JoinRequest]:
    """What somebody without a team asked, unless they were in that team already: first the teams that still have to answer.
    Each with .is_full, which its team may be by now."""
    largest = size_limits(place.event)[1]
    asked = place.join_requests.exclude(said_yes=True).select_related("team").annotate(size=Count("team__members"))
    asked = sorted(asked, key=lambda one: (one.said_yes is False, one.asked_at))
    for one in asked:
        one.is_full = one.size >= largest
    return asked


def teams_to_ask(place) -> list[Team]:
    """The teams that have room, for somebody who is in none, without those that said no. Those that still have to answer them are .asked."""
    said_no = {one.team_id: one.said_yes is False for one in place.join_requests.exclude(said_yes=True)}
    teams = [team for team in teams_with_room(place.event) if not said_no.get(team.pk)]
    for team in teams:
        team.asked = team.pk in said_no
    return teams


def who_asks(team) -> QuerySet[JoinRequest]:
    """What the leader of this team still has to answer."""
    return team.join_requests.filter(
        answered_at=None, registration__status=Registration.Status.CONFIRMED, registration__team_membership=None,
    ).select_related("registration__person")


# --- What somebody without a team does ----------------------------------------------------------


@transaction.atomic
def ask(place, team, words="") -> JoinRequest:
    """Somebody asks this team to take them. Its leader gets an email, unless somebody else waits for an answer there already."""
    event = place.event
    if not can_ask(event):
        raise TeamError(closed_reason(event) or "Nobody can ask a team here any more.")
    if membership_of(place):
        raise TeamError("You're in a team already.")
    before = place.join_requests.filter(team=team).first()
    if before and before.said_yes is False:
        raise TeamError(f"{team.name} said no already. Ask another team.")
    if before and before.answered_at is None:
        return before
    if team not in teams_with_room(event):
        raise TeamError(f"{team.name} has no free place any more.")
    if place.join_requests.filter(answered_at=None).count() >= AT_ONCE:
        raise TeamError(f"You asked {AT_ONCE} teams already. Wait until one answers, or take a question back.")
    somebody_waits = who_asks(team).exists()
    question, _ = JoinRequest.objects.update_or_create(
        team=team, registration=place, defaults={"words": words, "asked_at": timezone.now(), "said_yes": None, "answered_at": None})
    if not somebody_waits:
        _tell_the_leader(question, event)
    return question


@transaction.atomic
def take_back(place, team) -> bool:
    """They don't want to join this team any more. False if its leader was faster."""
    return bool(place.join_requests.filter(team=team, answered_at=None).delete()[0])


# --- What the leader of a team does ---------------------------------------------------------------


@transaction.atomic
def answer(leader, pk, *, yes: bool) -> JoinRequest:
    """The leader says yes or no to somebody who asked. A yes puts them in the team, and they get an email."""
    question = who_asks(team_they_lead(leader, closed_reason)).filter(pk=pk).first()
    if question is None:
        raise TeamError("They don't ask any more. They may be in another team by now.")
    if yes:
        add_teammate(leader, question.registration)
    question.said_yes, question.answered_at = yes, timezone.now()
    question.save(update_fields=["said_yes", "answered_at"])
    if yes:
        _tell_them(question, leader)
    return question


@transaction.atomic
def say_who(leader, *, takes_people: bool, looks_for: str) -> Team:
    """Whether others can ask to join the team, and who it looks for."""
    team = team_they_lead(leader, closed_reason)
    team.takes_people, team.looks_for = takes_people, looks_for
    team.save(update_fields=["takes_people", "looks_for"])
    return team


# --- The emails -----------------------------------------------------------------------------------


def _tell_the_leader(question, event) -> None:
    team, person = question.team, question.registration.person
    member = who_speaks_for([team]).select_related("registration__person").first()
    if member is None:
        return
    leader, about = member.registration, f" ({person.studies})" if person.studies else ""
    leader.event = event
    send_letter(
        leader.person, f"{person.display_name} wants to join {team.name}",
        f"{person.display_name}{about} asks whether they can join {team.name} at {event.title}.", Words(question.words),
        f"Your team has {team.members.count()} of {size_limits(event)[1]} people now. Say yes or no on its page.", *own_page(leader),
        event=event, about="wants-to-join", no_use_after=event.ends_at, dedupe_key=f"wants-to-join-{team.pk}-{question.registration_id}",
    )


def _tell_them(question, leader) -> None:
    place, team, event = question.registration, question.team, leader.event
    place.event = event
    send_letter(
        place.person, f"You're in {team.name} now", f"{leader.person.display_name} said yes: you're in {team.name} at {event.title} now.",
        Facts(about_the_team(place)), *own_page(place), event=event, about="joined-a-team", no_use_after=event.ends_at,
    )
