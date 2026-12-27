#!/bin/sh
# The background worker: the email queue, the emails that events send by themselves, and backups.
set -e
exec python manage.py run_worker
