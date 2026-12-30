"""The stops of an event, from its page on the website to the report: where each one stands, and the button that opens it.

Which stops there are depends on the event's blocks (events/blocks.py), and which buttons on what someone may do there.
"""

from dataclasses import dataclass, field

from django.db.models import Count, Q
from django.urls import reverse
from django.utils.text import capfirst, get_text_list

from access.models import EventJob
from attendance.selectors import (
    anyone_came, as_it_stands, days_without_a_list, lists_of, open_lists, rounds_without_a_list, times_in_rooms, where_to_tick,
)
from certificates.selectors import rules_of as certificate_rules
from events.models import Event
from events.selectors import places
from feedback.selectors import how_it_was
from helpdesk.models import Call
from helpdesk.selectors import open_calls
from judging.allocation import without_a_judge
from judging.models import Assignment
from judging.rubric import eligible_teams, sheets_of
from judging.selectors import a_round_is_over, many_change_floors, marking_is_over, waiting_to_go_on
from mailer.models import OutboxEmail
from notices.selectors import to_send
from ops.moments import in_words, nearby
from ops.words import counted
from programme.selectors import news_of, plan_of
from registrations.answers import unanswered
from reports.selectors import report_of, what_is_left
from results.selectors import prizes
from teams.selectors import category_names, problems_are_out, rules_of, work_of
from times.selectors import round_to_plan, times_in, without_a_time

from .words import moment

Stage, Job, Status = Event.Stage, EventJob.Job, OutboxEmail.Status
ADMIN = "admin"  # instead of a right, for what only an admin does


@dataclass
class Stop:
    title: str
    icon: str
    says: str  # where it stands
    url: str = ""
    button: str = ""
    links: list[tuple[str, str]] = field(default_factory=list)  # the other pages of this stop: [(words, address)]
    signup: str = ""  # "open" or "closed", where whoever runs the event can switch it
    missing: bool = False  # the event can't go well before something is done here
    urgent: int = 0  # 1 for what can't wait at all, then 2 and so on; 0 for what nobody waits for right now
    now: bool = False  # the one to go to next: the most urgent, or else the first where something is missing
    on_the_day: int = 0  # its place among what somebody needs while the event is on: 1 comes first, and 0 is for what nobody needs then
    afterwards: int = 0  # the same for once it is over


def in_groups(event, stops) -> list[tuple[str, list[Stop]]]:
    """While the event is on, what somebody needs on that day comes first, under a heading of its own, with the one to go to next on top.
    Once it is over, how it went and what is left to do come first."""
    if not (event.is_on or event.is_over) or event.status != Event.Status.PUBLISHED:
        return [("", stops)]
    heading, place = ("Today", lambda stop: stop.on_the_day) if event.is_on else ("After the event", lambda stop: stop.afterwards)
    first = sorted((stop for stop in stops if place(stop) or stop.now), key=lambda stop: (not stop.now, place(stop)))
    return [(heading, first), ("Everything else", [stop for stop in stops if stop not in first])]


def stops_of(event, rights) -> list[Stop]:
    """In the order in which an event goes through them, with only what this person may open."""
    makers = [_page, _who_does_what, _people, _questions, _teams, _problems, _ideas, _rooms, _judging, _times, _plan, _emails, _news, _help,
              _who_came, _winners, _certificates, _how_was_it, _report]
    if event.status == Event.Status.CANCELLED:
        makers = [_page, _who_does_what, _people, _teams, _emails, _news]
    stops = []
    for make in makers:
        if stop := make(event, rights):
            stops.append(stop)
    if event.status == Event.Status.PUBLISHED:
        next_up = sorted((stop for stop in stops if stop.urgent), key=lambda stop: stop.urgent) or [stop for stop in stops if stop.missing]
        for stop in stops:
            stop.now = stop in next_up[:1]
    return stops


def _to(name, event, *args) -> str:
    return reverse(name, args=[event.slug, *args])


# --- Before the event -------------------------------------------------------------------------------


def _page(event, rights) -> Stop:
    says = {
        Stage.DRAFT: "A draft. It is not on the website yet.",
        Stage.WAITING: "It waits for an admin's yes. It is not on the website yet.",
        Stage.CANCELLED: "The website says that this event was cancelled.",
    }.get(event.stage, "For practice. Only the organisers can see it." if event.is_practice else "Everyone can see it on the website.")
    stop = Stop("The event's page", "calendar", says, event.get_absolute_url(), "See the page")
    if rights.can("edit_event"):
        stop.links = [("Name and text", _to("event_what", event)), ("When and where", _to("event_when", event)), ("Who can come", _to("event_who", event))]
    if rights.is_admin:
        stop.links.append(("What it has", _to("event_blocks", event)))
    return stop


def _who_does_what(event, rights) -> Stop:
    jobs = dict(event.jobs.active().values_list("job").annotate(n=Count("pk")))
    found = [counted(jobs[job.value], job.label.lower()) for job in Job if job.value in jobs]
    stop = Stop("Who does what", "users", f"{get_text_list(found, 'and')}." if found else "Nobody helps yet.", _to("event_people", event), "See who helps")
    asking = event.faculty_requests.waiting().count() if event.has("judges") and rights.can("approve_requests") else 0
    if asking:
        stop.says += f" {counted(asking, 'person asks', 'people ask')} to be a judge."
        stop.links.append(("Answer them", reverse("faculty_requests")))
    return stop


def _people(event, rights) -> Stop:
    n, signs_up = places(event).count(), event.has("signup") and not event.is_walk_in and not event.is_over
    says = f"{counted(n, 'person has', 'people have')} a place." if n else "Nobody has a place yet."
    if event.is_walk_in:
        says = f"Nobody signs up. {counted(n, 'person is', 'people are')} on the list." if n else "Nobody signs up. Whoever comes goes on the list."
    elif signs_up and event.status == Event.Status.PUBLISHED:
        is_open, why = event.registration_state()
        says += " Sign-up is open." if is_open else f" {why}"
    stop = Stop("People", "ticket", says, _to("participants", event), "See the people")
    if signs_up and event.status != Event.Status.CANCELLED:
        stop.signup = "open" if event.registration_enabled else "closed"
    if event.has("excel") and rights.can("import"):
        stop.links.append(("Upload an Excel sheet", f"{_to('upload_start', event)}?kind=students"))
    if event.is_hackathon and rights.can("email_people"):
        stop.links.append(("Email them how to sign in", _to("event_invites", event)))
    return stop


def _questions(event, rights) -> Stop | None:
    if not event.has("questions") or not rights.can("edit_event"):
        return None
    questions, people = list(event.questions_asked()), places(event).only("event", "answers")
    change = _to("event_questions", event), "Change the questions"
    if not questions or not people:
        return Stop("Questions at sign-up", "question", f"{counted(len(questions), 'question')}." if questions else "No extra questions.", *change)
    says, missing = f"{counted(len(questions), 'question')}.", sum(bool(unanswered(place, questions)) for place in people)
    if missing:
        says += f" {counted(missing, 'person still has', 'people still have')} to answer."
    return Stop("Questions at sign-up", "question", says, _to("event_answers", event), "See the answers", links=[change[::-1]])


def _teams(event, rights) -> Stop | None:
    if not event.has("teams"):
        return None
    n, alone = event.teams.count(), places(event).filter(team_membership=None).count()
    says = f"{counted(n, 'team')}." if n else "No teams yet."
    if alone:
        says += f" {counted(alone, 'person is', 'people are')} not in a team."
    stop = Stop("Teams", "users", says, _to("event_teams", event), "See the teams")
    if event.has("excel") and rights.can("import"):
        stop.links.append(("Upload teams", f"{_to('upload_start', event)}?kind=teams"))
    return stop


def _problems(event, rights) -> Stop | None:
    if not event.has("problems"):
        return None
    n, teams, categories = event.problems.count(), event.teams.count(), category_names(event)
    if not n:
        return Stop("Problem statements", "lightbulb", "None yet. Each team picks one from your list.", _to("event_problems", event),
                    "Make the list" if rights.can("edit_teams") else "See the list", missing=not event.is_over and not event.is_hackathon)
    says = counted(n, "problem statement") + (f" in {counted(len(categories), 'category', 'categories')}." if categories else ".")
    if not problems_are_out(event):
        says += f" Teams see them from {moment(rules_of(event).problems_from)}."
    elif teams:
        says += f" {event.teams.exclude(problem=None).count()} of {counted(teams, 'team')} have picked one."
    return Stop("Problem statements", "lightbulb", says, _to("event_problems", event), "See the list")


def _ideas(event, rights) -> Stop | None:
    if not event.has("ideas"):
        return None
    one, title = event.idea_word, f"{event.idea_word.capitalize()}s"
    teams, work = event.teams.count(), work_of(event)
    sent, what = event.teams.with_everything(work.needed).count(), "everything" if work.needed else f"their {one}"
    says = f"{sent} of {counted(teams, 'team')} have sent in {what}." if teams else f"Teams send in their {one} here."
    if work.ideas_from:
        says = f"Teams send in their {one} from {moment(work.ideas_from)} until {moment(work.until)}."
    elif not work.closed and not event.is_over:
        says += f" They can until {moment(work.until)}."
    can_send = bool(teams) and not work.closed and not work.ideas_from
    return Stop(title, "note", says, _to("event_ideas", event), f"See the {title.lower()}", on_the_day=5 if can_send else 0)


def _rooms(event, rights) -> Stop | None:
    if not event.has("rooms"):
        return None
    n, teams, without = event.rooms.count(), event.teams.count(), event.teams.filter(room=None).count()
    rooms = _to("event_rooms", event), "See the rooms"
    if not n or not teams:
        says = f"{counted(n, 'room')}." if n else "No rooms yet."
        return Stop("Who goes where", "door", says, *rooms, missing=not event.is_over and not n)
    says = f"{counted(n, 'room')}, and {f'{counted(without, "team has", "teams have")} none yet' if without else 'every team has one'}."
    if walking := many_change_floors(event):
        says += f" {counted(walking, 'person has', 'people have')} to change floors."
    return Stop("Who goes where", "door", says, *_who_goes_where(event), links=[rooms[::-1]], missing=not event.is_over and bool(without or walking))


def _who_goes_where(event) -> tuple[str, str]:
    return _to("event_who_goes_where", event), "See who goes where"


# --- Judging ----------------------------------------------------------------------------------------


def _judging(event, rights) -> Stop | None:
    if not event.has("judges"):
        return None
    says, needs, page, button = _next_for_judging(event)
    stop = Stop("Judges and marks", "star-four", says, missing=bool(needs) and not event.is_over, on_the_day=6)
    if needs and all(rights.is_admin if right == ADMIN else rights.can(right) for right in needs):
        stop.url, stop.button = page, button
        stop.urgent = 2 if needs == [ADMIN] or (event.is_on and a_round_is_over(event)) else 0  # the teams wait for the next round
    elif needs:
        stop.says += " Ask an admin to do this."
        stop.url, stop.button = _look_at(needs[0], event)
    elif page:
        stop.url, stop.button, stop.urgent = page, button, 4 if event.is_on else 0
    elif rights.can("see_marks") and Assignment.objects.filter(round__event=event, scores__isnull=False).exists():
        stop.url, stop.button = _to("event_marks", event), "See the marks"
    else:
        stop.url, stop.button = _to("event_rounds", event), "See the rounds"
    stop.links = [("Judges", _judges(event)), ("Rounds", _to("event_rounds", event)),
                  ("Who marks which team", _to("event_judges", event))]
    if rights.can("see_marks"):
        stop.links.append(("Marks", _to("event_marks", event)))
    return stop


def _judges(event) -> str:
    """The list of judges, a part of Who does what."""
    return f"{_to('event_people', event)}#judges"


def _look_at(right, event) -> tuple[str, str]:
    """For someone without this right, which the next thing to do needs: the page where it shows, and its button."""
    return {
        "add_judges": (_judges(event), "See the judges"),
        "edit_rounds": (_to("event_rounds", event), "See the rounds"),
        "edit_allocations": (_to("event_judges", event), "See who marks which team"),
        ADMIN: (_to("event_rounds", event), "See the rounds"),
    }[right]


def _next_for_judging(event) -> tuple[str, list[str], str, str]:
    """(where judging stands, the rights that the next thing to do needs, its page, its button). While judges give marks there is a page to
    look at, but nothing to do, so it needs no right. With nothing left at all there is only the first."""
    rounds = list(event.rounds.prefetch_related("criteria"))
    if not rounds:
        return "What do the judges look at, and how often?", ["edit_rounds"], _to("event_rounds", event), "Set up the judging"
    if not event.jobs.judges().active().exists():
        return "No judges yet.", ["add_judges"], _to("event_people", event), "Add a judge"
    for round_ in rounds:
        if not round_.criteria.all():
            return f"{round_.name} has no mark sheet yet.", ["edit_rounds"], _to("event_round", event, round_.pk), "Make the mark sheet"
    round_ = next((r for r in rounds if r.state == "open"), None) or next((r for r in rounds if r.state != "closed"), rounds[-1])
    if waiting := waiting_to_go_on(rounds):
        over, next_up = waiting
        return f"{over.name} is over. Which teams go on to {next_up.name}?", [ADMIN], _to("event_who_goes_on", event, over.pk), "Choose who goes on"
    teams, alone = eligible_teams(round_).count(), without_a_judge(round_).count()
    if alone and round_.state != "closed":
        page = "event_who_goes_where" if event.has("rooms") else "event_judges"
        return f"{round_.name}: {teams - alone} of {teams} teams have a judge.", ["edit_allocations"], _to(page, event), "Give them judges"
    if round_.state == "not scheduled":
        return f"{round_.name} has no time yet.", ["edit_rounds"], _to("event_round", event, round_.pk), "Choose the time"
    if round_.state == "upcoming":
        return f"{round_.name} opens {moment(round_.opens_at)}.", [], "", ""
    sheets = sheets_of(round_).aggregate(all=Count("pk"), done=Count("submitted_at"), left=Count("faculty", distinct=True, filter=Q(submitted_at=None)))
    until = f" until {nearby(round_.closes_at)}" if round_.state == "open" and round_.closes_at else ""
    page, says = f"{_to('event_judges', event)}?round={round_.pk}", f"{round_.name} is {round_.state}{until}."
    if round_.state == "open" and not sheets["done"]:
        return f"{says} No mark sheet is in yet.", [], page, "See who marks which team"
    says += f" {sheets['done']} of {sheets['all']} mark sheets are in"
    if round_.state == "open" and sheets["left"]:
        return f"{says}, and {counted(sheets['left'], 'judge is', 'judges are')} not done yet.", [], page, "See who is not done"
    return f"{says}.", [], "", ""


def _times(event, rights) -> Stop | None:
    if not event.has("times"):
        return None
    stop, round_ = Stop("Times", "clock", "No times yet.", _to("event_times", event), "See the times"), round_to_plan(event)
    if event.has("judges") and round_ is None:
        stop.says = "No times yet. They come after the first round is made."
        return stop
    times, rest = list(times_in(event, round_)), without_a_time(event, round_)
    is_over = event.is_over or (round_ is not None and round_.state == "closed")
    if times:
        stop.says = f"{f'{round_}: ' if round_ else ''}{counted(len(times), 'team')}, from {moment(times[0].starts_at)}."
        if rest:
            stop.says += f" {counted(len(rest), 'team has', 'teams have')} no time."
    elif is_over:
        stop.says = f"{round_ or 'This event'} had no times."
    elif rest and rights.can("edit_teams"):
        stop.url, stop.button = _to("event_times_give", event), "Give every team a time"
    stop.missing = bool(rest) and not is_over and not event.is_hackathon
    stop.on_the_day = 7 if times or stop.missing else 0
    return stop


def _plan(event, rights) -> Stop | None:
    if not event.has("plan"):
        return None
    n, plan = event.plan.count(), plan_of(event)
    if not n:
        stop = Stop("Plan of the day", "calendar-check", "Nothing is planned yet. Type it once, and everyone can read it.", on_the_day=1)
        if rights.can("edit_event"):
            stop.url, stop.button = _to("day_plan_change", event), "Write the plan"
        return None if event.is_over else stop
    on_now, next_up = [line.words for line in plan.on_now], plan.next_up if event.is_on else []
    says = [f"On now: {', '.join(on_now)}."] if on_now else []
    says += [f"Next: {next_up[0].words}, {next_up[0].when}."] if next_up else []
    return Stop("Plan of the day", "calendar-check", " ".join(says) or f"{counted(n, 'line')}, from {moment(plan.lines[0].starts_at)}.",
                _to("day_plan", event), "See the plan", on_the_day=1)


def _news(event, rights) -> Stop | None:
    if not event.has("news") or not rights.can("edit_event"):
        return None
    news = news_of(event)
    says = f"“{news[0].words}” ({news[0].when})" if news else "One line for everyone, at the top of the event's page. Nobody gets an email."
    return Stop("News", "megaphone", says, _to("event_news", event), "Write a line", on_the_day=4)


def _emails(event, rights) -> Stop | None:
    if not rights.can("email_people"):
        return None
    by_status = dict(event.emails.order_by().values_list("status").annotate(n=Count("pk")))
    sent, failed, ready = by_status.get(Status.SENT, 0), by_status.get(Status.FAILED, 0), len(to_send(event))
    says = f"{counted(sent, 'email')} went out." if sent else "No email went out yet."
    if failed:
        says += f" {failed} didn't."
    if ready:
        says += f" {ready} {'is' if ready == 1 else 'are'} ready for you to send."
    return Stop("Emails", "mail", says, _to("event_emails", event), "Write or remind", afterwards=5 if ready else 0)


# --- On the day, and after --------------------------------------------------------------------------


def _help(event, rights) -> Stop | None:
    if not event.has("help"):
        return None
    stop = Stop("Teams that need help", "lifebuoy", "On the day, a team that is stuck calls for help on its page.", _to("event_help", event),
                "See who needs help", on_the_day=3)
    if rights.is_admin and not event.is_over:
        stop.links = [("Who gets the calls", _to("event_help_people", event))]
    calls = open_calls(event)
    waiting = sum(not call.taken_by_id for call in calls)
    if calls:
        alone = "yet" if waiting == len(calls) else f"to {waiting} of them yet"
        stop.says = f"{counted(len(calls), 'team needs', 'teams need')} help. " + (f"Nobody is on the way {alone}." if waiting else "Somebody is on the way.")
    elif n := Call.objects.filter(team__event=event).count():
        stop.says = f"{counted(n, 'call')} for help, and nobody waits any more."
    elif event.is_over:
        return None
    stop.urgent = 1 if waiting else 0
    return stop


def _who_came(event, rights) -> Stop | None:
    if not event.has("names"):
        return None
    stop = Stop("Who came", "clipboard", _how_many_came(event), on_the_day=2, afterwards=2)
    if event.is_on and not marking_is_over(event) and (event.has_name_lists or open_lists(event).exists() or not places(event).who_came().exists()):
        stop.urgent = 3  # room by room it is, whenever the rooms are open for it
    if event.is_over and rights.can("download") and anyone_came(event):
        stop.links.append(("For the class teachers", _to("event_export", event, "class-teachers")))
    if not event.has_name_lists:
        if rights.is_admin:
            stop.url, stop.button = _to("classroom_lists", event), "Attendance"
        elif rights.can("see_floors"):
            stop.url, stop.button = _to("hackathon_floors", event), "See the rooms"
        return stop
    if rights.can("take_attendance"):
        stop.url, stop.button = where_to_tick(event), "Type ID numbers" if event.is_walk_in else "Tick names"
    if event.has("pass"):
        stop.links.append(("Counts", _to("door_counts", event)))
    stop.links.append(("List to print", _to("who_came_print", event)))
    lists = lists_of(event)
    if rights.can_everywhere("take_attendance") and (len(lists) > 1 or days_without_a_list(event, lists) or rounds_without_a_list(event, lists)):
        stop.links.append(("Lists", _to("name_lists", event)))
    return stop


def _how_many_came(event) -> str:
    everyone, room_by_room = places(event), not event.has_name_lists
    if room_by_room and (open_now := times_in_rooms(event, open_lists(event))):
        time = open_now[0]
        return f"{time.name}: {time.done} of {counted(len(time.not_empty), 'room is', 'rooms are')} done, and {counted(time.here, 'person is', 'people are')} here so far."
    if event.is_over or room_by_room:
        came = everyone.who_came().count()
        if event.is_walk_in:
            return f"{counted(came, 'person', 'people')} came."
        says = f"{came} of {everyone.count()} were here."
        return f"Attendance is taken room by room. {says}" if room_by_room and not event.is_over else says
    name, here, total = as_it_stands(event)
    if event.is_walk_in:
        says = f"{counted(here, 'person', 'people')} came so far." if here else "nobody has come yet."
    else:
        says = f"{here} of {total} are here." if here else "nobody is ticked yet."
    return f"{name}: {says}" if name else capfirst(says)


def _winners(event, rights) -> Stop | None:
    if not event.has("winners") or not rights.can("edit_event"):
        return None
    chosen = prizes(event)
    if not chosen:
        return Stop("Winners", "trophy", "Nobody yet.", _to("event_winners_choose", event), "Choose the winners",
                    missing=event.is_over and event.has("judges"), urgent=2 if marking_is_over(event) and not event.is_over else 0,
                    on_the_day=8 if marking_is_over(event) else 0, afterwards=1)
    stop = Stop("Winners", "trophy", f"{counted(len(chosen), 'prize')}, on the event's page.", _to("event_winners", event), "See the winners", on_the_day=8, afterwards=1)
    if all(prize.is_shown for prize in chosen):
        return stop
    stop.missing, chosen_by = event.is_over, {result.drafted_by for prize in chosen for result in prize.results if result.status == result.Status.DRAFT}
    if rights.person in chosen_by:
        stop.says = f"{counted(len(chosen), 'prize')}, not on the event's page yet. Someone else looks at them first."
    else:
        stop.says = f"{chosen[0].results[0].drafted_by.display_name} chose them. Are they right? Then everyone can see them."
        stop.button, stop.urgent = "Look at them", 0 if event.is_over else 2
    return stop


def _certificates(event, rights) -> Stop | None:
    if not rights.can("edit_event"):
        return None
    if event.waits_for("certificates"):
        return Stop("Certificates", "certificate", "Coming soon.", afterwards=3)
    if not event.has("certificates"):
        return None
    stop = Stop("Certificates", "certificate", "Everyone who comes gets one, once you give them out.", _to("event_certificates", event),
                "See the certificates", afterwards=3)
    if certificate_rules(event).given_at:
        stop.says = "They are out. Everyone finds theirs on My events." if event.is_over else "Everyone who comes can open theirs once the event is over."
    elif event.is_over and not places(event).who_came().exists():
        stop.says = "Nobody was ticked as here, so nobody gets one."
    elif event.is_over:
        stop.says, stop.button, stop.missing = "They are not given out yet.", "Give them out", True
    return stop


def _how_was_it(event, rights) -> Stop | None:
    if not event.has("feedback"):
        return None
    how, page = how_it_was(event), _to("event_feedback", event)
    if how.said:
        return Stop("How was it?", "star", f"{how.average} of 5 stars, from {counted(len(how.said), 'person', 'people')}.", page, "See what they said", afterwards=4)
    if event.is_over:
        return Stop("How was it?", "star", "Nobody has said anything yet." if how.came else "Nobody was ticked as here, so nobody is asked.", page, "Look at it", afterwards=4)
    return Stop("How was it?", "star", "Show a QR code at the end, and everyone who is there can say it.", page, "Open the QR code")


def _report(event, rights) -> Stop | None:
    if not event.has("report") or not rights.can("edit_event"):
        return None
    report = report_of(event)
    stop = Stop("Report", "file-text", "", _to("event_report", event), "Open the report", afterwards=6)
    if report.handed_in_at:
        stop.says = f"Handed in on {in_words(report.handed_in_at, 'j M')}."
    elif not event.is_over:
        stop.says = "The website fills in most of it. You write the rest after the event."
    else:
        stop.says = what_is_left(event, report)
    stop.missing = event.is_over and not report.handed_in_at
    return stop
