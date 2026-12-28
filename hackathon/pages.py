"""What the pages of a hackathon share: who may open one, the tabs at the top, a list whose rows can be ticked, and a form."""

from dataclasses import dataclass

from django.http import Http404
from django.shortcuts import render
from django.urls import reverse

from access.parts import RUN_EVENT
from access.rules import Rights, is_admin
from access.selectors import event_for


@dataclass
class Row:
    """One line of a list: what stands in it, and its buttons."""

    cells: list
    edit: str | None = None  # where they lead
    delete: str | None = None
    send: dict | None = None  # the one that emails somebody how to sign in
    id: int | None = None  # for what is done with the ticked rows


@dataclass
class ForTicked:
    """What can be done with the ticked rows of a list."""

    url: str
    actions: list[tuple[str, str, str]]  # (its value, how it is called, what to ask first: N is how many are ticked)
    teams: list | None = None  # to choose from, when an action needs one
    rooms: list | None = None


def hackathon_for(request, slug, right=RUN_EVENT, block=""):
    """The hackathon at this address, for whoever has this right there."""
    event = event_for(request.user, slug, right, block)
    if not event.is_hackathon:
        raise Http404
    return event


def address(event, page, *args) -> str:
    """Of one of the pages where a hackathon is changed: their names in urls.py all begin in the same way."""
    return reverse(f"hackathon_manage_{page}", args=[event.slug, *args])


# --- What somebody chose ------------------------------------------------------------------------------


def one_of(rows, number):
    """The row with this number, as a box or an address says it, or None."""
    return rows.filter(pk=number).first() if number and number.isdecimal() else None


def the_one(rows, number):
    """The same, where nothing can be done without it."""
    if (found := one_of(rows, number)) is None:
        raise Http404
    return found


def ticked(request, rows, box="ids") -> list:
    """The rows that somebody ticked."""
    numbers = (request.POST if request.method == "POST" else request.GET).getlist(box)
    return list(rows.filter(pk__in=[number for number in numbers if number.isdecimal()]))


# --- What a page shows --------------------------------------------------------------------------------


def show(request, template, event, section, **more):
    """A page with the tabs at the top. section: the tab that it belongs to."""
    return render(request, template, {
        "event": event, "section": section, "can": Rights(request.user, event), "is_admin": is_admin(request.user), **more})


def show_list(request, event, section, title, headers, rows: list[Row], *, sheet="", **more):
    """A list with a heading above each column. sheet: the kind of Excel sheet that fills it, if there is one. more: what else
    templates/hackathon/manage_list.html can show, such as the button that adds somebody."""
    import_url = f"{reverse('upload_start', args=[event.slug])}?kind={sheet}" if sheet and Rights(request.user, event).can("import") else ""
    return show(request, "hackathon/manage_list.html", event, section, title=title, headers=headers, rows=rows, import_url=import_url, **more)


def show_form(request, event, section, title, forms, back, template="layouts/form.html", **more):
    return show(request, template, event, section, title=title, forms=forms, back=back, **more)
