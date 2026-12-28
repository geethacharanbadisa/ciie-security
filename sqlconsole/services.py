"""Running what somebody typed into the SQL console. Every run is noted: who ran what, and what came of it."""

from dataclasses import dataclass, field

from django.db import DatabaseError

from . import engine
from .models import SqlRun


@dataclass
class Answer:
    """What came of a run: an error, or else rows."""

    run: SqlRun
    columns: list[str] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)
    is_cut: bool = False  # there are more rows than these

    @property
    def error(self) -> str:
        return self.run.error


def _refused(run, why) -> Answer:
    run.error = str(why).strip()
    run.save()
    return Answer(run)


def ask(user, sql, limit) -> Answer:
    """A question, which changes nothing."""
    run = SqlRun(user=user, query=sql, mode=SqlRun.Mode.READ)
    try:
        columns, rows, is_cut, run.duration_ms = engine.run_read(sql, limit)
    except (engine.Refused, DatabaseError) as why:
        return _refused(run, why)
    run.rows = len(rows)
    run.save()
    return Answer(run, columns, rows, is_cut)


def try_change(user, sql) -> Answer:
    """How many rows a change would change, and how the first ones would look then. Nothing changes."""
    return _change(SqlRun(user=user, query=sql, mode=SqlRun.Mode.DRY_RUN))


def make_change(user, sql, expected_rows) -> Answer:
    """Change the rows, if there are still as many as when it was tried."""
    return _change(SqlRun(user=user, query=sql, mode=SqlRun.Mode.WRITE), expected_rows)


def _change(run, expected_rows=None) -> Answer:
    commit = run.mode == SqlRun.Mode.WRITE
    try:
        run.rows, columns, preview, run.duration_ms = engine.run_write(run.query, run.user, commit=commit, expected_rows=expected_rows)
    except (engine.Refused, DatabaseError) as why:
        return _refused(run, why)
    run.committed = commit
    run.save()
    return Answer(run, columns, preview)


def refuse_change(user, sql, why) -> str:
    """Note a change that was not made, because of something on the page itself. Returns why."""
    return _refused(SqlRun(user=user, query=sql, mode=SqlRun.Mode.WRITE), why).error
