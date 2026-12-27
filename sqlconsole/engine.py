"""Running SQL from a page safely.

Reads: one SELECT, WITH or EXPLAIN statement, in a READ ONLY transaction, with a timeout
and a row limit. Whoever reads looks at the tables through views without the sign-in secrets.
Writes (main admins only): one INSERT, UPDATE or DELETE, first as a dry run
that is rolled back, then committed only when the person confirms the row count. Writes are
recorded in the change history (pghistory) as the admin, from "sql-console".
"""

import re
import time

import pghistory
import sqlparse
from django.apps import apps
from django.db import connection, transaction

from ops.secrets import SECRET_COLUMN

TIMEOUT = "10s"
ROW_LIMIT = 500
MOST_ROWS = 5000
PREVIEW_ROWS = 20
MASK = "•••••• (hidden)"

READ_STARTS = {"SELECT", "WITH", "EXPLAIN"}
WRITE_STARTS = {"INSERT", "UPDATE", "DELETE"}
# Checked as SQL keywords (not inside strings or names). The statement must also start with
# INSERT, UPDATE or DELETE, so none of these could run on their own anyway.
DANGEROUS = {"DROP", "TRUNCATE", "ALTER", "CREATE", "GRANT", "REVOKE", "COPY", "VACUUM", "REINDEX", "CLUSTER"}
# Never read or written: sign-in secrets.
SECRET_WORDS = ("password", "secret", "token", "django_session", "socialaccount_socialapp", "account_emailconfirmation")
# The ways round the views that hide the secrets: a table with "public." in front, names in another writing, text that runs as SQL, and
# the functions and tables of the server itself, apart from those that tell what there is and how big it is.
WAYS_ROUND = re.compile(r'''\bpublic"?\s*(\.|/\*|--)|\bu&|set_config|_to_xml|\bpg_(?!size_pretty|(total_relation|relation|table|database)_size|tables|class|typeof)\w*''', re.I)
# Never written: accounts, permissions, sessions, and the change history itself.
PROTECTED_PREFIXES = ("auth_", "django_", "account_", "socialaccount_", "pghistory_", "pgtrigger_")
HASH_VALUE = re.compile(r"\b(pbkdf2_\w+|argon2\w*|bcrypt\w*|scrypt|sha1|md5)\$")


class Refused(Exception):
    pass


def _statement(sql: str) -> str:
    statements = [s for s in sqlparse.split(sql or "") if s.strip().strip(";").strip()]
    if not statements:
        raise Refused("Type a query first.")
    if len(statements) > 1:
        raise Refused("One statement at a time.")
    return statements[0].strip().rstrip(";").strip()


def _keywords(statement: str) -> set[str]:
    """SQL keywords in the statement, ignoring strings, comments and quoted names."""
    parsed = sqlparse.parse(statement)[0]
    return {t.normalized.upper() for t in parsed.flatten() if t.ttype is not None and t.ttype in sqlparse.tokens.Keyword}


def _first_word(statement: str) -> str:
    return statement.split(None, 1)[0].upper()


def _check_secrets(statement: str):
    lowered = statement.lower()
    for word in SECRET_WORDS:
        if word in lowered:
            raise Refused(f"Queries that touch sign-in secrets are refused (found \"{word}\").")


def history_tables() -> set[str]:
    from pghistory.models import Event

    return {m._meta.db_table for m in apps.get_models() if issubclass(m, Event)}


def check_read(sql: str) -> str:
    statement = _statement(sql)
    if _first_word(statement) not in READ_STARTS:
        raise Refused("Read mode runs one SELECT, WITH or EXPLAIN statement.")
    _check_secrets(statement)
    if found := WAYS_ROUND.search(statement):
        raise Refused(f"Refused: {found[0]} isn't allowed here. Tables go by their name alone, like events_event.")
    return statement


def write_target(statement: str) -> str:
    match = re.match(r"\s*(?:insert\s+into|update|delete\s+from)\s+(?:only\s+)?(\"?[\w.]+\"?)", statement, re.I)
    if not match:
        raise Refused("Couldn't tell which table this changes.")
    return match.group(1).strip('"').split(".")[-1].lower()


def check_write(sql: str) -> str:
    statement = _statement(sql)
    if _first_word(statement) not in WRITE_STARTS:
        raise Refused("Write mode runs one INSERT, UPDATE or DELETE statement.")
    bad = sorted(DANGEROUS & _keywords(statement))
    if bad:
        raise Refused(f"Refused: {', '.join(bad)} isn't allowed here.")
    _check_secrets(statement)
    table = write_target(statement)
    if table.startswith(PROTECTED_PREFIXES) or table in history_tables():
        raise Refused(f"The table {table} can't be changed from here (accounts, sessions and change history are protected).")
    return statement


def _all_tables(cursor) -> dict[str, list[str]]:
    """{table: its columns}"""
    cursor.execute("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public' ORDER BY table_name, ordinal_position")
    tables = {}
    for table, column in cursor.fetchall():
        tables.setdefault(table, []).append(column)
    return tables


def tables() -> dict[str, list[str]]:
    """What there is to ask about: {table: its columns}, without the change history and what the website needs for itself."""
    not_these = history_tables()
    with connection.cursor() as cursor:
        return {table: columns for table, columns in _all_tables(cursor).items() if not table.startswith(PROTECTED_PREFIXES) and table not in not_these}


def _hide_secrets(cursor):
    """For the rest of this transaction, the name of a table with a secret in it means a view that shows MASK in its place."""
    quote = connection.ops.quote_name
    for table, columns in _all_tables(cursor).items():
        if any(map(SECRET_COLUMN.search, columns)):
            shown = ", ".join(f"'{MASK}'::text AS {quote(column)}" if SECRET_COLUMN.search(column) else quote(column) for column in columns)
            cursor.execute(f"CREATE TEMP VIEW {quote(table)} AS SELECT {shown} FROM public.{quote(table)}")


def _clean(columns, rows):
    masked = [bool(SECRET_COLUMN.search(c)) for c in columns]
    return [[MASK if hide or HASH_VALUE.search(str(value)) else value for hide, value in zip(masked, row)] for row in rows]


def _execute(cursor, statement: str):
    """A % in it stays a %, although the change history puts words with values of its own in front of some statements."""
    cursor.execute(statement.replace("%", "%%"), [])


def run_read(sql: str, limit: int = ROW_LIMIT):
    """(columns, rows, truncated, ms). Raises Refused or a database error."""
    statement = check_read(sql)
    start = time.monotonic()
    with transaction.atomic():
        with connection.cursor() as cursor:
            _hide_secrets(cursor)
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute(f"SET LOCAL statement_timeout = '{TIMEOUT}'")
            _execute(cursor, statement)
            columns = [c.name for c in cursor.description] if cursor.description else []
            rows = cursor.fetchmany(limit + 1) if cursor.description else []
        transaction.set_rollback(True)
    truncated = len(rows) > limit
    return columns, _clean(columns, rows[:limit]), truncated, int((time.monotonic() - start) * 1000)


class _Rollback(Exception):
    pass


def run_write(sql: str, user, commit: bool, expected_rows: int | None = None):
    """(rows affected, preview columns, preview rows, ms). A dry run (commit=False) always rolls back.

    Committing re-runs the statement and keeps it only if it affects exactly expected_rows.
    """
    statement = check_write(sql)
    start = time.monotonic()
    result = {}
    try:
        with transaction.atomic():
            with pghistory.context(user=user.pk, source="sql-console"):
                with connection.cursor() as cursor:
                    cursor.execute(f"SET LOCAL statement_timeout = '{TIMEOUT}'")
                    preview_sql = statement if re.search(r"\breturning\b", statement, re.I) else f"{statement} RETURNING *"
                    _execute(cursor, preview_sql)
                    result["rows"] = cursor.rowcount
                    result["columns"] = [c.name for c in cursor.description] if cursor.description else []
                    result["preview"] = _clean(result["columns"], cursor.fetchmany(PREVIEW_ROWS)) if cursor.description else []
            if not commit:
                raise _Rollback
            if expected_rows is None or result["rows"] != expected_rows:
                raise Refused(f"This now affects {result['rows']} rows, not {expected_rows}. Nothing was changed; run the dry run again.")
    except _Rollback:
        pass
    return result["rows"], result["columns"], result["preview"], int((time.monotonic() - start) * 1000)
