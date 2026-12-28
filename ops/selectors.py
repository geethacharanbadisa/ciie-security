"""Looking up how the server is doing: the program that works beside the website, and the backups."""

from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import BackupRun, Heartbeat
from .once import once

WORKER = "worker"
IS_THERE = timedelta(minutes=10)  # it says so once a minute, but a backup or a slow email can hold it up
A_BACKUP_TAKES = timedelta(hours=2)  # at most, with all tries


@once
def worker() -> Heartbeat | None:
    """When the worker was there last. None: never."""
    return Heartbeat.objects.filter(program=WORKER).first()


def worker_is_there() -> bool:
    seen = worker()
    return bool(seen) and seen.seen_at > timezone.now() - IS_THERE


@once
def last_good_backup() -> BackupRun | None:
    return BackupRun.objects.filter(ok=True).first()


def backups_are_on() -> bool:
    """Whether the server has a place to put them, and a key to lock them with."""
    return bool(settings.BACKUP_RCLONE_REMOTES and settings.BACKUP_AGE_RECIPIENT)


def backup_is_late() -> bool:
    """Whether the next good one should have been there by now."""
    last = last_good_backup()
    return not last or last.started_at < timezone.now() - timedelta(minutes=settings.BACKUP_INTERVAL_MINUTES) - A_BACKUP_TAKES
