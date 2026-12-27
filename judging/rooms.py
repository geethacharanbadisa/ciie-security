"""Which room a team is in, when that is also where its judges go: rooms for all teams at once, and moving teams safely.

The rule of a hackathon: in one round, all of one faculty member's teams are in one room. At the other kinds of event a judge
can have teams in several rooms, and goes from one to the next.
"""

from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from teams.models import Room, Team
from teams.services import TeamError, set_mentor

from .models import Assignment
from .selectors import groups_in


# --- Rooms for all teams at once ------------------------------------------------------------------


@dataclass
class Plan:
    rooms: list  # [(room, [groups], teams used)]
    errors: list
    warnings: list

    def assignments(self):
        return {t.pk: room for room, groups, _ in self.rooms for g in groups for t in g.teams}


def plan_rooms(round_) -> Plan:
    """Pack the groups into rooms, biggest first, each into the room with the most space left (rooms fill evenly)."""
    event = round_.event
    rooms = list(Room.objects.filter(event=event).order_by("block", "floor", "name"))
    errors, warnings = [], []
    usable = [r for r in rooms if r.capacity]
    for r in rooms:
        if not r.capacity:
            warnings.append(f"{r.name} has no max teams, so it isn't used. Set it on the Rooms page.")
    groups = sorted(groups_in(round_), key=lambda g: (-g.size, g.who()))
    total = sum(g.size for g in groups)
    if not usable:
        return Plan([], ["Add rooms with a max number of teams first."], warnings)
    capacity = sum(r.capacity for r in usable)
    if total > capacity:
        errors.append(f"{total} teams, but the rooms hold {capacity} in total. Add rooms or raise their max teams.")
    largest = max(r.capacity for r in usable)
    for g in groups:
        if g.size > largest:
            errors.append(f"{g.who()}'s {g.size} teams must share one room, but the largest room holds {largest}. "
                          "Add a bigger room, or allocate fewer teams to them.")
    if errors:
        return Plan([], errors, warnings)
    space = {r.pk: r.capacity for r in usable}
    placed = {r.pk: [] for r in usable}
    for g in groups:
        candidates = [r for r in usable if space[r.pk] >= g.size]
        if not candidates:
            errors.append(f"{g.who()}'s {g.size} teams don't fit in what's left of any room. Add a room or raise max teams.")
            continue
        room = max(candidates, key=lambda r: (space[r.pk], -usable.index(r)))
        space[room.pk] -= g.size
        placed[room.pk].append(g)
    if errors:
        return Plan([], errors, warnings)
    return Plan([(r, placed[r.pk], r.capacity - space[r.pk]) for r in usable], [], warnings)


@transaction.atomic
def apply_plan(round_) -> int:
    plan = plan_rooms(round_)
    if plan.errors:
        raise ValidationError(plan.errors)
    moved = 0
    for team_pk, room in plan.assignments().items():
        moved += Team.objects.filter(pk=team_pk).exclude(room=room).update(room=room)
    return moved


# --- Moving teams by hand -------------------------------------------------------------------------


def why_not_move(teams, room) -> list[str]:
    """Why these teams can't go to this room together, or []: they don't fit, or, at a hackathon, someone who judges them would
    have teams in two rooms in one round."""
    reasons, moving, one = [], {team.pk for team in teams}, teams[0] if len(teams) == 1 else None
    there = room.teams.exclude(pk__in=moving).count()
    if room.capacity and there + len(moving) > room.capacity:
        reasons.append(f"{room.name} already has {there} of {room.capacity} teams." if one else
                       f"{room.name} holds {room.capacity} teams; {there} are already there and you picked {len(moving)}.")
    if not room.event.is_hackathon:
        return reasons
    judging = Assignment.objects.filter(team__in=moving).select_related("faculty__person", "round")
    for a in {(a.round_id, a.faculty_id): a for a in judging}.values():
        if not Assignment.objects.filter(round=a.round, faculty=a.faculty).exclude(team__in=moving).exclude(team__room=room).exists():
            continue
        reasons.append(f"{a.faculty} judges {one.name} and other teams in {a.round}; moving only this team would put "
                       "them in two rooms. Move their whole group instead." if one else
                       f"{a.faculty} judges teams in {a.round} that you didn't pick; moving only some of them would "
                       "put that faculty member in two rooms. Tick all their teams, or move their whole group.")
    return reasons


@transaction.atomic
def save_team(team, *, by) -> Team:
    """Save what an organiser changed about a team, or a new one. TeamError says why it can't go to its new room, or that
    another team was faster to take its name."""
    before = Team.objects.filter(pk=team.pk).first()
    if before and team.room and team.room_id != before.room_id and (reasons := why_not_move([before], team.room)):
        raise TeamError(" ".join(reasons), box="room")
    try:
        with transaction.atomic():
            team.save()
    except IntegrityError:
        raise TeamError("Another team already has this name or number.", box="name") from None
    if team.event.has("mentors"):
        set_mentor(team, team.mentor, team.mentor_name, by=by)
    return team


@transaction.atomic
def put_in_room(team, room) -> list[str]:
    """Move a team without asking, as an Excel sheet does, and say which judges have teams in two rooms in one round then."""
    warnings = []
    if (room and room.pk) == team.room_id:
        return warnings
    if team.event.is_hackathon:
        for sheet in team.assignments.select_related("faculty__person", "round"):
            others = Assignment.objects.filter(round=sheet.round, faculty=sheet.faculty).exclude(team=team)
            if others.exclude(team__room=room).exists():
                warnings.append(f"{sheet.faculty} judges {team.name} in {sheet.round}, and also teams in other rooms; after this move they "
                                "would judge in two rooms. Change the allocation too.")
    team.room = room
    team.save(update_fields=["room"])
    return warnings


@transaction.atomic
def move_group(round_, faculty, room):
    """Move every team in this faculty member's group (for this round) to room, if it fits."""
    group = next((g for g in groups_in(round_) if faculty in g.judges), None)
    if group is None:
        raise ValidationError(f"{faculty} has no teams in {round_}.")
    if room.capacity:
        staying = room.teams.exclude(pk__in=[t.pk for t in group.teams]).count()
        if staying + group.size > room.capacity:
            raise ValidationError(f"{room.name} holds {room.capacity} teams; {staying} are already there and this group has {group.size}.")
    Team.objects.filter(pk__in=[t.pk for t in group.teams]).update(room=room)
    return group
