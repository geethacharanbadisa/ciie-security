"""The pages where organisers look after who takes part in an event: everyone on one list, one person, adding someone, what is done
with the ticked people, and what everybody answered at sign-up."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import capfirst, get_text_list
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.rules import Rights
from access.selectors import event_for
from attendance.selectors import noted_about
from details.fields import details_of
from details.forms import CLASH, DetailsForm
from notices import logins
from people.finder import search
from people.forms import box_for
from people.logins import TEMP_PASSWORD_DAYS, login_states
from people.models import Person
from teams.forms import WhichTeamForm
from teams.services import TeamError, leave, put_in_team

from .answers import answers_of, tallies, unanswered
from .models import Registration
from .selectors import everyone_at, how_they_came, signup_state
from .services import RegistrationError, add_person, cancel_all

NAMED = 12  # so many of the ticked people are named, before it says how many more there are


def _place(request, slug, pk):
    """The place of one person, on a page where it can be changed."""
    event = event_for(request.user, slug, "edit_teams")
    place = get_object_or_404(everyone_at(event), pk=pk)
    place.event = event
    return place


def _reads_answers(rights) -> bool:
    """The answers are on these pages for whoever asks the questions, or may download them anyway."""
    return rights.can("edit_event") or rights.can("download")


@never_cache
@login_required
def participants(request, slug):
    """Everyone who has a place: to find one of them, to add more, and to tick some who get a team, hear how to sign in, or leave."""
    event = event_for(request.user, slug)
    rights, everyone = Rights(request.user, event), list(everyone_at(event).select_related("team_membership__team__room"))
    questions = list(event.questions_asked()) if _reads_answers(rights) else []
    for place in everyone:
        place.unanswered = unanswered(place, questions)
    may_send_logins = logins.may_send(rights, event, "students")
    can_sign_in = {pk for pk, state in login_states([place.person for place in everyone]).items() if state.done} if may_send_logins else set()
    lists = {
        "": ("Everyone", everyone),
        "no_team": ("Not in a team", [place for place in everyone if event.has("teams") and not place.is_in_a_team]),
        "unanswered": ("Answers missing", [place for place in everyone if place.unanswered]),
        "no_login": ("No login details yet", [place for place in everyone if may_send_logins and place.person_id not in can_sign_in]),
    }
    show = request.GET.get("show", "")
    if show not in lists:
        show = ""
    return render(request, "registrations/people.html", {
        "event": event, "can": rights, "people": lists[show][1], "total": len(everyone), "show": show,
        "lists": [(key, words, len(some)) for key, (words, some) in lists.items() if some or key == show],
        "signup_open": signup_state(event)[0], "may_send_logins": may_send_logins,
    })


# --- Adding someone -----------------------------------------------------------------------------


def _added(request, added):
    """On to their own page where there is a team to choose, else back for the next one."""
    place, name = added.registration, added.registration.person.display_name
    if added.new_here:
        messages.success(request, f"{name} has a place now.")
    else:
        messages.info(request, f"{name} has a place here already.")
    return redirect("participant", place.event.slug, place.pk) if place.event.has("teams") else redirect("participant_add", place.event.slug)


@never_cache
@login_required
def participant_add(request, slug):
    """Someone who is on the website already gets a place, found by an ID, an email or a name."""
    event = event_for(request.user, slug, "edit_teams")
    if request.method == "POST":
        person = get_object_or_404(Person, pk=request.POST.get("person"), is_active=True)
        try:
            return _added(request, add_person(event, person, source=Registration.Source.IMPORT, by=request.user, tell=True))
        except RegistrationError as exc:
            messages.error(request, str(exc))
            return redirect("participant_add", slug)
    query = " ".join(request.GET.get("q", "").split())
    found = search(query)
    here = dict(everyone_at(event).filter(person__in=found).values_list("person", "pk"))
    return render(request, "registrations/add.html", {
        "event": event, "query": query, "found": [(person, here.get(person.pk)) for person in found],
        "signup_url": request.build_absolute_uri(event.get_absolute_url()) if signup_state(event)[0] else "",
    })


def _boxes(form) -> dict:
    """The boxes that say who somebody is, and the others, which can be left empty."""
    first = [form[f"f_{key}"] for key in ("name", "student_id", "email") if f"f_{key}" in form.fields]
    first += [box for box in form if box not in first and box.field.required]
    more = [box for box in form if box not in first]
    return {"form": form, "first": first, "more": more, "more_open": any(box.errors for box in more)}


@never_cache
@login_required
def participant_new(request, slug):
    """Someone who isn't on the website yet gets an account and a place. When they are here after all, their account gets it."""
    event = event_for(request.user, slug, "edit_teams")
    typed = request.GET.get("q", "")
    box = {"email": "f_email", "id_number": "f_student_id", "name": "f_name"}[box_for(typed)]
    form = DetailsForm(request.POST or None, event=event, applies_to="student", prefix="d", initial={box: typed})
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                added = add_person(event, form.who(), source=Registration.Source.IMPORT, by=request.user, tell=True)
                form.save_extra(added.registration.person)
            return _added(request, added)
        except RegistrationError as exc:
            form.add_error(None, capfirst(str(exc)))
    return render(request, "registrations/details.html", {"event": event, **_boxes(form)})


# --- One person -----------------------------------------------------------------------------------


@never_cache
@login_required
def participant(request, slug, pk):
    """Someone who has a place: how they got it, whether they came, their team, their details, how they sign in and what they answered."""
    place = _place(request, slug, pk)
    event, member, rights = place.event, getattr(place, "team_membership", None), Rights(request.user, place.event)
    questions = list(event.questions_asked()) if _reads_answers(rights) else []
    return render(request, "registrations/person.html", {
        "event": event, "place": place, "person": place.person, "source": how_they_came(place), "noted": noted_about(place),
        "details": details_of(event, place.person), "member": member,
        "teammates": get_text_list([mate.registration.person.display_name for mate in member.team.members.exclude(pk=member.pk)
                                    .select_related("registration__person")], "and") if member else "",
        "answers": answers_of(place, questions), "missing": unanswered(place, questions),
        "emails": event.emails.filter(person=place.person) if rights.can("email_people") else [],
        "login": login_states([place.person])[place.person_id] if logins.may_send(rights, event, "students") else None,
    })


@never_cache
@login_required
def participant_details(request, slug, pk):
    place = _place(request, slug, pk)
    form = DetailsForm(request.POST or None, event=place.event, applies_to="student", person=place.person, by=request.user, prefix="d")
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                form.save_to(place.person)
        except ValidationError as exc:
            form.add_error(None, exc)
        except IntegrityError:
            form.add_error(None, CLASH)
        else:
            messages.success(request, f"Saved {place.person.display_name}.")
            return redirect("participant", slug, pk)
    return render(request, "registrations/details.html", {"event": place.event, "place": place, "form": form, "first": list(form)})


# --- The ticked people ----------------------------------------------------------------------------


def _people(places) -> str:
    return places[0].person.display_name if len(places) == 1 else f"{len(places)} people"


def _named(places) -> str:
    names = [place.person.display_name for place in places[:NAMED]]
    if len(places) > NAMED:
        names.append(f"{len(places) - NAMED} more")
    return get_text_list(names, "and")


def _say(request, words, notes, teams_before) -> None:
    messages.success(request, words)
    for note in notes:
        messages.warning(request, note)
    for team in teams_before:
        if not team.members.exists():
            messages.info(request, f"Nobody is in {team.name} any more. You can delete it on the Teams page.")


def _email_logins(request, event, places) -> None:
    """How to sign in, to these people, as far as this admin may send them that."""
    sent, left_out = logins.send_to(event, "students", places, by=request.user)
    if sent:
        messages.success(request, f"Login details are on their way to {_people(sent)}.")
    for person, why in left_out:
        messages.warning(request, f"Nothing went to {person.display_name} ({why}).")


@login_required
@require_POST
def participants_ticked(request, slug):
    """The people who were ticked get a team, leave the one they have, get an email with their login details, or leave the event. It
    names them first and asks."""
    event, do = event_for(request.user, slug, "edit_teams"), request.POST.get("do")
    if do == "login" and not logins.may_send(Rights(request.user, event), event, "students"):
        raise PermissionDenied
    if do not in ("login", "remove") and not (do in ("team", "no_team") and event.has("teams")):
        raise Http404
    ticked = list(everyone_at(event).filter(pk__in=[pk for pk in request.POST.getlist("ids") if pk.isdigit()]))
    if not ticked:
        messages.error(request, "Tick at least one person.")
        return redirect("participants", slug)
    sure = request.POST.get("sure") == "1"
    form = WhichTeamForm(request.POST if sure else None, event=event) if event.has("teams") else None
    from_their_page = len(ticked) == 1 and request.POST.get("from") == "person"
    teams_before = {place.team_membership.team for place in ticked if place.is_in_a_team}
    one, are = _people(ticked), "is" if len(ticked) == 1 else "are"
    if sure and do == "team" and form.is_valid():
        try:
            team, notes = put_in_team(event, ticked, team=form.team_chosen, new_name=form.cleaned_data["new_name"])
        except TeamError as exc:
            form.show(exc)
        else:
            _say(request, f"{one} {are} in {team.name} now.", notes, teams_before)
            return redirect("participant", slug, ticked[0].pk) if from_their_page else redirect("participants", slug)
    elif sure and do == "no_team":
        for place in ticked:
            leave(place)
        _say(request, f"{one} {are} not in a team any more.", [], teams_before)
        return redirect("participant", slug, ticked[0].pk) if from_their_page else redirect("participants", slug)
    elif sure and do == "login":
        _email_logins(request, event, ticked)
        return redirect("participant", slug, ticked[0].pk) if from_their_page else redirect("participants", slug)
    elif sure and do == "remove":
        gone, stayed = cancel_all(ticked, by=request.user)
        if gone:
            _say(request, f"{one if gone == len(ticked) else f'{gone} of {one}'} left the event.", stayed, teams_before)
        for reason in [] if gone else stayed:
            messages.error(request, reason)
        return redirect("participants", slug)
    return render(request, "registrations/ticked.html", {
        "event": event, "do": do, "ticked": ticked, "people": one, "names": _named(ticked) if len(ticked) > 1 else "", "form": form,
        "in_teams": bool(teams_before), "from_their_page": from_their_page, "days": TEMP_PASSWORD_DAYS,
        "can_sign_in": sum(state.done for state in login_states([place.person for place in ticked]).values()) if do == "login" else 0,
    })


# --- What everybody answered ----------------------------------------------------------------------


@never_cache
@login_required
def event_answers(request, slug):
    """The answers to the questions at sign-up, question by question."""
    event = event_for(request.user, slug, block="questions")
    rights = Rights(request.user, event)
    if not _reads_answers(rights):
        raise PermissionDenied
    questions, everyone = list(event.questions_asked()), list(everyone_at(event))
    return render(request, "registrations/event_answers.html", {
        "event": event, "can": rights, "tallies": tallies(everyone, questions), "total": len(everyone),
        "missing": [place for place in everyone if unanswered(place, questions)],
    })
