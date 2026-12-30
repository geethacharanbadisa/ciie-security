"""What the teams of an event work on: the problems that the organisers put on a list, the one that each team picks, and the idea
that it sends in. Every change to them comes here, whether an organiser makes it, somebody in a team, or an Excel sheet.

Everybody in a team may pick for it and send in its idea, not only its leader: until the last moment (selectors.last_moment)
they can change both as often as they like. The organisers can always change them.

Where an event has categories, a problem can be in one, and then every team that picks it is in that category too.
"""

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from events.ordering import last, move, number
from events.services import set_blocks
from ops.moments import in_words
from spreadsheets.reading import plain

from .models import LINKS, Problem, Team, shorter
from .selectors import category_by, ideas_closed, known_category, membership_of, problems_are_out, problems_meant, rules_of, sorted_into, work_of
from .services import TeamError, set_rules

LONGEST = {name: Team._meta.get_field(name).max_length for name in ("project_title", "category", *LINKS)}
SHOWN = 60  # as much of a cell as a message repeats
MORE_LINK = "link:"  # in front of the name of a link that only this event asks for, where a row of a sheet has it


# --- What the teams of an event are asked for ---------------------------------------------------


@transaction.atomic
def ask_for(event, *, problems: bool, **rules) -> None:
    """Whether the teams pick a problem, and any of the values of TeamRules. The list of problems stays when they don't, and shows again
    once they do."""
    if problems != event.has("problems"):
        names = {*event.blocks, "problems"} if problems else {*event.blocks} - {"problems"}
        event.blocks = set_blocks(event, names, kind=event.kind, kl_only=event.kl_only).blocks
    set_rules(event, **rules)
    follow_problems(event)


def follow_problems(event) -> None:
    """Every team is in the category of the problem that it picked."""
    for team in event.teams.exclude(problem=None).select_related("problem"):
        if category := category_by(event, team.problem):
            _put_into(team, category)


# --- The list of problems -----------------------------------------------------------------------


@transaction.atomic
def save_problem(problem) -> Problem:
    """A new one goes to the end of the list."""
    if not problem.pk:
        problem.position = last(problem.event.problems.all()) + 1
    problem.save()
    follow_problems(problem.event)
    return problem


@transaction.atomic
def add_problems(event, problems, category="") -> int:
    """Put several at the end of the list, each a (title, more words), and all of them in this category. One that is on it already is left
    out. Returns how many are new."""
    here = list(event.problems.all())
    titles, position = {problem.title.lower() for problem in here}, last(here)
    for title, details in problems:
        if title.lower() not in titles:
            titles.add(title.lower())
            position += 1
            Problem.objects.create(event=event, position=position, title=title, details=details, category=category)
    return len(titles) - len(here)


@transaction.atomic
def move_problem(problem, *, up: bool) -> None:
    """Up or down in its category."""
    everything = problem.event.problems.all()
    [together] = [some for some in sorted_into(problem.event, everything).values() if problem in some]
    move(problem, everything, up=up, among=together)


@transaction.atomic
def delete_problem(problem) -> None:
    """The teams that picked it have none then, and can pick another one."""
    problem.delete()
    number(problem.event.problems.all())


# --- What a team does ---------------------------------------------------------------------------


def _own_team(place) -> Team:
    """The team of someone who takes part, while it can still change what it works on."""
    if closed := ideas_closed(place.event):
        raise TeamError(closed)
    member = membership_of(place)
    if member is None:
        raise TeamError("You're not in a team yet.")
    return member.team


@transaction.atomic
def pick(place, problem) -> Team:
    """Somebody picks this problem for their team, instead of the one it had."""
    team = _own_team(place)
    if not problems_are_out(place.event):
        raise TeamError("The problem statements aren't out yet.")
    problem = Problem.objects.select_for_update().get(pk=problem.pk)  # one team after another, so that no more get it than can
    if team.problem_id == problem.pk:
        return team
    if problem.most_teams is not None and problem.teams.count() >= problem.most_teams:
        raise TeamError(f"Another team was faster: “{problem.title}” is full now. Pick another one.")
    picked = {"problem": problem, "category": category_by(place.event, problem) or team.category}
    if team.has_idea:  # the page of the team says who changed something last
        picked |= {"idea_by": place.person, "idea_at": timezone.now()}
    for name, value in picked.items():
        setattr(team, name, value)
    team.save(update_fields=[*picked])
    return team


@transaction.atomic
def send_idea(place, *, title, words, links, more_links=None, category=None) -> Team:
    """Somebody sends in the idea of their team, or changes it. links: {a field of teams.models.LINKS: the web address}, and more_links:
    {the name of one that this event asks for: the web address}. category: None where nobody is asked for one."""
    if (begins := work_of(place.event).ideas_from):
        raise TeamError(f"You can send this in from {in_words(begins)}.")
    team = _own_team(place)
    if category is not None:
        sort_into([team], category)
    return _change_idea(team, place.person, title=title, words=words, links=links, more_links=more_links)


def sort_into(teams, category) -> list[Team]:
    """These teams belong to this category now, or to none when it is empty. Returned are those that stay where they are, because the
    problem that they picked is in another one."""
    stay = []
    for team in teams:
        theirs = category_by(team.event, team.problem)
        if theirs and theirs != category:
            stay.append(team)
        _put_into(team, theirs or category)
    return stay


def _put_into(team, category) -> None:
    if team.category != category:
        team.category = category
        team.save(update_fields=["category"])


@transaction.atomic
def change_work(team, by, *, problem, category, **idea) -> Team:
    """An organiser writes down what a team works on. Its problem may be one that is full."""
    category = category_by(team.event, problem) or known_category(team.event, category) or category
    if (team.problem, team.category) != (problem, category):
        team.problem, team.category = problem, category
        team.save(update_fields=["problem", "category"])
    return _change_idea(team, by, **idea)


def _change_idea(team, by, *, title, words, links, more_links=None) -> Team:
    """Save what a team wants to do, and who said so when. A link that isn't among these stays as it is."""
    theirs = {**dict(team.more_links), **(more_links or {})}
    in_order = [name for name in dict.fromkeys([*rules_of(team.event).more_links, *theirs]) if theirs.get(name)]
    idea = {"project_title": title, "project_description": words, **links, "more_links": [[name, theirs[name]] for name in in_order]}
    if any(getattr(team, name) != value for name, value in idea.items()):
        for name, value in {**idea, "idea_by": by, "idea_at": timezone.now()}.items():
            setattr(team, name, value)
        team.save(update_fields=[*idea, "idea_by", "idea_at"])
    return team


# --- From an Excel sheet ------------------------------------------------------------------------


@transaction.atomic
def fill_in_work(team, by, *, problem=None, category="", title="", words="", links=None, more_links=None) -> Team:
    """What a sheet says about the work of a team (read_work). What is empty there stays as it is."""
    return change_work(team, by, problem=problem or team.problem, category=category or team.category, title=title or team.project_title,
                       words=words or team.project_description, links=links or {}, more_links=more_links)


def read_work(problems, row) -> tuple[dict, list[str]]:
    """(what a row says about the work of its team, as fill_in_work takes it, [what is left out of it, and why]).

    problems: the list of the event. row: {the name of a column: what is in it}, not always with all of them.
    """
    title, category, picked = (_cell(row, name) for name in ("project_title", "category", "problem"))
    meant = problems_meant(problems, picked, category)
    given = {name: link for name in (*LINKS, *(name for name in row if name.startswith(MORE_LINK))) if (link := _cell(row, name))}
    links = {name: address for name, link in given.items() if (address := _address(link))}
    work = {
        "problem": meant[0] if len(meant) == 1 else None, "words": str(row.get("project_description") or "").strip(),
        "links": {name: address for name, address in links.items() if name in LINKS},
        "more_links": {name.removeprefix(MORE_LINK): address for name, address in links.items() if name not in LINKS},
        "title": shorter(title, LONGEST["project_title"]), "category": shorter(category, LONGEST["category"]),
    }
    if work["title"] != title:
        work["words"] = work["words"] or title  # the whole of it, where there is room for it
    theirs = category_by(work["problem"].event, work["problem"]) if work["problem"] else ""
    left_out = {
        f"\"{shorter(picked, SHOWN)}\" is left out, because it isn't on the list of problem statements.": picked and not meant,
        f"\"{shorter(picked, SHOWN)}\" is left out, because {len(meant)} problem statements have this title. Write the number of the right one.":
            len(meant) > 1,
        **{f"\"{shorter(link, SHOWN)}\" is left out, because it isn't a web address.": name not in links for name, link in given.items()},
        f"the end of \"{shorter(title, SHOWN)}\" is left out: a title has {LONGEST['project_title']} characters at most.":
            title not in (work["title"], work["words"]),
        f"the end of \"{shorter(category, SHOWN)}\" is left out: a category has {LONGEST['category']} characters at most.": category != work["category"],
        f"the category \"{shorter(category, SHOWN)}\" is left out, because their problem statement is in {theirs}.":
            theirs and category and plain(category) != plain(theirs),
    }
    return work, [why for why, is_so in left_out.items() if is_so]


def _cell(row, name) -> str:
    return " ".join(str(row.get(name) or "").split())


def _address(text) -> str:
    """The address of a page, or "" where the text is none: "slides.pptx" is only the name of a file."""
    try:
        return forms.URLField(max_length=LONGEST["link"], assume_scheme="https").clean(text) if "/" in text else ""
    except ValidationError:
        return ""
