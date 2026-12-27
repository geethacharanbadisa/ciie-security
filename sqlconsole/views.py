"""The SQL console: admins ask the database a question, and main admins change data after a try that changes nothing. Every run is noted."""

import csv
from datetime import datetime
from io import StringIO

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from people.decorators import admins_only
from spreadsheets.writing import Book, download

from . import engine
from .models import SqlRun

TRIED = "sqlconsole_dry_run"  # in the session: the change that was tried last, and how many rows it changes
RUNS_SHOWN = 30


@never_cache
@admins_only
def console(request):
    context = {"sql": _again(request), "limit": engine.ROW_LIMIT}
    if request.method == "POST":
        sql, action = request.POST.get("sql", ""), request.POST.get("action", "read")
        context.update(sql=sql, limit=_limit(request))
        if action in ("dry_run", "commit"):
            if not request.user.is_superuser:
                raise PermissionDenied
            context |= _change(request, sql, commit=action == "commit")
        else:
            context |= _read(request.user, sql, context["limit"])
    runs = SqlRun.objects.select_related("user")[:RUNS_SHOWN]
    return render(request, "sqlconsole/console.html", {"can_change": request.user.is_superuser, "runs": runs, "tables": engine.tables(), **context})


def _limit(request) -> int:
    try:
        return max(1, min(int(request.POST.get("limit") or engine.ROW_LIMIT), engine.MOST_ROWS))
    except ValueError:
        return engine.ROW_LIMIT


def _again(request) -> str:
    """The words of an earlier run, to run or change them again."""
    run = request.GET.get("again", "")
    return get_object_or_404(SqlRun, pk=run).query if run.isdecimal() else ""


def _with_times(rows) -> list[list]:
    """Moments as 2027-01-10 17:00:00+05:30: by the clock here, and to copy into the next question as they stand."""
    return [[(timezone.localtime(value) if value.tzinfo else value).isoformat(" ", "seconds") if isinstance(value, datetime) else value
             for value in row] for row in rows]


def _read(user, sql, limit) -> dict:
    run = SqlRun(user=user, query=sql, mode=SqlRun.Mode.READ)
    try:
        columns, rows, is_cut, run.duration_ms = engine.run_read(sql, limit)
    except (engine.Refused, DatabaseError) as why:
        return _refused(run, why)
    run.rows = len(rows)
    run.save()
    return {"columns": columns, "rows": _with_times(rows), "is_cut": is_cut, "run": run}


def _change(request, sql, commit) -> dict:
    """Try a change, or make it: only the one that was tried last, once the person types how many rows it changes."""
    run = SqlRun(user=request.user, query=sql, mode=SqlRun.Mode.WRITE if commit else SqlRun.Mode.DRY_RUN)
    tried = request.session.get(TRIED) or {}
    if commit:
        if tried.get("sql") != sql.strip():
            return _refused(run, "Try exactly this change first.")
        if request.POST.get("confirm", "").strip() not in (str(tried["rows"]), "CONFIRM"):
            return _refused(run, f"Type {tried['rows']} (the number of rows) or CONFIRM.") | {"tried_rows": tried["rows"]}
    try:
        run.rows, columns, preview, run.duration_ms = engine.run_write(sql, request.user, commit=commit, expected_rows=tried.get("rows") if commit else None)
    except (engine.Refused, DatabaseError) as why:
        request.session.pop(TRIED, None)
        return _refused(run, why)
    run.committed = commit
    run.save()
    if commit:
        del request.session[TRIED]
        messages.success(request, f"Changed {run.rows} row{'' if run.rows == 1 else 's'}. What changed says that it was you.")
        return {"sql": ""}
    request.session[TRIED] = {"sql": sql.strip(), "rows": run.rows}
    return {"tried_rows": run.rows, "columns": columns, "rows": _with_times(preview)}


def _refused(run, why) -> dict:
    run.error = str(why).strip()
    run.save()
    return {"error": run.error}


@admins_only
def as_a_file(request, pk, kind):
    """The answer to an earlier question as a file, asked again now."""
    run = get_object_or_404(SqlRun, pk=pk, mode=SqlRun.Mode.READ)
    try:
        columns, rows, _, _ = engine.run_read(run.query, engine.MOST_ROWS)
    except (engine.Refused, DatabaseError) as why:
        messages.error(request, str(why))
        return redirect("admin_sql")
    rows = _with_times(rows)
    if kind == "csv":
        out = StringIO()
        csv.writer(out).writerows([columns, *rows])
        return HttpResponse(out.getvalue(), content_type="text/csv", headers={"Content-Disposition": f'attachment; filename="query-{run.pk}.csv"'})
    if kind != "xlsx":
        raise Http404
    book = Book()
    book.add("Query", columns, [[value if isinstance(value, (int, float, str)) or value is None else str(value) for value in row] for row in rows])
    return download(f"query-{run.pk}.xlsx", book.content())
