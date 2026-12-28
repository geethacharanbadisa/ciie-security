"""The pages where the organisers of an event write to its people, remind them, and see which emails went out."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import urlencode
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.rules import Rights
from access.selectors import event_for
from mailer.selectors import Outlook, outlook
from mailer.services import try_again
from ops.words import counted

from . import services
from .forms import LineForm, NoticeForm
from .groups import group_at
from .letters import BY_THEMSELVES, LETTERS
from .selectors import by_themselves, one_that_went_out, to_send, went_out
from .services import NoticeError


def _event(request, slug):
    return event_for(request.user, slug, "email_people")


def _get_it(n) -> str:
    return counted(n, "person gets it", "people get it")


@never_cache
@login_required
def emails(request, slug):
    """Everything about the emails of one event."""
    event = _event(request, slug)
    return render(request, "notices/emails.html", {
        "event": event, "drafts": [(notice, group_at(event, notice.to_group)) for notice in event.notices.drafts()], "letters": to_send(event),
        "by_themselves": by_themselves(event), "went_out": went_out(event), "can": Rights(request.user, event)})


# --- A message of their own -------------------------------------------------------------------------


@never_cache
@login_required
def write(request, slug, pk=None):
    """The boxes for a new message, or for a draft. The next page shows how it arrives, before anybody gets it."""
    event = _event(request, slug)
    notice = get_object_or_404(event.notices.drafts(), pk=pk) if pk else None
    form = NoticeForm(request.POST or None, instance=notice, event=event, initial={"to_group": request.GET["to"]} if "to" in request.GET else None)
    if request.method == "POST" and form.is_valid():
        notice = services.change(notice, **form.cleaned_data) if notice else services.write(event, request.user, **form.cleaned_data)
        return redirect(notice)
    return render(request, "notices/write.html", {
        "form": form, "title": event.title, "heading": "Change the message" if notice else "Write to people",
        "lead": "Nobody gets it yet. The next page shows how it arrives.", "button": "Look at it first",
        "back_url": notice.get_absolute_url() if notice else reverse("event_emails", args=[slug]), "back_name": "The message" if notice else "Emails"})


def _by_email(people) -> Outlook:
    """What becomes of an email to those of them who have an address."""
    return outlook(sum(bool(person.email) for person in people))


@never_cache
@login_required
def message(request, slug, pk):
    """A message: how it arrives and who it is for, the button that sends it and, after that, what became of it."""
    event = _event(request, slug)
    notice = get_object_or_404(event.notices.select_related("written_by"), pk=pk)
    people = services.readers(notice)
    return render(request, "notices/message.html", {
        "event": event, "notice": notice, "group": group_at(event, notice.to_group), "people": people, "outlook": _by_email(people),
        "letter": services.as_an_email(notice, request.user), "words": services.to_share(notice),
        "went_out": one_that_went_out(event, notice.about) if notice.sent_at else None,
        "whatsapp": f"https://wa.me/?{urlencode({'text': services.to_share(notice)})}"})


@login_required
@require_POST
def message_do(request, slug, pk):
    """Send it, send it only to oneself, or delete it."""
    event, do = _event(request, slug), request.POST.get("do")
    notice = get_object_or_404(event.notices, pk=pk)
    if do == "delete":
        services.delete(notice)
        messages.success(request, f"\"{notice.subject}\" is deleted.")
        return redirect("event_emails", slug)
    if do == "try":
        if services.try_out(notice, request.user):
            messages.success(request, f"It is on its way to {request.user.email}.")
        else:
            messages.error(request, "The website doesn't know your email address.")
    elif do == "send":
        expected = _by_email(services.readers(notice))
        try:
            read, emailed = services.send(notice)
        except NoticeError as exc:
            messages.error(request, str(exc))
        else:
            alone = f" {read - emailed} of them {'has' if read - emailed == 1 else 'have'} no email address here." if notice.by_email and emailed < read else ""
            messages.success(request, f"It is on the event's page now, for {counted(read, 'person', 'people')}.{alone}"
                                      f"{f' {expected.says}' if emailed else ''}")
    else:
        raise Http404
    return redirect(notice)


# --- Ready-made letters -----------------------------------------------------------------------------


@never_cache
@login_required
def ready(request, slug, key):
    """One of the ready-made letters: who still has to get it, how it arrives, and the button that sends it."""
    event = _event(request, slug)
    if key not in LETTERS:
        raise Http404
    letter, form = LETTERS[key](event), LineForm(request.POST or None)
    to, note = letter.still_to_go(), form.cleaned_data["note"] if form.is_valid() else ""
    expected = outlook(len(to))
    if form.is_valid() and request.POST.get("do") == "send":
        n = services.send_ready(letter, to, note)
        messages.success(request, f"{_get_it(n)}. {expected.says}" if n else "Nobody waits for this one any more.")
        return redirect("event_emails", slug)
    shown = to[0] if to else letter.example(request.user)
    return render(request, "notices/ready.html", {
        "event": event, "letter": letter, "form": form, "people": [one.person for one in to], "says": letter.says(len(to)) if to else "",
        "outlook": expected, "looks": letter.as_it_arrives(shown, note) if shown else None,
        "by_itself": next((one for one in by_themselves(event) if one.letter.key == key), None)})


@login_required
@require_POST
def by_itself(request, slug):
    """The switch of a letter that goes out by itself."""
    event, rule = _event(request, slug), request.POST.get("rule")
    letter, is_on = next((letter for letter in BY_THEMSELVES if letter.rule == rule), None), request.POST.get("on") == "1"
    if letter is None:
        raise Http404
    services.switch(event, **{rule: is_on})
    messages.success(request, f"\"{letter.name}\" {'goes out by itself now' if is_on else 'does not go out by itself any more'}.")
    return redirect("event_emails", slug)


# --- What went out ----------------------------------------------------------------------------------


@never_cache
@login_required
def one_letter(request, slug, about):
    """Who got one of the letters of this event, and what happened to the emails that didn't go out."""
    event = _event(request, slug)
    letter = one_that_went_out(event, about)
    if letter is None:
        raise Http404
    theirs = event.emails.filter(about=about)
    if request.method == "POST":
        if request.POST.get("do") == "again":
            messages.success(request, f"{_get_it(try_again(theirs))} after all.")
        else:
            messages.success(request, f"{services.stop(event, about)} of them will not go out.")
        return redirect("event_letter", slug, about)
    emails, places = list(theirs.select_related("person").order_by("person__full_name", "created_at")), {}
    if Rights(request.user, event).can("edit_teams") and not event.is_hackathon:
        places = dict(event.registrations.with_a_place().values_list("person", "pk"))
    for email in emails:
        email.place = places.get(email.person_id)  # whoever has one has a page, where their address can be corrected
    return render(request, "notices/went_out.html", {"event": event, "letter": letter, "emails": emails})
