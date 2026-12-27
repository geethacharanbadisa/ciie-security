"""Where the pages of the admin went that was here before. Some people have their addresses saved."""

from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse

from home.views import event_by_number

LISTS = {
    "people/person": "admin_people", "mailer/outboxemail": "admin_emails", "ops/sitesettings": "admin_switches", "ops/backuprun": "admin_running",
    "sqlconsole/sqlrun": "admin_sql", "pghistory/events": "admin_changes", "events/event": "manage", "registrations/registration": "manage",
    "results/result": "manage", "attendance/presence": "manage", "checkin/scanlog": "manage",
}
ONE = {"people/person": "admin_person", "mailer/outboxemail": "admin_email"}


def moved(request, part, table, pk=None):
    """admin/people/person/24/change/ and the like."""
    was = f"{part}/{table}"
    if was not in LISTS:
        raise Http404
    if pk and was == "events/event":
        return event_by_number(request, pk)
    return redirect(reverse(ONE[was], args=[pk]) if pk and was in ONE else reverse(LISTS[was]))
