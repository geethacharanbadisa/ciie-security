"""What changed on the website and who changed it, in plain words, from the history that the database keeps of every table that matters.

What somebody changed on one visit of a page is one entry of the list, and visits of the same sort within an hour go together: 60 names
that a volunteer ticks one after another are one entry. A thing has a page of its own with all that ever happened to it.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from django.apps import apps
from django.db import models
from django.db.models import Max, Min, OuterRef, Q, Subquery
from django.utils import timezone
from django.utils.functional import cached_property
from django.utils.text import Truncator, capfirst
from pghistory.models import Context

from access.models import EventJob
from access.parts import PARTS
from events.blocks import BLOCKS
from events.models import Event
from ops.moments import WITH_THE_YEAR, in_words
from people.models import Person

ON_A_PAGE = 30
AT_ONCE = 100  # visits that are looked up at once
MOST = 5  # times that, for one page: then the page ends, however few entries it has
SAME_SORT = timedelta(hours=1)
NAMED = 3  # things of one kind in an entry. When there are more, it only says how many
ACTIONS = {"insert": "Added", "update": "Changed", "delete": "Removed"}
NOT_SHOWN = re.compile("token|secret|^password$|^must_change_password$|^updated_at$")
TEAM, BY_ITSELF = "team", "itself"  # besides the number of a person, for whom to show
NOTES = {"worker": "By itself", "sql-console": "in the SQL console"}
OF_AN_EVENT = re.compile(r"^/(?:manage|e|me|door|faculty|mentor|volunteer)/([\w-]+)/")  # the addresses with the short link of an event in them

# Every table with a history: what one of its rows is called, what many are, and what to fetch with a row to be able to name it.
NAMES = {
    "events.Event": ("event", "events", ()),
    "people.Person": ("person", "people", ()),
    "access.EventJob": ("job at an event", "jobs at events", ("person",)),
    "registrations.Registration": ("place at an event", "places at events", ("person", "event")),
    "teams.Team": ("team", "teams", ()),
    "teams.TeamMember": ("person in a team", "people in teams", ("registration__person", "team")),
    "teams.TeamRules": ("rules for teams", "rules for teams", ()),
    "teams.Room": ("room", "rooms", ()),
    "teams.Problem": ("problem statement", "problem statements", ()),
    "times.TeamTime": ("time of a team", "times of teams", ("team",)),
    "attendance.AttendanceList": ("list of who came", "lists of who came", ("room",)),
    "attendance.Presence": ("name on a list of who came", "names on lists of who came", ("registration__person", "list__room")),
    "attendance.ChangeRequest": ("change that was asked for", "changes that were asked for", ()),
    "hackathon.Attendance": ("name on an old list", "names on old lists", ()),
    "judging.Round": ("round", "rounds", ()),
    "judging.Criterion": ("line of a mark sheet", "lines of mark sheets", ()),
    "judging.Assignment": ("team of a judge", "teams of judges", ("round", "team", "faculty__person")),
    "judging.Score": ("mark", "marks", ("criterion",)),
    "judging.RoundOutcome": ("team that goes on or not", "teams that go on or not", ("team", "round")),
    "results.Result": ("winner", "winners", ("registration__person",)),
    "certificates.CertificateRules": ("rules for certificates", "rules for certificates", ("event",)),
    "certificates.Signer": ("signer of certificates", "signers of certificates", ()),
    "reports.Report": ("report", "reports", ("event",)),
    "programme.Point": ("line of the plan", "lines of the plan", ()),
    "programme.News": ("line of news", "lines of news", ()),
    "helpdesk.HelpRules": ("rules for calls for help", "rules for calls for help", ("event",)),
    "notices.Notice": ("message", "messages", ()),
    "notices.EmailRules": ("rules for emails", "rules for emails", ("event",)),
    "events.Question": ("question at sign-up", "questions at sign-up", ()),
    "events.EventKind": ("kind of event", "kinds of event", ()),
    "access.EventStarter": ("person who may start events", "people who may start events", ("person",)),
    "access.FacultyRequest": ("faculty request", "faculty requests", ()),
    "ops.SiteSettings": ("switches of the website", "switches of the website", ()),
}
WORDS = {key: part.label for parts in PARTS.values() for key, part in parts.items()} | {key: block.label for key, block in BLOCKS.items()}


@dataclass(frozen=True)
class Kind:
    """One of the tables."""

    key: str  # "events.event", for addresses
    one: str
    many: str
    model: type[models.Model]
    needs: tuple

    @property
    def rows(self):
        """Its history: a row for each time that one of its things was added, changed or removed."""
        return self.model.pgh_event_model.objects

    @cached_property
    def fields(self) -> list:
        return [f for f in self.model.pgh_event_model._meta.fields if not f.name.startswith("pgh_") and f.name != "id" and not NOT_SHOWN.search(f.name)]

    def name_of(self, row) -> str:
        """What the thing was called when this row was written, also if it is gone now."""
        thing = self.model()
        for f in row._meta.fields:
            if f.is_relation and f.is_cached(row):
                setattr(thing, f.name, getattr(row, f.name))
            elif not f.name.startswith("pgh_"):
                setattr(thing, f.attname, getattr(row, f.attname))
        return capfirst(Truncator(str(thing)).chars(120))


def kinds() -> dict[str, Kind]:
    return {label.lower(): Kind(label.lower(), one, many, apps.get_model(label), needs) for label, (one, many, needs) in NAMES.items()}


@dataclass
class Line:
    """What happened to one thing, or to many of a kind."""

    action: str
    kind: Kind
    count: int = 1
    name: str = ""
    pk: int | None = None
    was_and_is: list[tuple[str, str, str]] = field(default_factory=list)  # (what, before, now)

    @property
    def says_something(self) -> bool:
        """Not when it was changed there and back, or only in what isn't shown."""
        return self.count > 1 or self.action != ACTIONS["update"] or bool(self.was_and_is)


@dataclass
class Entry:
    """What somebody changed in one go."""

    by: Person | None
    note: str  # where, when it wasn't on a page
    at: datetime
    since: datetime  # when it began, for visits that go together
    event: Event | None = None
    lines: list[Line] = field(default_factory=list)
    things: dict = field(default_factory=dict)  # {(key of the kind, label): {number of the thing: [first row, last row]}}

    def add(self, things) -> None:
        """Older rows of the same sort."""
        for sort, rows in things.items():
            mine = self.things.setdefault(sort, {})
            for pk, (first, last) in rows.items():
                mine[pk] = (first, mine[pk][1] if pk in mine else last)


# --- The list ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Asked:
    """Which changes to show."""

    kind: str = ""
    who: str = ""  # TEAM, BY_ITSELF or the number of a person
    event: str = ""  # its short link
    day: str = ""
    before: str = ""  # only what is older than this moment, to go on from one page to the next


def entries(asked: Asked) -> tuple[list[Entry], str]:
    """The newest entries, and from where to go on to older ones ("" when there are none)."""
    found, of_a_sort, seen = [], {}, None
    for contexts, are_the_last in _in_parts(_visits(asked)):
        changed = _changed(contexts, asked.kind)
        for context in contexts:
            things = changed[context.pk]
            slug = _slug(context)
            sort = (context.metadata.get("user"), context.metadata.get("source"), slug, frozenset(things))
            entry = of_a_sort.get(sort)
            if entry and entry.since - context.created_at <= SAME_SORT:
                entry.add(things)
                entry.since = context.created_at
            elif len(found) == ON_A_PAGE:
                return _told(found), seen.isoformat()
            elif things:
                of_a_sort[sort] = entry = Entry(sort[0], _note(context), context.created_at, context.created_at, slug, things=things)
                found.append(entry)
            seen = context.created_at
    return _told(found), "" if seen is None or are_the_last else seen.isoformat()


def _visits(asked: Asked):
    found = Context.objects.order_by("-created_at")
    if asked.kind in kinds():
        found = found.filter(pk__in=kinds()[asked.kind].rows.exclude(pgh_context=None).values("pgh_context"))
    if asked.who == TEAM:
        team = Person.objects.filter(Q(pk__in=Person.objects.admins()) | Q(pk__in=EventJob.objects.values("person")))
        found = found.filter(metadata__user__in=list(team.values_list("pk", flat=True)))
    elif asked.who == BY_ITSELF:
        found = found.filter(metadata__source="worker")
    elif asked.who.isdecimal():
        found = found.filter(metadata__user=int(asked.who))
    if asked.event:
        found = found.filter(metadata__url__icontains=f"/{asked.event}/")  # contains means something else in JSON
    if day := _parsed(asked.day):
        found = found.filter(created_at__gte=day, created_at__lt=day + timedelta(days=1))
    if before := _parsed(asked.before):
        found = found.filter(created_at__lt=before)
    return found


def _parsed(text) -> datetime | None:
    """A day or a moment out of the address, or None if it isn't one."""
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    return moment if timezone.is_aware(moment) else timezone.make_aware(moment)


def _in_parts(visits):
    """The visits, AT_ONCE at a time, and whether these are the last."""
    before = None
    for _ in range(MOST):
        part = list(visits.filter(created_at__lt=before)[:AT_ONCE] if before else visits[:AT_ONCE])
        yield part, len(part) < AT_ONCE
        if len(part) < AT_ONCE:
            return
        before = part[-1].created_at


def _slug(context) -> str:
    match = OF_AN_EVENT.match(context.metadata.get("url") or "")
    return match[1] if match else ""


def _note(context) -> str:
    source = context.metadata.get("source")
    if source or context.metadata.get("user"):
        return NOTES.get(source, source or "")
    return "Somebody who wasn't signed in"


def _changed(contexts, only="") -> dict:
    """{number of the visit: its things, as in Entry}."""
    out = defaultdict(dict)
    for kind in kinds().values():
        if only and kind.key != only:
            continue
        rows = kind.rows.filter(pgh_context__in=[context.pk for context in contexts]).order_by()
        for visit, label, pk, first, last in rows.values_list("pgh_context", "pgh_label", "pgh_obj_id").annotate(first=Min("pgh_id"), last=Max("pgh_id")):
            out[visit].setdefault((kind.key, label), {})[pk] = (first, last)
    return out


def _told(found: list[Entry]) -> list[Entry]:
    """The entries with their lines, their person and their event. Only what is named is read from the history."""
    people, events = Person.objects.in_bulk({entry.by for entry in found if entry.by}), Event.objects.in_bulk({entry.event for entry in found}, field_name="slug")
    wanted = defaultdict(set)
    for entry in found:
        entry.by, entry.event = people.get(entry.by), events.get(entry.event)
        for (key, label), things in entry.things.items():
            if len(things) <= NAMED:
                wanted[key].update(pk for rows in things.values() for pk in rows)
    history = {key: {row.pk: row for row in _with_what_was(kinds()[key], kinds()[key].rows.filter(pk__in=pks))} for key, pks in wanted.items()}
    for entry in found:
        entry.lines = [line for key, kind in kinds().items() for line in _lines(kind, entry.things, history.get(key, {}))]
    return [entry for entry in found if entry.lines]


def _lines(kind: Kind, things: dict, history: dict) -> list[Line]:
    out, added = [], things.get((kind.key, "insert"), {})
    for label, action in ACTIONS.items():
        those = things.get((kind.key, label), {})
        if len(those) > NAMED:
            out.append(Line(action, kind, len(those)))
            continue
        for pk, (first, last) in those.items():
            if label != "update" or pk not in added:  # what was added and then changed is just added
                out.append(_line(kind, history[last], history[first].was))
    return [line for line in out if line.says_something]


# --- One thing --------------------------------------------------------------------------------------


def of_one(kind: Kind, pk: int):
    """The rows with all that ever happened to it, the newest first."""
    return kind.rows.filter(pgh_obj_id=pk).order_by("-pgh_id")


def entries_of(kind: Kind, rows) -> list[Entry]:
    """An entry for each of these rows that says something."""
    rows, out = _with_what_was(kind, rows), []
    people = Person.objects.in_bulk({row.pgh_context.metadata.get("user") for row in rows if row.pgh_context} - {None})
    for row in rows:
        by, note = (people.get(row.pgh_context.metadata.get("user")), _note(row.pgh_context)) if row.pgh_context else (None, "On the server")
        line = _line(kind, row, row.was)
        if line.says_something:
            out.append(Entry(by, note, row.pgh_created_at, row.pgh_created_at, lines=[line]))
    return out


def name_of(kind: Kind, pk: int) -> str:
    """What it is called, or was called last."""
    row = of_one(kind, pk).select_related(*kind.needs).first()
    return kind.name_of(row) if row else ""


# --- What a row says --------------------------------------------------------------------------------


def _with_what_was(kind: Kind, rows) -> list:
    """These rows, each with the one before it of the same thing: row.was."""
    before = kind.rows.filter(pgh_obj_id=OuterRef("pgh_obj_id"), pgh_id__lt=OuterRef("pgh_id")).order_by("-pgh_id")
    rows = list(rows.select_related("pgh_context", *kind.needs).annotate(id_before=Subquery(before.values("pgh_id")[:1])))
    earlier = kind.rows.in_bulk({row.id_before for row in rows if row.id_before})
    for row in rows:
        row.was = earlier.get(row.id_before)
    return rows


def _line(kind: Kind, row, was) -> Line:
    """What became of a thing: it was as this older row says (None: not there), and is as the other one does."""
    changed = []
    if row.pgh_label == "update" and was:
        changed = [(capfirst(f.verbose_name), *_in_words(f, getattr(was, f.attname), getattr(row, f.attname))) for f in kind.fields
                   if getattr(row, f.attname) != getattr(was, f.attname)]
    return Line(ACTIONS[row.pgh_label], kind, name=kind.name_of(row), pk=row.pgh_obj_id, was_and_is=changed)


def _in_words(f, was, now) -> tuple[str, str]:
    """What stood in a field before, and what stands there now. Of a list, only what is new and what is gone."""
    if isinstance(was, list) and isinstance(now, list):
        new, gone = ([_one_of_a_list(one) for one in one_list if one and one not in other] for one_list, other in ((now, was), (was, now)))
        return "", ", ".join([*(f"with {word}" for word in new), *(f"without {word}" for word in gone)]) or "another order"
    return _said(f, was), _said(f, now)


def _one_of_a_list(one) -> str:
    """Such as a switch, a category, or a link with what it is."""
    return ": ".join(map(str, one)) if isinstance(one, list) else WORDS.get(one, str(one))


def _said(f, value) -> str:
    if value is None or value == "":
        return "nothing"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if f.is_relation:
        thing = f.related_model._default_manager.filter(pk=value).first()
        value = thing or "something that is gone"
    elif f.choices:
        value = dict(f.flatchoices).get(value, value)
    elif isinstance(value, datetime):
        value = in_words(value, WITH_THE_YEAR)
    return Truncator(str(value)).chars(200)
