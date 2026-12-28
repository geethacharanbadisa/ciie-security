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

from ops.words import counted
from people.decorators import admins_only
from spreadsheets.writing import Book, download

from . import engine, services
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
            context |= _change(request, sql) if action == "commit" else _try(request, sql)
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
    answer = services.ask(user, sql, limit)
    if answer.error:
        return {"error": answer.error}
    return {"columns": answer.columns, "rows": _with_times(answer.rows), "is_cut": answer.is_cut, "run": answer.run}


def _try(request, sql) -> dict:
    answer = services.try_change(request.user, sql)
    if answer.error:
        request.session.pop(TRIED, None)
        return {"error": answer.error}
    request.session[TRIED] = {"sql": sql.strip(), "rows": answer.run.rows}
    return {"tried_rows": answer.run.rows, "columns": answer.columns, "rows": _with_times(answer.rows)}


def _change(request, sql) -> dict:
    """Make a change: only the one that was tried last, once the person types how many rows it changes."""
    tried = request.session.get(TRIED) or {}
    if tried.get("sql") != sql.strip():
        return {"error": services.refuse_change(request.user, sql, "Try exactly this change first.")}
    rows = tried["rows"]
    if request.POST.get("confirm", "").strip() not in (str(rows), "CONFIRM"):
        return {"error": services.refuse_change(request.user, sql, f"Type {rows} (the number of rows) or CONFIRM."), "tried_rows": rows}
    del request.session[TRIED]
    if error := services.make_change(request.user, sql, rows).error:
        return {"error": error}
    messages.success(request, f"Changed {counted(rows, 'row')}. What changed says that it was you.")
    return {"sql": ""}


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
