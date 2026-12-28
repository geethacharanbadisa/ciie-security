"""The pages from which the people of an event hear how to sign in: login details with a temporary password in them, and invites
without one."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache

from access.rules import Rights
from access.selectors import event_for
from mailer.models import OutboxEmail
from mailer.selectors import outlook
from ops.words import counted
from people.logins import TEMP_PASSWORD_DAYS
from spreadsheets.writing import download

from . import logins
from .exports import logins_file
from .invites import Invites
from .who_hears import who_hears


def _their_list(event, who) -> tuple[str, str]:
    """(the title of the page that lists this group, its address)"""
    title, page = ("People", "participants") if who == "students" else ("Who does what", "event_people")
    return title, reverse(page, args=[event.slug])


@never_cache
@login_required
def login_details(request, slug, who):
    """By email to everyone who has none yet, to everyone, or (from their list) to one person. Or in an Excel file. Of those who take
    part, only the leader of each team gets them, unless the page is asked for everyone."""
    event = event_for(request.user, slug)
    if who not in logins.GROUPS:
        raise Http404
    if not logins.may_send(Rights(request.user, event), event, who):
        raise PermissionDenied
    hears = who_hears(event, request.GET.get("show")) if who == "students" else None
    people, skipped = logins.who_can_get_them(event, who, request.user, hears)
    so_far, (title, back) = logins.HowFar(people), _their_list(event, who)
    whose = "team leaders" if hears and hears.only_leaders else logins.whose(event, who)
    if file := request.POST.get("file"):
        if in_it := people if file == "all" else so_far.without:
            return download(*logins_file(event, whose, logins.passwords_for(event, in_it), request.user))
        messages.info(request, "Everyone here has a password by now.")
        return redirect(request.get_full_path())
    if request.method == "POST":
        _send_login_details(request, event, who, so_far, hears)
        return redirect(back)
    return render(request, "notices/login_details.html", {
        "event": event, "title": title, "back": back, "who": whose, "so_far": so_far, "skipped": skipped, "many": len(people), "hears": hears,
        "lists": hears.lists if hears else [], "show": hears.show if hears else "",
        "outlook": outlook(len(so_far.remaining or so_far.emailable), OutboxEmail.Kind.LOGIN),
        "days": TEMP_PASSWORD_DAYS, "file_works_until": logins.file_works_until(event)})


def _send_login_details(request, event, who, so_far, hears) -> None:
    if request.POST.get("person"):
        chosen = [person for person, _ in so_far.rows if str(person.pk) == request.POST["person"]]
        if not chosen:
            raise Http404
    else:
        chosen = {"remaining": so_far.remaining, "all": so_far.emailable}.get(request.POST.get("scope"))
        if chosen is None:
            raise Http404
    sent = logins.send(event, who, chosen, hears)
    if sent:
        messages.success(request, f"Login details are on their way to {chosen[0].display_name if len(chosen) == 1 else counted(sent, 'person', 'people')}.")
    if len(chosen) - sent:
        messages.info(request, f"Nothing went to {counted(len(chosen) - sent, 'person', 'people')}: they got their login details a few minutes ago.")
    if not chosen:
        messages.info(request, "Nobody to send to.")


@never_cache
@login_required
def invites(request, slug):
    """First what is still missing, then an email that they can sign in, to the leader of each team or to everyone. Nobody gets a second
    one by accident."""
    event = event_for(request.user, slug, "email_people")
    hears = who_hears(event, request.GET.get("show"))
    all_of_them = Invites(event, hears)
    if request.method == "POST":
        places = all_of_them.for_whom(request.POST.get("action"), request.POST.getlist("chosen"))
        if event.is_draft:
            messages.error(request, "The event isn't on the website yet, so nobody hears of it.")
        elif not request.POST.get("confirm"):
            messages.error(request, "Tick the box to confirm before sending.")
        elif places is None:
            raise Http404
        else:
            sent = all_of_them.send(places)
            messages.success(request, f"{counted(sent, 'email is', 'emails are')} on the way." if sent else "Nobody to send to.")
        return redirect(request.get_full_path())
    progress = all_of_them.progress()
    return render(request, "notices/invites.html", {
        "event": event, "rows": all_of_them.rows(), "progress": progress, "missing": all_of_them.missing(), "hears": hears,
        "lists": hears.lists, "show": hears.show, "outlook": outlook(progress["never"])})
