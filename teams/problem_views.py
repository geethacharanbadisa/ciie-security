"""The pages where organisers say how teams work, make the list of problem statements for them, and read their ideas."""

from copy import copy

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.text import get_text_list
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.rules import Rights, is_admin
from access.selectors import event_for
from ops import json_files
from ops.words import counted
from people.navigation import next_page

from . import ideas, problem_file
from .forms import ProblemForm, ProblemsForm, TeamRulesForm
from .models import Problem
from .selectors import category_names, last_moment, problems_are_out, problems_of, rules_of, sorted_into, what_teams_sent, work_of


@never_cache
@login_required
def rules(request, slug):
    """How teams work at an event: how big they are, who makes them, and when they pick a problem and send in their idea."""
    event = event_for(request.user, slug, "edit_teams", "teams")
    # At a hackathon only an admin locks the teams.
    form = TeamRulesForm(request.POST or None, instance=copy(rules_of(event)), may_lock=is_admin(request.user) or not event.is_hackathon)
    back = next_page(request) or reverse("event_teams", args=[slug])
    if request.method == "POST" and form.is_valid():
        ideas.ask_for(event, **form.answers)
        messages.success(request, "Saved.")
        return redirect("event_problems_file", slug) if request.POST.get("then") == "file" else redirect(back)
    return render(request, "teams/rules.html", {
        "form": form, "event": event, "problems": event.problems.count(), "heading": "How teams work here", "title": event.title, "back_url": back})


# --- The list of problem statements -------------------------------------------------------------


@never_cache
@login_required
def problems(request, slug):
    """The problem statements, category by category, with the teams that picked each one. Whoever looks after the teams can change them."""
    if request.method == "POST":
        event = event_for(request.user, slug, "edit_teams", "problems")
        ideas.move_problem(get_object_or_404(event.problems, pk=request.POST.get("problem")), up=request.POST.get("move") == "up")
        return redirect("event_problems", slug)
    event = event_for(request.user, slug, block="problems")
    rows = problems_of(event)
    return render(request, "teams/problems.html", {
        "event": event, "can": Rights(request.user, event), "problems": rows, "picked": sum(row.picked for row in rows),
        "teams": event.teams.count(), "are_out": problems_are_out(event), "rules": rules_of(event), "until": last_moment(event),
        "parts": sorted_into(event, rows), "empty": [name for name in category_names(event) if name not in sorted_into(event, rows)],
    })


@never_cache
@login_required
def problem(request, slug, pk=None):
    """Change a problem, or add one."""
    event = event_for(request.user, slug, "edit_teams", "problems")
    row = get_object_or_404(event.problems, pk=pk) if pk else Problem(event=event)
    form = ProblemForm(request.POST or None, instance=row)
    if request.method == "POST" and form.is_valid():
        ideas.save_problem(form.save(commit=False))
        messages.success(request, "Saved.")
        return redirect("event_problems", slug)
    return render(request, "teams/problem.html", {
        "form": form, "problem": row, "picked": row.teams.count() if pk else 0,
        "heading": "Change a problem statement" if pk else "Add a problem statement",
        "title": event.title, "back_url": reverse("event_problems", args=[slug]), "back_name": "Problem statements",
    })


@never_cache
@login_required
def problems_add(request, slug):
    """Several problem statements at once, typed or copied from somewhere."""
    event = event_for(request.user, slug, "edit_teams", "problems")
    form = ProblemsForm(request.POST or None, event=event)
    if request.method == "POST" and form.is_valid():
        given = form.cleaned_data["lines"]
        new = ideas.add_problems(event, given, form.cleaned_data.get("category", ""))
        if new:
            messages.success(request, f"{counted(new, 'problem statement is', 'problem statements are')} on the list now.")
        if new < len(given):
            messages.info(request, f"{len(given) - new} {'was' if len(given) - new == 1 else 'were'} on it already.")
        return redirect("event_problems", slug)
    return render(request, "layouts/boxes.html", {
        "form": form, "heading": "Add several problem statements", "title": event.title, "button": "Add them",
        "lead": "They go to the end of the list. What is on it already stays as it is.",
        "back_url": reverse("event_problems", args=[slug]), "back_name": "Problem statements",
    })


@never_cache
@login_required
def problems_file(request, slug):
    """The categories with their problem statements from one file: choose it or paste it, see what it would change, then say yes."""
    event, text, plan, problems = event_for(request.user, slug, "edit_teams", "teams"), "", None, []
    if request.method == "POST":
        try:
            text = json_files.given(request)
            spec = problem_file.parse(text)
            if request.POST.get("action") == "bring-in":
                done = problem_file.bring_in(event, spec, only_these=request.POST.get("only_these") == "1")
                messages.success(request, f"Done. The file brought {_in_words(done) or 'nothing new'}.")
                return redirect("event_problems" if event.has("problems") else "team_rules", slug)
            plan = problem_file.plan(event, spec)
        except json_files.FileError as why:
            problems = why.problems
    has_list = event.has("problems")
    return render(request, "teams/problem_file.html", {
        "event": event, "heading": "Categories and problem statements", "back_url": reverse("event_problems" if has_list else "team_rules", args=[slug]),
        "back_name": "Problem statements" if has_list else "How teams work here", "plan": plan, "problems": problems, "text": text,
        "for_an_ai": problem_file.words_for_an_ai(event, problems), "has_some": event.problems.exists() or bool(category_names(event)),
    })


def _in_words(done) -> str:
    """What a file brought: "6 new categories, 40 new problem statements and 2 changed ones"."""
    many = [(len(done.new_categories), "new category", "new categories"), (done.new, "new problem statement", ""), (done.changed, "changed one", "")]
    return get_text_list([counted(*each) for each in many if each[0]], "and")


@login_required
def problems_download(request, slug):
    """What is here now, or an example while there is nothing: a file to fill in for the page above."""
    event = event_for(request.user, slug, "edit_teams", "teams")
    response = HttpResponse(problem_file.as_text(problem_file.for_download(event)), content_type="application/json; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{event.slug}-problem-statements.json"'
    return response


@login_required
@require_POST
def problem_delete(request, slug, pk):
    event = event_for(request.user, slug, "edit_teams", "problems")
    ideas.delete_problem(get_object_or_404(event.problems, pk=pk))
    messages.success(request, "The problem statement is deleted.")
    return redirect("event_problems", slug)


# --- The ideas ------------------------------------------------------------------------------------


@never_cache
@login_required
def event_ideas(request, slug):
    """What every team has sent in, and what is still missing."""
    event = event_for(request.user, slug, block="ideas")
    everyone, work, show = what_teams_sent(event), work_of(event), request.GET.get("show", "")
    complete = [team for team in everyone if not team.missing]
    lists = {"": ("All", everyone), "missing": ("Something is missing", [team for team in everyone if team.missing]), "complete": ("Complete", complete)}
    if show not in lists:
        show = ""
    return render(request, "teams/ideas.html", {
        "event": event, "can": Rights(request.user, event), "teams": lists[show][1], "total": len(everyone), "complete": len(complete), "show": show,
        "lists": [(key, words, len(some)) for key, (words, some) in lists.items() if key in ("", show) or 0 < len(some) < len(everyone)],
        "until": work.until, "rules": rules_of(event), "work": work,
    })
