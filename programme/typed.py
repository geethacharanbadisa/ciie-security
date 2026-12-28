"""The plan of the day as somebody types it: one line for each thing, with its time first.

    9:00 AM Registration at the gate
    10:00 AM to 11:00 AM Opening, main hall
    12:30 AM Midnight snack

A time that is earlier than the one on the line before is on the next day. At an event of several days a line can also name the day
of the lines below it, such as "Sat 23 Jan" or "Day 2". Lists that were copied from a chat or a table are fine too.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.utils import timezone
from django.utils.dates import MONTHS, MONTHS_3, WEEKDAYS, WEEKDAYS_ABBR
from django.utils.text import Truncator

from ops.moments import CLOCK, in_words

DAY = "D j M"
MOST = 100  # lines
CLOCK_TIME = re.compile(r"(\d{1,2})(?:[:.](\d{2}))?(?:\s*(a\.?m|p\.?m|noon|midnight)\b\.?)?(?!\w)", re.IGNORECASE)
UNTIL = re.compile(r"\s*(?:[-–—]|to\b|till\b|until\b)\s*", re.IGNORECASE)
IN_FRONT = re.compile(r"^[\s•·*>–—-]*(?:\d{1,2}[.)]\s+(?=\d))?")  # what chats and lists put before a line: a dot, a dash, a number
NAMES_OF_DAYS = {str(name).lower() for names in (MONTHS, MONTHS_3, WEEKDAYS, WEEKDAYS_ABBR) for name in names.values()} | {"day"}


@dataclass
class Line:
    starts_at: datetime
    ends_at: datetime | None
    words: str


class PlanError(Exception):
    """What can't be understood, with a sentence for each thing that is wrong."""

    def __init__(self, *sentences):
        super().__init__(" ".join(sentences))
        self.sentences = list(sentences)


class NoHalf(Exception):
    """A time that could be in the morning or in the evening."""


def days_of(event) -> list[date]:
    first, last = timezone.localdate(event.starts_at), timezone.localdate(event.ends_at)
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def as_typed(points, days) -> str:
    """These points of a plan, so that somebody can change them and read() understands them."""
    lines, day = [], None
    for point in points:
        if len(days) > 1 and timezone.localdate(point.starts_at) != day:
            day = timezone.localdate(point.starts_at)
            lines += [*([""] if lines else []), in_words(point.starts_at, DAY)]
        until = f" to {in_words(point.ends_at, CLOCK)}" if point.ends_at else ""
        lines.append(f"{in_words(point.starts_at, CLOCK)}{until} {point.words}")
    return "\n".join(lines)


def read(text, days, longest) -> list[Line]:
    """The plan of an event on these days, in the order of the times. longest: how many letters a thing can have."""
    typed = [line for line in (IN_FRONT.sub("", line).strip() for line in text.splitlines()) if line]
    if len(typed) > MOST:
        raise PlanError(f"A plan has at most {MOST} lines.")
    clocks = [found for line in typed if _day_in(line, days) is None and (found := CLOCK_TIME.match(line))]
    is_24 = any(int(found[1]) > 12 for found in clocks) and not any(found[3] for found in clocks)  # none has AM or PM, and 14:00 is there
    lines, wrong, without_half, day, last = [], [], [], days[0], None
    for line in typed:
        if named := _day_in(line, days, since=day) or _day_in(line, days):
            day, last = named, None
            continue
        quoted = f"\"{Truncator(line).chars(40)}\""
        try:
            starts, ends, words = _parts(line, is_24)
        except NoHalf:
            without_half.append(quoted)
            continue
        except PlanError as why:
            wrong.append(f"{quoted} {why}")
            continue
        if last and starts < last:
            day += timedelta(days=1)
        last = starts
        if day > days[-1]:
            wrong.append(f"{quoted} is earlier than the line above it, and the event has no day after that. Look at the order, and at AM and PM.")
            break
        if not words:
            wrong.append(f"{quoted} says when, but not what.")
        elif len(words) > longest:
            wrong.append(f"{quoted} is too long: {longest} letters are the most.")
        else:
            lines.append(Line(_moment(day, starts), ends and _moment(day + timedelta(days=ends <= starts), ends), words))
    if len(without_half) == 1:
        wrong.insert(0, f"{without_half[0]} needs AM or PM after the time.")
    elif without_half:
        wrong.insert(0, f"{len(without_half)} lines need AM or PM after the time, such as {without_half[0]}.")
    if wrong:
        raise PlanError(*wrong)
    return sorted(lines, key=lambda line: line.starts_at)


# --- Times ------------------------------------------------------------------------------------------


def _moment(day, at) -> datetime:
    return timezone.make_aware(datetime.combine(day, at))


def _parts(line, is_24) -> tuple[time, time | None, str]:
    """(from when, until when, what) of a line."""
    if _is_a_day(line):
        raise PlanError("is not a day of this event.")
    first = CLOCK_TIME.match(line)
    if not first:
        raise PlanError("doesn't begin with a time, such as 9:00 AM.")
    rest, starts, ends = line[first.end():], _could_be(*first.groups(), is_24), []
    second = CLOCK_TIME.match(rest, until.end()) if (until := UNTIL.match(rest)) else None
    if second and (second[2] or second[3]):  # "9 AM - 5 teams come" has no second time
        rest, ends = rest[second.end():], _could_be(*second.groups(), is_24)
    if len(starts) > 1 and len(ends) != 1:
        raise NoHalf
    # Where only one of the two times says which half of the day it is, the other one is as near to it as can be.
    start = starts[0] if len(starts) == 1 else min(starts, key=lambda at: _minutes_from(at, ends[0]))
    end = min(ends, key=lambda at: _minutes_from(start, at), default=None)
    words = re.sub(r"\s*[\t|]\s*", ", ", rest.strip(" \t|:;,.*_-–—"))
    return start, end if end != start else None, " ".join(words.split())


def _could_be(hour, minutes, half, is_24) -> list[time]:
    """The time that somebody typed, or both that it could be when they said nothing about the half of the day."""
    hour, minutes, half = int(hour), int(minutes or 0), (half or "").lower().replace(".", "")
    at_twelve = half in ("noon", "midnight")
    if hour > 23 or minutes > 59 or (at_twelve and (hour, minutes) != (12, 0)) or (half == "am" and hour > 12) or (half == "pm" and not hour):
        raise PlanError("has a time that no clock shows.")
    if not half and 1 <= hour <= 12 and not is_24:
        return [time(hour % 12, minutes), time(hour % 12 + 12, minutes)]
    if half in ("pm", "noon"):
        hour = hour % 12 + 12
    elif half:
        hour %= 12
    return [time(hour, minutes)]


def _minutes_from(one, other) -> int:
    return ((other.hour - one.hour) * 60 + other.minute - one.minute) % (24 * 60)


# --- Lines that name a day --------------------------------------------------------------------------


def _in_small_letters(line) -> str:
    """"Saturday, 23rd January 2027:" as "saturday 23 january"."""
    line = re.sub(r"\b(\d{1,2})(?:st|nd|rd|th)\b", r"\1", line.lower())
    return " ".join(re.sub(r"\b20\d\d\b|[^\w]+", " ", line).split())


def _day_in(line, days, since=date.min) -> date | None:
    """The day that this line names, if it is a line for a day: the first one that can be meant, from the day since on."""
    line = _in_small_letters(line)
    return next((day for n, day in enumerate(days, start=1) if day >= since and line in _names_of(day, n)), None)


def _names_of(day, n) -> set[str]:
    """Every way to write one of the days of an event: "sat", "saturday 23 january", "jan 23", "day 2 sat" and so on."""
    weekdays = ["", str(WEEKDAYS_ABBR[day.weekday()]).lower(), str(WEEKDAYS[day.weekday()]).lower()]
    months = [str(MONTHS_3[day.month]).lower(), str(MONTHS[day.month]).lower()]
    dates = ["", *(f"{day.day} {month}" for month in months), *(f"{month} {day.day}" for month in months)]
    names = {" ".join(f"{number} {weekday} {on}".split()) for number in ("", f"day {n}") for weekday in weekdays for on in dates}
    return names - {""}


def _is_a_day(line) -> bool:
    words = _in_small_letters(line).split()
    return any(word in NAMES_OF_DAYS for word in words) and all(word in NAMES_OF_DAYS or word.isdecimal() for word in words)
