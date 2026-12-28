"""A sheet that somebody uploads for an event: what its rows say, and what became of them."""

from collections.abc import Iterator
from dataclasses import dataclass, field

from access.models import EventJob
from events.models import Event
from people.finder import Found, find_or_create, find_typed
from spreadsheets.reading import Table, column_letter

from .columns import Target, guess, targets


@dataclass
class Sheet:
    """What is in a sheet, and what each of its columns is used as."""

    event: Event
    kind: str
    table: Table
    targets: list[Target]
    columns: dict[str, int]  # {the key of a target: the number of its column}
    same: dict[str, str] = field(default_factory=dict)  # {the key of a target: what it is for every row} where no column says it
    options: dict = field(default_factory=dict)  # what else was chosen: "team_mode", "replace"

    @classmethod
    def guessed(cls, event, kind, table, **options):
        """With its columns used as their headings say."""
        wanted = targets(event, kind)
        return cls(event, kind, table, wanted, guess(table.headings, wanted), options=options)

    def __post_init__(self):
        self.same = {key: value for key, value in self.same.items() if value and key not in self.columns}

    def says(self, *keys) -> bool:
        """Whether the rows say one of these."""
        return any(key in self.columns or key in self.same for key in keys)

    def rows(self, only=None) -> Iterator[tuple[int, dict[str, str], dict[str, str]]]:
        """(its number in the file, {the key of a target: the cell}, {the heading: the cell} of the columns that aren't used) for each
        row. only: the numbers of the rows that somebody wants; None: all of them."""
        used = set(self.columns.values())
        others = [(i, heading) for i, heading in enumerate(self.table.headings) if heading and i not in used]
        for number, row in zip(self.table.numbers, self.table.rows):
            if only is None or number in only:
                yield number, {key: row[i] for key, i in self.columns.items()} | self.same, {heading: row[i] for i, heading in others if row[i]}

    def where(self, target) -> str:
        """How a message names a cell of a row: "column B (Email)"."""
        if target.key in self.same:
            return f"{target.label}, the same for every row"
        i = self.columns[target.key]
        return f"column {column_letter(i)} ({self.table.headings[i] or target.label})"


class Refused(Exception):
    """Why a row stays out. where: the column or the member that it is about."""

    def __init__(self, why, where=""):
        super().__init__(str(why))
        self.where = where


@dataclass
class Report:
    """What an upload did, or would do."""

    created: int = 0
    updated: int = 0
    teams: int = 0  # how many teams the people in the sheet are in
    skipped: dict[int, list[str]] = field(default_factory=dict)  # {the number of a row that is left out: why}
    warnings: list[str] = field(default_factory=list)  # done, but someone should look
    added: list[int] = field(default_factory=list)  # registrations new to the event (for the "you've been added" email)
    removed: list[str] = field(default_factory=list)  # "Replace the old list": who or what was removed
    kept: list[str] = field(default_factory=list)  # ... and what was kept, with why

    def skip(self, row, why, where="") -> None:
        """Leave a row out. where: the column or the member that it is about."""
        self.skipped.setdefault(row, []).append(f"Row {row}{f', {where}' if where else ''}: {why}")

    def warn(self, row, what) -> None:
        self.warnings.append(f"Row {row}: {what}")

    @property
    def problems(self) -> list[str]:
        return [reason for reasons in self.skipped.values() for reason in reasons]


# --- The people in a row ----------------------------------------------------------------------------


def who_in_row(data) -> dict:
    """What a row says about someone, as find_or_create() takes it."""
    return {
        **{key: data.get(key) for key in ("name", "student_id", "employee_id", "email", "phone")},
        "branch": data.get("branch") or "", "year_of_study": data.get("year") or "", "institution": data.get("institution") or "",
        "designation": " ".join((data.get("designation") or "").split()),
    }


def person_from_row(data) -> Found:
    """The person in a row, found or added. Blanks are filled in; nothing they already have is overwritten."""
    return find_or_create(**who_in_row(data))


def added_cells(data) -> dict:
    """What a row says in the fields that the event added: {the key of the field: the cell}."""
    return {key.removeprefix("f:"): cell for key, cell in data.items() if key.startswith("f:")}


def job_of(jobs, text) -> EventJob | None:
    """The one of these jobs whose person this text names: their email, employee ID, login ID or name."""
    text = (text or "").strip()
    if not text:
        return None
    jobs = jobs.select_related("person")
    person = find_typed(text)
    return (jobs.filter(person=person).first() if person else None) or jobs.filter(person__full_name__iexact=text).first()
