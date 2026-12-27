"""The background worker: the email queue, the letters that events send by themselves, and scheduled backups if configured.

It runs beside the website and says once a minute that it is there (ops.models.Heartbeat), so that admins see when it isn't.
"""

import logging
import signal
import time
from datetime import timedelta

import pghistory
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import timezone

from mailer.services import send_pending
from notices.clock import send_what_is_due
from ops.models import BackupRun, Heartbeat
from ops.selectors import WORKER, backups_are_on

log = logging.getLogger(__name__)
A_MINUTE = timedelta(minutes=1)


class Command(BaseCommand):
    help = "Run the background worker (email queue, letters that go out by themselves, and scheduled backups)."

    def add_arguments(self, parser):
        parser.add_argument("--sleep", type=float, default=5.0)

    def handle(self, *args, sleep, **options):
        self.running, self.started_at, self.next_minute = True, timezone.now(), timezone.now()
        signal.signal(signal.SIGTERM, self._stop)
        signal.signal(signal.SIGINT, self._stop)
        self.stdout.write("Worker started.")
        while self.running:
            close_old_connections()
            try:
                with pghistory.context(source="worker"):
                    self.round()
            except Exception:  # noqa: BLE001 - keep the worker alive, log and carry on
                log.exception("Worker loop failed")
            time.sleep(sleep)
        self.stdout.write("Worker stopped.")

    def _stop(self, *args):
        self.running = False

    def round(self):
        """Once through everything. The letters that events send by themselves are looked up once a minute, and only a round that
        went well to its end counts as a sign of life."""
        a_minute_is_over = timezone.now() >= self.next_minute
        if a_minute_is_over:
            self.next_minute = timezone.now() + A_MINUTE
            send_what_is_due()
        send_pending(limit=settings.MAIL_RATE_PER_MINUTE)
        self._maybe_backup()
        if a_minute_is_over:
            Heartbeat.objects.update_or_create(program=WORKER, defaults={"started_at": self.started_at, "seen_at": timezone.now()})

    def _maybe_backup(self):
        if not backups_are_on():
            return
        last = BackupRun.objects.first()
        due = timedelta(minutes=settings.BACKUP_INTERVAL_MINUTES)
        if last is None or last.started_at < timezone.now() - due:
            call_command("backup_now", triggered_by="worker")
