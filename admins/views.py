"""The admins' own start page: what waits for them, whether everything is fine, what is on this week, and the pages that look after
the website. And two of those: how it is running, and what changed."""

from dataclasses import dataclass
from datetime import timedelta

from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache

from events.models import Event
from ops.models import BackupRun
from ops.selectors import worker
from people.decorators import admins_only
from people.models import Person
from registrations.selectors import with_counts

from . import changes as history
from .context_processors import number_of
from .forms import ChangesForm
from .running import checks, last_hour
from .waiting import waiting_for

BACKUPS_SHOWN = 5


@dataclass(frozen=True)
class Way:
    """To one of the pages that look after the website."""

    name: str
    says: str
    icon: str
    url: str


def _ways(admin) -> list[Way]:
    ways = [
        Way("People", f"{Person.objects.count()} accounts. Correct one, or help someone sign in.", "users", reverse("admin_people")),
        Way("Emails", "What went out, what didn't, and to whom.", "mail", reverse("admin_emails")),
        Way("Switches", "Stop sign-ups or emails, or put a line on top of every page.", "gear", reverse("admin_switches")),
        Way("Kinds of event", "What a session, an ideathon or a hackathon starts with.", "list", reverse("event_kinds")),
        Way("Who may start events", "The people besides admins who can make one.", "user", reverse("event_starters")),
        Way("Faculty requests", "Who asked to be faculty, and what you said.", "gavel", reverse("faculty_requests")),
        Way("What changed", "Who changed what, and when.", "clock", reverse("admin_changes")),
        Way("SQL console", "Ask the database a question.", "question", reverse("admin_sql")),
    ]
    return [*ways, Way("Repairs", "Every table, for the day when no page helps.", "briefcase", reverse("admin:index"))] if admin.is_superuser else ways


@never_cache
@admins_only
def home(request):
    now = timezone.now()
    this_week = with_counts(Event.objects.upcoming().filter(starts_at__lt=now + timedelta(days=7)).exclude(status=Event.Status.CANCELLED))
    for_you, found = waiting_for(request.user), checks()
    return render(request, "admins/home.html", {
        "for_you": for_you, "checks": found, "wrong": number_of([], found), "admin_to_do": number_of(for_you, found),
        "this_week": this_week.select_related("kind"), "ways": _ways(request.user),
    })


@never_cache
@admins_only
def running(request):
    return render(request, "admins/running.html", {
        "checks": checks(), "last_hour": last_hour(), "worker": worker(), "backups": BackupRun.objects.all()[:BACKUPS_SHOWN],
    })


# --- What changed -----------------------------------------------------------------------------------


@never_cache
@admins_only
def changes(request):
    """Everything that somebody changed, the newest first."""
    form = ChangesForm(request.GET)
    form.is_valid()
    asked = history.Asked(**{name: form.cleaned_data.get(name) or "" for name in form.fields}, before=request.GET.get("before", ""))
    entries, older = history.entries(asked)
    return render(request, "admins/changes.html", {
        "form": form, "is_cut": any([asked.kind, asked.event, asked.who, asked.day]), "entries": entries, "older": older, "is_later_page": bool(asked.before)})


@never_cache
@admins_only
def changes_of(request, kind, pk):
    """All that ever happened to one thing."""
    kind = history.kinds().get(kind)
    name = history.name_of(kind, pk) if kind else ""
    if not name:
        raise Http404
    page = Paginator(history.of_one(kind, pk), history.ON_A_PAGE).get_page(request.GET.get("page"))
    return render(request, "admins/changes_of.html", {"kind": kind, "name": name, "entries": history.entries_of(kind, page.object_list), "page": page})
