"""What happens in the rooms, floor by floor: which teams and judges are in each, who is here, and how far the marking is."""

from collections import defaultdict
from itertools import groupby

from django.db.models import Prefetch
from django.utils.text import capfirst

from attendance.selectors import last_taken
from judging.rubric import eligible_team_ids
from teams.models import Team, room_order, team_number_order
from teams.selectors import floor_name

from .models import Attendance


def floors(event, round_, on_floor=None, room_ids=None):
    """([(the name of a floor, [what a room shows])], the teams without a room).

    The judges, and whether they are here, are those of this round. Who of a team was here is what was noted last in its classroom.
    How far the marking is says whose marks are in and whose are missing: this never carries any marks. on_floor: only the rooms on
    this one, as Room.on_floor says it. room_ids: only these rooms, for a volunteer."""
    teams = Team.objects.prefetch_related("members__registration__person")
    every_room = list(event.rooms.prefetch_related(Prefetch("teams", teams)))
    rooms = [room for room in every_room if (room_ids is None or room.pk in room_ids) and on_floor in (None, room.on_floor)]
    here = {mark.faculty_id: mark for mark in Attendance.objects.filter(round=round_, undone_at=None, team=None)} if round_ else {}
    came, still_in = last_taken(event), eligible_team_ids(round_) if round_ else None
    sheets, judges = defaultdict(list), defaultdict(set)
    for sheet in round_.assignments.select_related("faculty__person", "team") if round_ else []:
        sheets[sheet.team_id].append(sheet)
        judges[sheet.team.room_id].add(sheet.faculty)

    def about(team):
        marked = sorted(sheets[team.pk], key=lambda sheet: str(sheet.faculty))
        return {
            "team": team, "members": [member.registration.person.display_name for member in team.members.all()], "came": came.get(team.pk),
            "sheets": marked, "missing": [sheet.faculty for sheet in marked if not sheet.is_submitted],
        }

    def seen(room):
        theirs = [about(team) for team in sorted(room.teams.all(), key=team_number_order) if still_in is None or team.pk in still_in]
        return {
            "room": room, "teams": theirs, "judges": [(judge, here.get(judge.pk)) for judge in sorted(judges[room.pk], key=str)],
            "sheets": sum(len(one["sheets"]) for one in theirs), "missing": sum(len(one["missing"]) for one in theirs),
        }

    by_floor = groupby(sorted(rooms, key=room_order), key=lambda room: room.on_floor)
    return [(capfirst(floor_name(one, every_room)), [seen(room) for room in there]) for one, there in by_floor], \
        list(event.teams.filter(room=None).order_by("name"))
