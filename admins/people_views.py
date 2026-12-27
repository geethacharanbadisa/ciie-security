"""Everybody's account, for admins: find someone, see whether they can sign in and what they do at events, correct them, and help
them in."""

from dataclasses import dataclass
from datetime import timedelta

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Q
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.text import capfirst
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.models import EventJob
from access.selectors import own_password_only
from events.models import Event
from mailer.selectors import emails_to
from people import accounts
from people.accounts import Level
from people.decorators import admins_only
from people.finder import find_or_create, look_up
from people.forms import NewPersonForm, box_for
from people.logins import TEMP_PASSWORD_DAYS, send_login_details, way_in
from people.models import Person
from people.services import addresses_of, issue_temp_password

from .forms import LEVELS, LevelForm, PersonForm

ON_A_PAGE = 50
SHOWN = 5  # of the emails to one person
LISTS = {
    "": ("Everyone", lambda people: people),
    "students": ("Students", lambda people: people.filter(kind=Person.Kind.STUDENT)),
    "faculty": ("Faculty", lambda people: people.filter(kind=Person.Kind.FACULTY)),
    "admins": ("Admins", lambda people: people.filter(pk__in=Person.objects.admins())),
    "organisers": ("Organisers", lambda people: people.filter(pk__in=EventJob.objects.organisers().active().values("person"))),
    "off": ("Switched off", lambda people: people.filter(is_active=False)),
}
CLASH = "Not saved: someone else already uses this email, KL ID or employee ID. It may have been saved a moment ago."


@never_cache
@admins_only
def people(request):
    query, show = " ".join(request.GET.get("q", "").split()), request.GET.get("show", "")
    found, show = look_up(query), show if show in LISTS else ""
    in_order = LISTS[show][1](found).alias(is_nameless=Q(full_name="")).order_by("is_nameless", Lower("full_name"), "pk")
    page = Paginator(in_order, ON_A_PAGE).get_page(request.GET.get("page"))
    return render(request, "admins/people.html", {
        "query": query, "show": show, "page": page, "admins": set(Person.objects.admins().filter(pk__in=page.object_list).values_list("pk", flat=True)),
        "lists": [(key, words, cut(found).count()) for key, (words, cut) in LISTS.items()],
    })


@never_cache
@admins_only
def add(request):
    """Somebody who isn't on the website yet. When they are here after all, this leads to the account they have."""
    typed = request.GET.get("q", "")
    form = NewPersonForm(request.POST or None, initial={box_for(typed): typed})
    if request.method == "POST" and form.is_valid():
        found = find_or_create(**form.person())
        if not found.problem:
            name = found.person.display_name
            messages.success(request, f"{name} has an account now." if found.created else f"{name} was here already. This is their account.")
            return redirect("admin_person", found.person.pk)
        form.add_error(None, f"{capfirst(found.problem)}.")
    return render(request, "layouts/boxes.html", {
        "form": form, "heading": "Add someone", "title": "People", "back_url": reverse("admin_people"), "back_name": "People", "button": "Add them",
        "lead": "Students and faculty can make an account themselves. Add someone here when they can't.",
    })


# --- One person -----------------------------------------------------------------------------------


@dataclass
class AtAnEvent:
    """Something that somebody does, or has, at one event."""

    event: Event
    says: str
    url: str


def _at_events(person) -> list[AtAnEvent]:
    """Their jobs and their places, the newest event first."""
    lines = [AtAnEvent(job.event, f"{job.get_job_display()}{'' if job.is_active else ' (switched off)'}", reverse("event_people", args=[job.event.slug]))
             for job in person.jobs.select_related("event")]
    for place in person.registrations.select_related("event__kind").prefetch_related("presences"):
        event = place.event
        says = "Gave their place back" if not place.is_confirmed else "Was there" if place.came else "Had a place" if event.is_over else "Has a place"
        page = "hackathon_manage_student_edit" if event.is_hackathon else "participant"
        lines.append(AtAnEvent(event, says, reverse(page, args=[event.slug, place.pk]) if place.is_confirmed else ""))
    return sorted(lines, key=lambda line: line.event.starts_at, reverse=True)


def _details(person) -> list[tuple[str, str]]:
    """[(what it is, what it says)], without the empty ones."""
    also = [address for address in addresses_of(person) if address != person.email]
    return [(label, value) for label, value in [
        ("Email", person.email), ("Can sign in with", ", ".join(also)), ("Another email", person.contact_email),
        ("KL ID", person.student_id), ("Employee ID", person.employee_id), ("Login ID", person.login_id), ("Phone", person.phone),
        ("College", person.institution), ("Department" if person.is_faculty else "Branch", person.branch),
        ("Year of study", person.year_of_study), ("Designation", person.designation),
    ] if value]


@never_cache
@admins_only
def person(request, pk):
    person, by = get_object_or_404(Person, pk=pk), request.user
    level, may_change = accounts.level_of(person), accounts.may_change(person, by)
    emails = list(emails_to(person, addresses_of(person))[:SHOWN + 1])
    return render(request, "admins/person.html", {
        "person": person, "level": level, "level_says": LEVELS[level], "way_in": way_in(person), "may_change": may_change,
        "is_you": person == by, "own_password": own_password_only([person], by).get(person.pk, ""), "details": _details(person),
        "at_events": _at_events(person), "emails": emails[:SHOWN], "has_more_emails": len(emails) > SHOWN,
    })


def _to_their_page(request, person, words, tag=messages.SUCCESS):
    messages.add_message(request, tag, words)
    return redirect("admin_person", person.pk)


@never_cache
@admins_only
def details(request, pk):
    person = get_object_or_404(Person, pk=pk)
    if not accounts.may_change(person, request.user):
        return _to_their_page(request, person, "Only a main admin changes the account of another admin.", messages.ERROR)
    name, email = person.display_name, person.email
    form = PersonForm(request.POST or None, instance=person)
    if request.method == "POST" and form.is_valid():
        try:
            form.save()
        except IntegrityError:
            form.add_error(None, CLASH)
        else:
            new_email = f" They sign in with {person.email} now." if person.email and person.email != email else ""
            return _to_their_page(request, person, f"Saved {person.display_name}.{new_email}")
    return render(request, "admins/person_details.html", {
        "form": form, "heading": "Details", "title": name, "back_url": reverse("admin_person", args=[pk]), "back_name": name,
    })


@never_cache
@admins_only
def level(request, pk):
    """Whether somebody is an admin. Main admins say so, and nobody about themselves."""
    person = get_object_or_404(Person, pk=pk)
    form = LevelForm(request.POST or None, initial={"level": accounts.level_of(person)})
    if request.method == "POST" and form.is_valid():
        try:
            accounts.change_level(person, form.cleaned_data["level"], by=request.user)
        except accounts.NotAllowed as why:
            return _to_their_page(request, person, str(why), messages.ERROR)
        words = {Level.JOBS: "is not an admin", Level.ADMIN: "is an admin", Level.MAIN: "is a main admin"}[form.cleaned_data["level"]]
        return _to_their_page(request, person, f"{person.display_name} {words} now.")
    return render(request, "layouts/boxes.html", {
        "form": form, "heading": "What they may do", "title": person.display_name, "back_url": reverse("admin_person", args=[pk]),
        "back_name": person.display_name,
    })


@never_cache
@admins_only
@require_POST
def do(request, pk):
    """The buttons on somebody's page: switch the account on or off, unlock it, or give them a new password, by email or here."""
    person, what = get_object_or_404(Person, pk=pk), request.POST.get("do")
    try:
        if what in ("on", "off"):
            accounts.switch(person, on=what == "on", by=request.user)
            return _to_their_page(request, person, f"The account of {person.display_name} is switched {what}.")
        if what == "unlock":
            accounts.unlock(person, by=request.user)
            return _to_their_page(request, person, f"{person.display_name} can try their password again.")
    except accounts.NotAllowed as why:
        return _to_their_page(request, person, str(why), messages.ERROR)
    if why := own_password_only([person], request.user).get(person.pk):
        return _to_their_page(request, person, f"{person.display_name}: {why}.", messages.ERROR)
    if what == "show" and person.is_active:
        until = timezone.now() + timedelta(days=TEMP_PASSWORD_DAYS)
        return render(request, "admins/password.html", {"person": person, "password": issue_temp_password(person, until), "until": until})
    if what == "send" and send_login_details(person, role="staff" if person.jobs.exists() else "student"):
        return _to_their_page(request, person, f"An email with a new password is on its way to {person.email}.")
    return _to_their_page(request, person, "Nothing was sent. An email with a password went out a few minutes ago, or there is no address for one.",
                          messages.WARNING)
