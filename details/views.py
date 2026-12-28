"""The pages for the fields of an event: what it knows about everyone who takes part, and about its judges and mentors."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.rules import Rights
from access.selectors import event_for

from . import services
from .fields import fields_of, whom_of
from .forms import FieldForm


@never_cache
@login_required
def fields(request, slug):
    event = event_for(request.user, slug, block="teams")
    lists = [(whom, fields_of(event, applies_to)) for applies_to, whom in whom_of(event).items()]
    return render(request, "details/fields.html", {"event": event, "can": Rights(request.user, event), "lists": lists})


@never_cache
@login_required
def field_page(request, slug, pk=None):
    """A new field, or one to change."""
    event = event_for(request.user, slug, "manage_fields", "teams")
    field = get_object_or_404(event.detail_fields, pk=pk) if pk else None
    form = FieldForm(request.POST or None, instance=field, event=event)
    if request.method == "POST" and form.is_valid():
        try:
            services.save_field(form.save(commit=False))
        except ValidationError as why:
            form.add_error(None, why)
        else:
            messages.success(request, f"{form.instance.label} is on the list.")
            return redirect("event_fields", slug)
    return render(request, "details/field.html", {
        "form": form, "field": field, "heading": field.label if field else "Something more to know", "title": event.title,
        "back_url": reverse("event_fields", args=[slug]), "back_name": "What you know about people",
    })


@login_required
@require_POST
def field_delete(request, slug, pk):
    event = event_for(request.user, slug, "manage_fields", "teams")
    field = get_object_or_404(event.detail_fields, pk=pk, builtin="")
    services.delete_field(field)
    messages.success(request, f"{field.label} is off the list.")
    return redirect("event_fields", slug)
