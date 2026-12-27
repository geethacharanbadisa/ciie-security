"""Asking to be faculty, and the page where admins and organisers say yes or no to that."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from people.navigation import next_page

from . import services
from .forms import AnswerForm, FacultyRequestForm
from .rules import is_admin
from .selectors import accounts_like, events_where, requests_to_answer

ANSWERED_SHOWN = 30


@never_cache
@login_required
def ask(request):
    person, next_url = request.user, next_page(request)
    if person.is_faculty:
        messages.info(request, "You are faculty already.")
        return redirect("my_events")
    last, form = person.faculty_requests.select_related("event").first(), None
    if not (last and last.is_waiting):
        form = FacultyRequestForm(request.POST or None, initial={"full_name": person.full_name, "phone": person.phone, "department": person.branch})
        if request.method == "POST" and form.is_valid():
            try:
                services.ask_to_be_faculty(person, **form.cleaned_data)
            except services.RequestError as why:
                messages.error(request, str(why))
            else:
                messages.success(request, "Your request is on its way. You get an email with the answer.")
            return redirect(next_url or "faculty_register")
    return render(request, "access/ask_to_be_faculty.html", {"form": form, "last": last, "next": next_url})


def _to_answer(person):
    if not is_admin(person) and not events_where(person, "approve_requests").exists():
        raise PermissionDenied
    return requests_to_answer(person).select_related("person", "event", "decided_by")


@never_cache
@login_required
def requests(request):
    asked = _to_answer(request.user)
    return render(request, "access/faculty_requests.html", {
        "waiting": [(one, accounts_like(one)) for one in asked.waiting().order_by("created_at")],
        "answered": asked.exclude(decided_at=None).order_by("-decided_at")[:ANSWERED_SHOWN],
    })


@login_required
@require_POST
def answer(request, pk):
    one, form = get_object_or_404(_to_answer(request.user), pk=pk), AnswerForm(request.POST)
    if not form.is_valid():
        messages.error(request, " ".join(error for errors in form.errors.values() for error in errors))
        return redirect("faculty_requests")
    said = form.cleaned_data
    try:
        if said["answer"] == "yes":
            services.approve_request(one, by=request.user, note=said["note"], is_somebody_else=said["is_somebody_else"])
            messages.success(request, f"{one.full_name} is faculty now, and gets an email about it.")
        else:
            services.reject_request(one, by=request.user, note=said["note"])
            messages.success(request, f"{one.full_name} gets an email that it isn't approved.")
    except services.RequestError as why:
        messages.error(request, str(why))
    return redirect("faculty_requests")
