"""What happens in the rooms of a hackathon, floor by floor: which teams and faculty are in each, who is here, and how far the
marking is."""

from collections import defaultdict

from django.db.models import Prefetch

from attendance.selectors import last_taken
from judging.models import Assignment, Round
from judging.rubric import eligible_team_ids
from teams.models import Room, Team

from .models import Attendance


def floors(event, round_, block="", floor="", room_ids=None):
    """[(block, floor, [room view])], each room view with its faculty and teams, who was here, and marking status.

    Whether the faculty are here is about this round; for the teams it is what was noted last in their classroom.
    Marking status is only "submitted or not" per faculty and team: this never carries marks.
    """
    here = {a.faculty_id: a for a in Attendance.objects.filter(round=round_, undone_at=None, team=None)} if round_ else {}
    came = last_taken(event)
    rooms = Room.objects.filter(event=event).order_by("block", "floor", "name")
    if room_ids is not None:
        rooms = rooms.filter(pk__in=room_ids)  # a volunteer: only their rooms
    if block:
        rooms = rooms.filter(block__iexact=block)
    if floor:
        rooms = rooms.filter(floor=floor)
    status = defaultdict(list)  # team_id -> [(faculty, submitted)]
    room_faculty = defaultdict(dict)
    if round_:
        for a in Assignment.objects.filter(round=round_).select_related("faculty__person", "team"):
            status[a.team_id].append((a.faculty, a.submitted_at is not None))
            room_faculty[a.team.room_id][a.faculty_id] = a.faculty
    ids = eligible_team_ids(round_) if round_ else None
    out = defaultdict(list)
    people = Team.objects.order_by("name").prefetch_related("members__registration__person")
    for room in rooms.prefetch_related(Prefetch("teams", people)):
        teams = []
        for t in room.teams.all():
            if ids is not None and t.pk not in ids:
                continue  # did not advance to this round
            marks = sorted(status.get(t.pk, []), key=lambda x: str(x[0]))
            teams.append({
                "team": t, "members": [m.registration.person.display_name for m in t.members.all()],
                "came": came.get(t.pk), "progress": marks,
                "done": bool(marks) and all(s for _, s in marks),
            })
        faculty = [{"faculty": f, "attendance": here.get(f.pk)} for f in sorted(room_faculty[room.pk].values(), key=str)]
        out[(room.block or "?", room.floor or "?")].append({
            "room": room, "teams": teams, "faculty": faculty,
            "submitted": sum(1 for t in teams for _, s in t["progress"] if s), "allocations": sum(len(t["progress"]) for t in teams),
        })
    unroomed = list(Team.objects.filter(event=event, room__isnull=True).order_by("name"))
    return sorted(out.items()), unroomed


def default_round(event):
    rounds = list(Round.objects.filter(event=event))
    return next((r for r in rounds if r.is_open()), None) or (rounds[0] if rounds else None)
