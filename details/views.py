"""The pages where whoever may choose them looks after the fields of an event: what it asks students and faculty for."""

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
from .fields import fields_of
from .forms import FieldForm


@never_cache
@login_required
def fields(request, slug):
    event = event_for(request.user, slug, block="teams")
    return render(request, "details/fields.html", {
        "event": event, "can": Rights(request.user, event), "fields": [*fields_of(event, "student"), *fields_of(event, "faculty")]})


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
            messages.success(request, "Field saved.")
            return redirect("event_fields", slug)
    return render(request, "layouts/form.html", {
        "event": event, "section": "fields", "title": f"Edit {field.label}" if field else "Add a field", "forms": [form],
        "back": reverse("event_fields", args=[slug]),
        "delete_url": reverse("event_field_delete", args=[slug, field.pk]) if field and not field.builtin else "",
    })


@login_required
@require_POST
def field_delete(request, slug, pk):
    event = event_for(request.user, slug, "manage_fields", "teams")
    services.delete_field(get_object_or_404(event.detail_fields, pk=pk, builtin=""))
    messages.success(request, "Field deleted. Values already saved for it stay in the database.")
    return redirect("event_fields", slug)
