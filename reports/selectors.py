"""What stands in the report of an event: what its organisers wrote, what the website counted, and what is still missing.

The page and the Word file (word.py) show the same: first the facts, then the parts.
"""

from collections import Counter
from dataclasses import dataclass, field

from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from django.utils.text import get_text_list

from access.selectors import events_where
from attendance.models import Presence
from attendance.selectors import came_when, first_presences
from events.selectors import places
from feedback.selectors import how_it_was
from ops.moments import CLOCK, in_words
from registrations.models import Registration
from results.models import Result
from results.selectors import prizes

from .models import Report

BLOCK = "report"
FIRST_MONTH = 6  # a new academic year starts in June
QUOTES = 3  # so many of the things that people liked, and of those that should be better, stand in the report
FILLED_IN = ("unit", "faculty_name", "faculty_id", "student_name", "student_id", "objective")  # by the website, until somebody writes it


# --- What the organisers write ----------------------------------------------------------------------


def report_of(event) -> Report:
    """The report of an event. What nobody has written yet is filled in where the website can tell: who runs the event, and
    what its page says about it."""
    report = getattr(event, "report", None) or Report(event=event)
    report.unit = report.unit or settings.CLUB_NAME
    report.objective = report.objective or event.summary
    for job in event.jobs.organisers().active().select_related("person").order_by("pk"):
        person = job.person
        who, number = ("faculty", person.employee_id) if person.is_faculty else ("student", person.student_id)
        if getattr(report, f"{who}_name") in ("", person.display_name):
            setattr(report, f"{who}_name", person.display_name)
            setattr(report, f"{who}_id", getattr(report, f"{who}_id") or number)
    return report


def who_was_in_charge_before(person, event) -> Report | None:
    """The last report of another event of this organiser that names the faculty member in charge: often it is the same one."""
    others = Report.objects.filter(event__in=events_where(person, "edit_event")).exclude(event=event).exclude(faculty_name="")
    return others.order_by("-event__starts_at").first()


# --- What the website counts ------------------------------------------------------------------------


@dataclass
class Numbers:
    """Whoever came counts once, on however many lists they were ticked."""

    registered: int  # who had a place before the day, whether they signed up or were on a list
    came: int
    students: int  # of KL, among those who came
    faculty: int
    each_time: list[tuple[str, int]]  # where attendance was taken more than once
    how: list[tuple[str, int]]  # how they were noted first

    @property
    def who_came(self) -> str:
        """"36 KL students", or "38 people: 36 KL students and 2 faculty members"."""
        kinds = [(self.students, "KL student", "KL students"), (self.faculty, "faculty member", "faculty members"),
                 (self.came - self.students - self.faculty, "person from elsewhere", "people from elsewhere")]
        named = [f"{n} {one if n == 1 else many}" for n, one, many in kinds if n]
        return named[0] if len(named) == 1 else f"{self.came} people{': ' if named else ''}{get_text_list(named, 'and')}"


def numbers_of(event) -> Numbers:
    came = first_presences(event)
    people, how = [presence.registration.person for presence in came], Counter(presence.how for presence in came)
    faculty = sum(person.is_faculty for person in people)
    return Numbers(
        registered=places(event).filter(source__in=Registration.SEAT_SOURCES).count(), came=len(came),
        students=sum(person.is_from_kl and not person.is_faculty for person in people), faculty=faculty, each_time=came_when(event),
        how=[(label, how[key]) for key, label in Presence.How.choices if how[key]])


# --- What stands in it ------------------------------------------------------------------------------


@dataclass
class Part:
    """One part of the report under its heading: paragraphs, or lists of short lines."""

    title: str
    text: str = ""
    lists: list[tuple[str, list[str]]] = field(default_factory=list)  # [(what comes before the lines, the lines)]
    is_written: bool = False  # by the organisers


def academic_year(event) -> str:
    """"2026-27"."""
    starts = timezone.localdate(event.starts_at)
    first = starts.year if starts.month >= FIRST_MONTH else starts.year - 1
    return f"{first}-{(first + 1) % 100:02}"


def _time(event) -> str:
    first, last = in_words(event.starts_at, CLOCK), in_words(event.ends_at, CLOCK)
    is_one_day = timezone.localdate(event.starts_at) == timezone.localdate(event.ends_at)
    return f"{first} to {last}" if is_one_day else f"{first} on the first day to {last} on the last"


def _with_id(name, number) -> str:
    return f"{name} ({number})" if name and number else name


def facts(event, report, numbers) -> list[tuple[str, str]]:
    """[(what it is, what stands there)]: the table at the top. An empty one is still missing."""
    rows = [
        ("Name of the event", str(event)), ("Organised by", report.unit), ("Date", event.days), ("Academic year", academic_year(event)),
        ("Time", _time(event)), ("Place", event.venue), ("Faculty in charge", _with_id(report.faculty_name, report.faculty_id)),
        ("Student lead", _with_id(report.student_name, report.student_id)),
    ]
    if report.guests:
        rows.append(("Speakers and guests", report.guests))
    if not event.is_walk_in:
        rows.append(("Registered", f"{numbers.registered} {'person' if numbers.registered == 1 else 'people'}"))
    rows.append(("Who came", numbers.who_came))
    if numbers.each_time:
        rows.append(("Each time", ", ".join(f"{name}: {n}" for name, n in numbers.each_time)))
    return rows


def parts(event, report) -> list[Part]:
    """What comes below the table. Only a part that somebody has to write stands there while it is empty."""
    found = [Part("Objective", report.objective, is_written=True), Part("What happened", report.happened, is_written=True)]
    if won := prizes(event, only_shown=True):
        found.append(Part("Winners", lists=[("", [f"{prize.name}: {prize.winner}" for prize in won])]))
    found.append(Part("Outcome", report.outcome, is_written=True))
    if event.has("feedback") and (how := how_it_was(event)).said:
        said = [("What people liked:", [one.liked for one in how.liked[:QUOTES]]),
                ("What should be better next time:", [one.better for one in how.better[:QUOTES]])]
        found.append(Part("Feedback", f"{how.average} of 5 stars, from {len(how.said)} of the {how.came} people who came.",
                          [(words, lines) for words, lines in said if lines]))
    return found


# --- What is missing --------------------------------------------------------------------------------


def _winners_wait_for(event) -> str:
    """What has to happen before the winners can stand in the report, or ""."""
    if event.results.exclude(status=Result.Status.PUBLISHED).exists():
        return "someone still has to look at them once more"
    if event.is_over and event.has("winners") and event.has("judges") and not event.results.exists():
        return "nobody has chosen them yet"
    return ""


def _who_came_waits_for(event) -> str:
    """What is wrong with the list of who came, or ""."""
    if not (event.is_over and event.has("names")):
        return ""
    came = places(event).who_came()
    if not came.exists():
        return "nobody is ticked as here"
    forgotten = places(event).filter(results__status=Result.Status.PUBLISHED).exclude(pk__in=came).distinct().count()
    return f"{forgotten} of the winners {'is' if forgotten == 1 else 'are'} not ticked as here" if forgotten else ""


def missing(event, report) -> list[tuple[str, str]]:
    """[(what is still missing, the page where it is filled in)]"""
    names, words = "event_report_names", "event_report_words"
    winners_wait_for, who_came_waits_for = _winners_wait_for(event), _who_came_waits_for(event)
    looked_for = [
        (report.unit, "The club or department", names), (report.faculty_name, "The faculty member in charge", names),
        (report.faculty_id or not report.faculty_name, "The employee ID of the faculty member in charge", names),
        (report.student_name, "The student lead", names), (report.student_id or not report.student_name, "The KL ID of the student lead", names),
        (event.venue, "The place", "event_when"), (report.objective, "What it was for", words), (report.happened, "What happened", words),
        (report.outcome, "What people took away", words),
        (not who_came_waits_for, f"Who came: {who_came_waits_for}", "event_home"),
        (not winners_wait_for, f"The winners: {winners_wait_for}", "event_winners"),
    ]
    return [(what, reverse(page, args=[event.slug])) for is_there, what, page in looked_for if not is_there]


def what_is_left(event, report) -> str:
    """What its organisers still have to do for it, once the event is over."""
    left = len(missing(event, report))
    return f"{left} thing{'s' if left != 1 else ''} to fill in." if left else "Everything is filled in. Download it and hand it in."
