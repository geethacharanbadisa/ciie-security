"""The cards at the top of My events: one for each thing that someone's jobs at events ask of them."""

from dataclasses import dataclass
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from access.models import EventJob
from access.rules import is_admin
from access.selectors import events_where
from attendance.selectors import as_it_stands, classrooms, open_links, where_to_tick
from events.models import Event
from helpdesk.selectors import ANSWERS, in_short, nobody_is_coming, open_calls_for
from judging.selectors import round_to_mark, rounds_to_judge
from ops.words import counted
from registrations.selectors import with_counts
from reports.selectors import report_of, what_is_left
from results.selectors import waiting_to_be_shown
from teams.selectors import teams_to_mentor
from times.selectors import by_time

from .words import moment

EVENTS_SHOWN = 3  # of the ones someone runs; the others are on Run events
CLASSROOMS_SHOWN = 3  # with an attendance link that works now; when there are more, one card opens the list of them
TEAMS_NAMED = 3  # when a mentor has more, the card only says how many
SHOWN_FOR = timedelta(days=30)  # after that, a report that nobody handed in and winners that nobody looked at only wait on the page of the event
NO_TEAMS = "The organisers still have to give you teams."


@dataclass
class Card:
    """One thing to do at one event, with the button that opens it."""

    title: str
    event: Event
    icon: str
    url: str
    button: str
    state: str  # when it is, or until when it can be done
    note: str = ""  # which round, which rooms, how many signed up
    now: bool = False  # it waits for them right now
    over: bool = False  # only there to look back at
    done: int = 0
    total: int = 0
    counted: str = ""  # what done and total are, as in "3 of 8 teams marked"


def cards_for(person) -> list[Card]:
    """What waits for them now comes first, then the rest by the day of the event."""
    jobs = person.jobs.current().exclude(event__status=Event.Status.CANCELLED).select_related("event").prefetch_related("rooms")
    cards = _say_yes(person) + _look_at_winners(person) + _answer_calls(person, jobs) + _run_events(person)
    for job in jobs:
        if job.job == EventJob.Job.JUDGE:
            cards += _give_marks(job)
        elif job.job == EventJob.Job.VOLUNTEER:
            cards += _look_after_rooms(job) if job.event.has("rooms") else _tick_names(job)
        elif job.job == EventJob.Job.MENTOR:
            cards += _mentor_teams(job)
        elif job.job == EventJob.Job.ORGANISER:
            cards += _write_report(job)
    return sorted(cards, key=lambda card: (not card.now, card.event.starts_at))


# --- Teams that need help ---------------------------------------------------------------------------


def _answer_calls(person, jobs) -> list[Card]:
    """For whoever gets every call for help: a card while a team waits and nobody is on the way. Those who were picked for it, and don't
    run the event, have the card all the time."""
    waiting = nobody_is_coming(events_where(person, ANSWERS))
    runs = {job.event_id for job in jobs if job.job == EventJob.Job.ORGANISER}
    picked = {job.event for job in jobs if job.event_id not in runs and job.allows(ANSWERS) and job.event.has("help") and not job.event.is_over}
    return [_calls_at(event, waiting.get(event, [])) for event in sorted({*waiting, *picked}, key=lambda event: event.starts_at)]


def _calls_at(event, calls) -> Card:
    card = Card("Answer calls for help", event, "lifebuoy", reverse("event_help", args=[event.slug]), "See the calls", moment(event.starts_at),
                note="Nobody needs help right now." if event.is_on else "Teams that are stuck call for help on the day.")
    if calls:
        card.title, card.button, card.now = f"{counted(len(calls), 'team needs', 'teams need')} help", "See who needs help", True
        card.state, card.note = f"Since {moment(calls[0].asked_at)}", in_short(calls)
    return card


# --- Judges -----------------------------------------------------------------------------------------


def _give_marks(job) -> list[Card]:
    event, rounds = job.event, rounds_to_judge(job)
    card = Card("Give marks", event, "star-four", reverse("judge_teams", args=[event.slug]), "See my teams", moment(event.starts_at))
    if not rounds:
        card.note = NO_TEAMS
        return [] if event.is_over else [card]
    shown = round_to_mark(rounds)
    card.note = " · ".join([shown.round.name, *shown.rooms, *_next_team(event, shown)])
    card.done, card.total, card.counted = shown.done, len(shown.assignments), "teams marked"
    if shown.round.state == "open":
        card.state = f"Open until {moment(shown.round.closes_at)}" if shown.round.closes_at else "Open now"
        if not shown.finished:
            card.now, card.button = True, "Give marks"
    elif shown.round.state == "upcoming":
        card.state = f"Opens {moment(shown.round.opens_at)}"
    else:
        card.state = "Closed" if shown.round.state == "closed" else "Not open yet"
        card.over = event.is_over
    return [card]


def _next_team(event, judged) -> list[str]:
    """When the next team of this judge is on, and which one it is, if the teams have times."""
    left = [sheet for sheet in by_time(event, judged.round, judged.assignments) if sheet.time and not sheet.submitted_at]
    return [f"{left[0].team.name} is on {moment(left[0].time.starts_at)}"] if left else []


# --- Volunteers -------------------------------------------------------------------------------------


def _look_after_rooms(job) -> list[Card]:
    event, today = job.event, reverse("hackathon_volunteer_today", args=[job.event.slug])
    rooms = ", ".join(room.name for room in job.rooms.all())
    card = Card("Look after my rooms", event, "door", today, "Open my rooms", moment(event.starts_at),
                note=rooms or "An organiser still has to give you rooms.", over=event.is_over)
    links = open_links(job.person, event)
    if len(links) > CLASSROOMS_SHOWN:
        return [Card("Take attendance", event, "clipboard", today, "Choose a classroom", "Open now", note=f"{len(links)} classrooms", now=True), card]
    return [*(_take_attendance(event, row) for row in (classrooms(event, links) if links else [])), card]


def _take_attendance(event, row) -> Card:
    """One of their rooms. Once somebody has saved it, the card says how many are here."""
    on = row.list
    return Card("Take attendance", event, "clipboard", on.get_absolute_url(), "Take attendance", f"Open until {moment(on.closes_at)}",
                note=f"{on.room.name} · {on.name}", now=True, done=row.here, total=row.total if row.is_taken else 0, counted="are here")


def _tick_names(job) -> list[Card]:
    if not job.allows("take_attendance"):
        return []
    event = job.event
    name, here, total = as_it_stands(event)
    card = Card("Tick names", event, "clipboard", where_to_tick(event), "Tick names", moment(event.starts_at),
                note=" · ".join(filter(None, [name, event.venue])), now=event.is_on, done=here, total=total, counted="are here")
    if event.is_walk_in:  # there is nobody to wait for, so there is no bar either
        card.title = card.button = "Type ID numbers"
        card.note, card.total = " · ".join(filter(None, [card.note, here and f"{here} came"])), 0
    return [card]


# --- Mentors ----------------------------------------------------------------------------------------


def _mentor_teams(job) -> list[Card]:
    event, teams = job.event, [team.name for team in teams_to_mentor(job)]
    if event.is_over and not teams:
        return []
    note = ", ".join(teams) if len(teams) <= TEAMS_NAMED else f"{len(teams)} teams"
    card = Card("Mentor my teams", event, "users", reverse("mentor_teams", args=[event.slug]), "Open my teams",
                moment(event.starts_at), note=note or NO_TEAMS, over=event.is_over)
    if not job.allows(ANSWERS) and (waiting := [call for call in open_calls_for(job) if not call.taken_by_id]):  # or the card with every call says it
        card.title, card.icon, card.now = f"{counted(len(waiting), 'team needs', 'teams need')} you", "lifebuoy", True
        card.state, card.note = f"Since {moment(waiting[0].asked_at)}", in_short(waiting)
    return [card]


# --- Organisers and admins --------------------------------------------------------------------------


def _say_yes(person) -> list[Card]:
    """For admins: the events that wait for a yes."""
    if not is_admin(person):
        return []
    return [Card("Say yes or no", event, "question", reverse("event_check", args=[event.slug]), "Look at it", moment(event.starts_at),
                 note=f"{event.asked_by.display_name if event.asked_by else 'An organiser'} asked {moment(event.asked_at)}", now=True)
            for event in Event.objects.waiting().select_related("asked_by")]


def _look_at_winners(person) -> list[Card]:
    """The events they run where somebody else chose the winners. Everyone can see them once this person has looked at them too."""
    waiting = waiting_to_be_shown(person).filter(pk__in=events_where(person, "edit_event"), ends_at__gte=timezone.now() - SHOWN_FOR)
    return [Card("Look at the winners", event, "trophy", reverse("event_winners", args=[event.slug]), "See the winners", moment(event.starts_at),
                 note="They are chosen. Are they right? Then everyone can see them.", now=True) for event in waiting]


def _run_events(person) -> list[Card]:
    """The next events they run. An admin runs all of them, without having a job there."""
    ahead = events_where(person).filter(ends_at__gte=timezone.now()).exclude(status=Event.Status.CANCELLED).order_by("starts_at")
    if is_admin(person):
        ahead = ahead.filter(asked_at=None)  # the ones that wait have a card of their own
    return [Card("Run the event", event, "gear", reverse("event_home", args=[event.slug]), "Open", moment(event.starts_at),
                 note=f"{_not_out_yet(event)}{_who_is_on_the_list(event)}", now=event.is_on or bool(event.sent_back_note))
            for event in with_counts(ahead)[:EVENTS_SHOWN]]


def _write_report(job) -> list[Card]:
    """The last thing to do for an event: its report, until it is handed in."""
    event = job.event
    if event.is_draft or event.is_practice or not (event.is_over and event.has("report") and job.allows("edit_event")):
        return []
    report = report_of(event)
    if report.handed_in_at or event.ends_at < timezone.now() - SHOWN_FOR:
        return []
    return [Card("Write the report", event, "file-text", reverse("event_report", args=[event.slug]), "Open the report", moment(event.starts_at),
                 note=what_is_left(event, report))]


def _who_is_on_the_list(event) -> str:
    if event.is_walk_in:
        return f"{event.came} came" if event.came else "Open for students"
    return f"{event.registered} {'on the list' if event.only_added else 'signed up'}"


def _not_out_yet(event) -> str:
    if not event.is_draft:
        return ""
    if event.asked_at:
        return "Waiting for an admin's yes · "
    return "An admin wants something changed first · " if event.sent_back_note else "Draft, not on the website yet · "
