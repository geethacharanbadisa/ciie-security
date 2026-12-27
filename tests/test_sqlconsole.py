"""The SQL console: admins ask, main admins change after a try, nobody sees a password or a code, and every run is noted."""

import re

import pytest
from django.db import DatabaseError
from django.urls import reverse
from pghistory.models import Events

from events.models import Event
from mailer.models import OutboxEmail
from people.services import save_password
from sqlconsole import engine
from sqlconsole.engine import MASK, Refused, run_read, run_write
from sqlconsole.models import SqlRun
from tests.excel import rows_of
from tests.reading import words

# The console needs a real transaction of its own (SET TRANSACTION READ ONLY must come first).
pytestmark = pytest.mark.django_db(transaction=True)
Mode = SqlRun.Mode


@pytest.fixture
def ask(page_of):
    """What the page says after a question, or after another of its buttons."""
    return lambda person, sql, action="read", **more: words(page_of(person, "admin_sql", send={"sql": sql, "action": action, **more}))


def rows(sql) -> list[list]:
    return run_read(sql)[1]


# --- Asking ---------------------------------------------------------------------------------------


def test_a_question_is_answered_and_noted(ask, page_of, client, admin_user, event):
    assert event.title in ask(admin_user, "SELECT title FROM events_event") and page_of(admin_user, "admin_sql").count("Use it again") == 1
    run = SqlRun.objects.get()
    assert (run.user, run.mode, run.rows, run.error) == (admin_user, Mode.READ, 1, "")
    assert "10 rows, and there are more" in ask(admin_user, "SELECT generate_series(1, 50)", limit="10")
    assert 'syntax error at or near "FORM"' in ask(admin_user, "SELECT * FORM events_event")
    assert "SELECT title FROM events_event</textarea>" in page_of(admin_user, "admin_sql", query=f"?again={run.pk}")
    as_file = lambda kind: client.get(reverse("admin_sql_file", args=[run.pk, kind]))  # noqa: E731
    assert as_file("csv").content.decode().split() == ["title", *event.title.split()]
    assert rows_of(as_file("xlsx").content, "Query") == [("title",), (event.title,)]
    assert as_file("pdf").status_code == 404


def test_times_stand_there_by_the_clock_here_and_can_be_asked_for_again(ask, admin_user, event):
    moment = re.search(r"[\d-]{10} 10:00:00\+05:30", ask(admin_user, "SELECT starts_at FROM events_event"))[0]
    assert event.title in ask(admin_user, f"SELECT title FROM events_event WHERE starts_at = '{moment}'")


def test_the_page_names_the_tables_without_the_secret_and_the_technical_ones(page_of, admin_user):
    tables = engine.tables()
    assert "title" in tables["events_event"] and "email" in tables["people_person"]
    assert not {"events_eventevent", "pghistory_context", "django_session", "account_emailaddress"} & set(tables)
    assert "events_event" in page_of(admin_user, "admin_sql")


@pytest.mark.parametrize(("sql", "says"), [
    ("", "Type a query first."),
    ("DELETE FROM events_event", "one SELECT"),
    ("SELECT 1; SELECT 2", "One statement"),
    ("SELECT password FROM people_person", "sign-in secrets"),
    ("SELECT * FROM django_session", "sign-in secrets"),
    ("SELECT * FROM public.people_person", "public. isn't allowed here"),
    ('SELECT * FROM "public" . "people_person"', "isn't allowed here"),
    ("SELECT * FROM public/**/.people_person", "isn't allowed here"),
    ("SELECT query_to_xml('SELECT 1', true, true, '')", "_to_xml isn't allowed here"),
    ("SELECT most_common_vals FROM pg_stats", "pg_stats isn't allowed here"),
    ("SELECT pg_terminate_backend(1)", "pg_terminate_backend isn't allowed here"),
    ("SELECT set_config('transaction_read_only', 'off', true)", "set_config isn't allowed here"),
    ("SELECT * FROM U&\"\\0070eople_person\"", "isn't allowed here"),
])
def test_questions_that_are_refused(ask, admin_user, sql, says):
    assert says in ask(admin_user, sql)
    assert SqlRun.objects.get().error


def test_a_question_never_changes_anything(event):
    with pytest.raises(DatabaseError, match="read-only"):
        run_read("WITH gone AS (DELETE FROM events_question RETURNING 1) SELECT * FROM gone")
    with pytest.raises(DatabaseError, match="read-only"):
        run_read("EXPLAIN ANALYZE DELETE FROM events_question")


def test_a_question_that_takes_too_long_is_stopped(monkeypatch):
    monkeypatch.setattr(engine, "TIMEOUT", "200ms")
    with pytest.raises(DatabaseError, match="statement timeout"):
        run_read("SELECT count(*) FROM generate_series(1, 1000000000)")


def test_passwords_and_codes_stay_hidden_however_somebody_asks(make_person):
    """Also as part of a whole row or under another name, where the name of the column doesn't give them away."""
    asha = make_person(full_name="Asha Rao")
    save_password(asha, "Quiet-Harbour-Lamp-71")
    OutboxEmail.objects.create(to_email="asha@example.com", subject="Your code", text_body="Open sesame", html_body="Open sesame", kind="code")
    for sql in ("SELECT * FROM people_person", "SELECT p::text FROM people_person p", "SELECT row_to_json(p) FROM people_person p", "SELECT to_jsonb(p) FROM people_person p",
                "SELECT array_agg(p) FROM people_person p", "SELECT x.* FROM (TABLE people_person) x", "SELECT (p).* FROM people_person p"):
        answer = str(rows(sql))
        assert "Asha Rao" in answer and asha.password not in answer, sql
    assert rows("SELECT subject, text_body, html_body AS x, left(text_body, 9) FROM mailer_outboxemail") == [["Your code", MASK, MASK, MASK[:9]]]
    assert rows("SELECT 'pbkdf2_sha256$1$abc' AS x") == [[MASK]]


def test_a_percent_sign_is_a_percent_sign(superuser, event):
    assert rows("SELECT title FROM events_event WHERE title LIKE 'Pitch%'") == [[event.title]]
    assert rows("WITH mine AS (SELECT title FROM events_event WHERE title LIKE '%Day') SELECT * FROM mine") == [[event.title]]
    assert run_write("UPDATE events_event SET venue = '100% full' WHERE title LIKE 'Pitch%'", superuser, commit=True, expected_rows=1)[0] == 1
    event.refresh_from_db()
    assert event.venue == "100% full"


# --- Changing -------------------------------------------------------------------------------------


def test_only_main_admins_change_data(page_of, admin_user, organiser, event):
    change = {"sql": f"UPDATE events_event SET title = 'X' WHERE id = {event.pk}", "action": "dry_run"}
    assert "Try a change" not in page_of(admin_user, "admin_sql")
    assert page_of(admin_user, "admin_sql", send=change) == page_of(organiser, "admin_sql", send=change) == page_of(organiser, "admin_sql") == 403
    assert not SqlRun.objects.exists()


def test_a_try_changes_nothing_and_then_the_number_of_rows_does_it(ask, superuser, make_event):
    events = [make_event(title=f"E{n}") for n in range(3)]
    hall = Event.objects.filter(venue="Hall 9")
    sql = "UPDATE events_event SET venue = 'Hall 9' WHERE title IN ('E0', 'E1')"
    assert "Try exactly this change first." in ask(superuser, sql, "commit", confirm="CONFIRM")
    said = ask(superuser, sql, "dry_run")
    assert "This would change 2 rows" in said and "Hall 9" in said and not hall.exists()
    assert "Type 2 (the number of rows) or CONFIRM." in ask(superuser, sql, "commit", confirm="3") and not hall.exists()
    assert "Try exactly this change first." in ask(superuser, sql.replace("Hall 9", "Hall 8"), "commit", confirm="2")
    assert "Changed 2 rows. What changed says that it was you." in ask(superuser, sql, "commit", confirm="2")
    assert hall.count() == 2
    assert "Try exactly this change first." in ask(superuser, sql, "commit", confirm="2")  # it doesn't happen twice
    assert SqlRun.objects.filter(mode=Mode.WRITE).exclude(error="").count() == 4 and SqlRun.objects.get(committed=True).rows == 2
    change = Events.objects.filter(pgh_obj_model="events.Event", pgh_obj_id=str(events[0].pk)).order_by("-pgh_created_at").first()
    assert (change.pgh_context["user"], change.pgh_context["source"]) == (superuser.pk, "sql-console")


def test_a_change_that_hits_another_number_of_rows_by_now_is_not_made(superuser, make_event):
    make_event(title="E0"), make_event(title="E1")
    with pytest.raises(Refused, match="This now affects 2 rows, not 1"):
        run_write("UPDATE events_event SET venue = 'Hall 9'", superuser, commit=True, expected_rows=1)
    assert not Event.objects.filter(venue="Hall 9").exists()


@pytest.mark.parametrize(("sql", "says"), [
    ("DROP TABLE events_event", "one INSERT"),
    ("UPDATE events_event SET title='a'; DROP TABLE events_event", "One statement"),
    ("UPDATE auth_group SET name='x'", "protected"),
    ("DELETE FROM django_session", "sign-in secrets"),
    ("UPDATE people_person SET password='x'", "sign-in secrets"),
    ("DELETE FROM events_eventevent", "protected"),
    ("DELETE FROM pghistory_context", "protected"),
])
def test_changes_that_are_refused(ask, superuser, sql, says):
    assert says in ask(superuser, sql, "dry_run")
