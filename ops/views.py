"""The switches of the website, for admins."""

from copy import copy

from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.text import get_text_list
from django.views.decorators.cache import never_cache

from people.decorators import admins_only

from .forms import SwitchesForm
from .models import SiteSettings
from .switches import not_as_usual


@never_cache
@admins_only
def switches(request):
    form = SwitchesForm(request.POST or None, instance=copy(SiteSettings.load()))  # the page around it shows what is saved
    if request.method == "POST" and form.is_valid():
        form.save()
        off = not_as_usual()
        if off:
            messages.warning(request, f"Saved. From now on {get_text_list(off, 'and')}, until you switch it on again.")
        else:
            messages.success(request, "Saved.")
        return redirect("admin_home")
    return render(request, "ops/switches.html", {
        "form": form, "heading": "Switches", "title": "The whole website", "back_url": reverse("admin_home"), "back_name": "Admin",
        "lead": "They work at once, on every page and at every event. As a rule all of them are on.",
    })
