"""The pages from which the people of an event hear how to sign in: login details with a temporary password in them, and invites
without one."""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache

from access.rules import Rights
from access.selectors import event_for
from ops.words import counted
from people.logins import TEMP_PASSWORD_DAYS
from spreadsheets.writing import download

from . import logins
from .exports import logins_file
from .invites import Invites


def _their_list(event, who) -> tuple[str, str]:
    """(the title of the page that lists this group, its address)"""
    title, page = ("People", "participants") if who == "students" else ("Who does what", "event_people")
    return title, reverse(page, args=[event.slug])


@never_cache
@login_required
def login_details(request, slug, who):
    """By email to everyone who has none yet, to everyone, or (from their list) to one person. Or in an Excel file."""
    event = event_for(request.user, slug)
    if who not in logins.GROUPS:
        raise Http404
    if not logins.may_send(Rights(request.user, event), event, who):
        raise PermissionDenied
    people, skipped = logins.who_can_get_them(event, who, request.user)
    so_far, (title, back) = logins.HowFar(people), _their_list(event, who)
    if file := request.POST.get("file"):
        if in_it := people if file == "all" else so_far.without:
            return download(*logins_file(event, logins.whose(event, who), logins.passwords_for(event, in_it), request.user))
        messages.info(request, "Everyone here has a password by now.")
        return redirect("event_login_details", slug, who)
    if request.method == "POST":
        _send_login_details(request, event, who, so_far)
        return redirect(back)
    return render(request, "notices/login_details.html", {
        "event": event, "title": title, "back": back, "who": logins.whose(event, who), "so_far": so_far, "skipped": skipped, "many": len(people),
        "days": TEMP_PASSWORD_DAYS, "file_works_until": logins.file_works_until(event)})


def _send_login_details(request, event, who, so_far) -> None:
    if request.POST.get("person"):
        chosen = [person for person, _ in so_far.rows if str(person.pk) == request.POST["person"]]
        if not chosen:
            raise Http404
    else:
        chosen = {"remaining": so_far.remaining, "all": so_far.emailable}.get(request.POST.get("scope"))
        if chosen is None:
            raise Http404
    sent = logins.send(event, who, chosen)
    if sent:
        messages.success(request, f"Login details are on their way to {chosen[0].display_name if len(chosen) == 1 else counted(sent, 'person', 'people')}.")
    if len(chosen) - sent:
        messages.info(request, f"Nothing went to {counted(len(chosen) - sent, 'person', 'people')}: they got their login details a few minutes ago.")
    if not chosen:
        messages.info(request, "Nobody to send to.")


@never_cache
@login_required
def invites(request, slug):
    """First what is still missing, then an email to everyone that they can sign in. Nobody gets a second one by accident."""
    event = event_for(request.user, slug, "email_people")
    all_of_them = Invites(event)
    if request.method == "POST":
        places = all_of_them.for_whom(request.POST.get("action"), request.POST.getlist("chosen"))
        if event.is_draft:
            messages.error(request, "The event isn't on the website yet, so nobody hears of it.")
        elif not request.POST.get("confirm"):
            messages.error(request, "Tick the box to confirm before sending.")
        elif places is None:
            raise Http404
        else:
            messages.success(request, f"{all_of_them.send(places)} invite(s) queued. They go out within the sending limits; sign-in codes go first.")
        return redirect("event_invites", slug)
    return render(request, "notices/invites.html", {
        "event": event, "rows": all_of_them.rows(), "progress": all_of_them.progress(), "missing": all_of_them.missing(),
        "minutes": all_of_them.minutes(), "a_minute": settings.MAIL_RATE_PER_MINUTE})
