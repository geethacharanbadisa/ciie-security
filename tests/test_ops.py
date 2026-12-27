"""What runs on the server beside the pages: the first admin, the health check and the worker."""

from datetime import timedelta

import pytest
from django.core import mail
from django.core.management import call_command
from django.utils import timezone

from mailer.services import enqueue_email
from ops.management.commands import run_worker
from ops.models import Heartbeat
from ops.selectors import worker, worker_is_there
from people.models import Person


@pytest.fixture
def the_worker(db):
    command = run_worker.Command()
    command.started_at = command.next_minute = timezone.now()
    return command


def test_first_admin_is_created_once(db, monkeypatch):
    monkeypatch.setenv("FIRST_ADMIN_EMAIL", "Boss@Example.com")
    call_command("ensure_admin")
    boss = Person.objects.get(email="boss@example.com")
    assert boss.is_superuser and boss.groups.filter(name="Admin").exists()
    monkeypatch.setenv("FIRST_ADMIN_EMAIL", "someone.else@example.com")
    call_command("ensure_admin")
    assert not Person.objects.filter(email="someone.else@example.com").exists()


def test_health_check_skips_host_checks(client, settings):
    settings.ALLOWED_HOSTS = ["example.org"]
    response = client.get("/ops/healthz/", HTTP_HOST="10.0.0.5")
    assert response.status_code == 200 and response.content == b"ok"


def test_the_worker_sends_what_waits_and_says_that_it_is_there(the_worker, monkeypatch):
    enqueue_email(to="asha@example.com", subject="Hello", text="x", send_now=False)
    assert not worker_is_there()
    the_worker.round()
    assert [email.subject for email in mail.outbox] == ["Hello"] and worker_is_there()
    first = worker().seen_at
    the_worker.round()  # a few seconds later: once a minute is enough
    assert worker().seen_at == first
    now = timezone.now()
    monkeypatch.setattr(timezone, "now", lambda: now + timedelta(minutes=2))
    the_worker.round()
    assert worker().seen_at == now + timedelta(minutes=2) and worker().started_at == the_worker.started_at
    monkeypatch.setattr(timezone, "now", lambda: now + timedelta(minutes=13))
    assert not worker_is_there()


def test_a_round_that_fails_is_no_sign_of_life(the_worker, monkeypatch):
    def boom(**kwargs):
        raise ConnectionError("The database is gone")

    monkeypatch.setattr(run_worker, "send_pending", boom)
    with pytest.raises(ConnectionError):
        the_worker.round()
    assert not Heartbeat.objects.exists()
