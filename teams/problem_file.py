"""The problem statements of an event and its categories as one file, because they belong together: each category holds its problem statements.
Whoever downloads the file gets what is here now, writes something else into it, and brings it back.

What stands in such a file, which is JSON (HOW says it in the file itself):

    categories                  [{name, problem_statements}]
        problem_statements      [{title, details, most_teams}]
    problem_statements          those that are in no category

The same things under other names are read too, and so is one long list in which every problem statement says its category. A problem that is here
already is known by its title. What a file leaves out stays as it is, unless whoever brings it in wants to have only what is in the file.
"""

import json
import re
from dataclasses import dataclass, field

from django.db import transaction
from django.utils.text import capfirst, get_text_list

from events.models import Event
from events.ordering import number
from ops.json_files import Reader, by_name, has, read
from ops.json_files import plain as as_a_name
from ops.words import counted
from spreadsheets.reading import plain

from .ideas import ask_for
from .models import Problem, own_number, title_and_more
from .selectors import category_names, problems_of, rules_of, sorted_into

# The parts of a file, and of what is in it: {our name: other names that say the same}.
FILE = {
    "categories": ("category", "themes", "domains", "tracks", "sectors"),
    "problem_statements": ("problems", "statements", "problem_statement", "ps", "items", "data"),
}
CATEGORY = {
    "name": ("category", "category_name", "theme", "domain", "track", "sector", "title"),
    "problem_statements": FILE["problem_statements"],
}
PROBLEM = {
    "title": ("problem_title", "problem_statement_title", "ps_title", "name", "problem", "problem_statement", "statement", "question", "text"),
    "details": ("description", "about", "more", "explanation", "problem_statement", "problem", "statement", "text"),
    "most_teams": ("max_teams", "maximum_teams", "team_limit", "teams", "limit"),
    "category": ("category_name", "theme", "domain", "track", "sector"),
    "number": ("id", "code", "no", "ps_id", "ps_no", "ps_number", "ps_code", "problem_id", "problem_statement_id", "s_no", "sno", "sl_no"),
}
LONGEST = {name: Problem._meta.get_field(name).max_length for name in ("title", "category")}
MOST_CATEGORIES, MOST_PROBLEMS, MOST_WORDS = 60, 500, 10_000
NEW = {"title": "", "details": "", "category": "", "most_teams": None}  # what a problem has as long as nothing else is said

HOW = {
    "first": "Change the texts between the quotes, and leave the names before the colons as they are. When you bring the file in, you see what it "
             "changes before anything happens.",
    "categories": "Each category has a part of its own between { and }, with its problem statements in it. A team that picks one of them is in this "
                  "category. Without categories, write only the list of problem_statements.",
    "title": "The problem statement in one line. If it has a number of its own, such as PS-07, the title begins with it.",
    "details": "What the teams need to know to start. It can be long.",
    "most_teams": "How many teams can pick it. null means as many as like.",
    "several": "For one more, copy a whole part from { to }, with a comma between the two. A part without a title and details is left out.",
}

COUNTS = re.compile(r"\W*\d{0,3}\W*")  # a number that only says how far down the list it stands
MARK_SHEETS = {"rounds": ("mark_sheets", "questions", "criteria")}  # what a file of judging.rubric_file begins with

# What the sample holds as long as an event has nothing of its own.
EXAMPLE = {
    "Health": [("Find a clinic that is open now", "People walk from one closed clinic to the next. Show them which one is open, how far it is and "
                                                  "how long the queue is."),
               ("Remind older people of their medicine", "Many live alone and forget it. It has to work without a smartphone.")],
    "Farming": [("Tell a sick crop by a photo", "A farmer takes a photo of a leaf, and learns what is wrong and what helps.")],
}


# --- What is here now ------------------------------------------------------------------------------------------------


def _in_a_file(title="", details="", most_teams=None) -> dict:
    return {"title": title, "details": details, "most_teams": most_teams}


def for_download(event) -> dict:
    """The categories and problem statements of this event, or an example while it has none. A category without any has a part to fill in."""
    here, names = problems_of(event), category_names(event)
    if not here and not names:
        parts = {name: [_in_a_file(*one) for one in some] for name, some in EXAMPLE.items()}
    else:
        parts = {name: [_in_a_file()] for name in names} | {
            name: [_in_a_file(problem.title, problem.details, problem.most_teams) for problem in some] for name, some in sorted_into(event, here).items()}
    in_none = parts.pop("", [])
    file = {"categories": [{"name": name, "problem_statements": some} for name, some in parts.items()]} if parts else {}
    return {"how_to_fill_this_in": HOW, **file, **({"problem_statements": in_none} if in_none or not parts else {})}


def as_text(what) -> str:
    """The way it stands in a file."""
    return json.dumps(what, indent=2, ensure_ascii=False) + "\n"


# --- For an AI ----------------------------------------------------------------------------------------------------------

FOR_AN_AI = """I have problem statements for an event, and a website that reads them as JSON. Write them as one JSON file that the website can read.

It has to look like this example, with exactly these names before the colons:

{example}
How to do it:
- Each category holds its own problem statements. {categories}
- title is the problem statement in one line, with {most} characters at most. If it has a number of its own, such as PS-07, begin with it.
- details is everything else that my list says about it. Don't make it shorter.
- most_teams is how many teams can pick it. Where I don't say it, write null.
- Leave out no problem statement, and don't make any up.
- Give me only the JSON, and nothing before or after it.
{wrong}
These are my problem statements:
"""


def words_for_an_ai(event, wrong=()) -> str:
    """What somebody tells an AI that writes such a file for them. wrong: what this website said about the last one."""
    names = category_names(event)
    example = {"categories": [{"name": name, "problem_statements": [_in_a_file(*some[0])]} for name, some in EXAMPLE.items()]}
    return FOR_AN_AI.format(
        example=as_text(example), most=LONGEST["title"],
        categories=f"My event has these categories: {get_text_list(names, 'and')}. Use these names." if names else
        "Where my list has no categories, sort the problem statements into a few that fit, and tell me which.",
        wrong="".join(["\nThe website said this about the last file. Put it right:\n", *(f"- {why}\n" for why in wrong)]) if wrong else "")


# --- What stands in a file ----------------------------------------------------------------------------------------------


def parse(text: str) -> dict:
    """What stands in this file, checked: {"categories": [names], "problems": [{title, category, and of the other parts those that it has}]}.
    A FileError says everything that is wrong."""
    data, reader = _with_our_names(read(text)), Reader()
    given, names, problems = reader.parts(data, FILE, ""), {}, []

    def category_called(name) -> str:
        return names.setdefault(plain(name), name) if plain(name) else ""

    rows = reader.rows(by_name(given.get("categories"), CATEGORY, "name", "problem_statements"), "categories", MOST_CATEGORIES)
    for n, row in enumerate(rows, start=1):
        row = {"name": row} if isinstance(row, str) else row
        theirs = reader.parts(row, CATEGORY, f"categories, number {n}")
        name = category_called(reader.text(theirs.get("name"), f"categories, number {n}, name", LONGEST["category"]))
        problems += _problems(reader, theirs.get("problem_statements"), name or f"categories, number {n}", name)
    problems += _problems(reader, given.get("problem_statements"), "problem_statements", "")
    for problem in problems:
        problem["category"] = category_called(problem["category"])
    if len(problems) > MOST_PROBLEMS:
        reader.wrong("", f"there are {len(problems)} problem statements in it, and {MOST_PROBLEMS} is the most.")
    reader.twice([problem["title"] for problem in problems], "problem_statements", "two of them")
    if not problems and not names and not reader.problems:
        reader.wrong("", 'there are no "categories" and no "problem_statements" in it. Download the sample to see how such a file looks.')
    reader.raise_if_wrong()
    return {"categories": list(names.values()), "problems": problems, "left_out": reader.left_out}


def _with_our_names(data) -> dict:
    """A file that is only a list, only one problem statement, or that begins with the names of the categories, in the shape of the sample."""
    if isinstance(data, list):
        return {"categories" if any(map(_is_category, data)) else "problem_statements": data}
    lists = {name: value for name, value in data.items() if isinstance(value, (list, dict))}
    if not lists:
        return {"problem_statements": [data]}
    if any(has(data, FILE, part) for part in FILE):
        return data
    return {} if has(data, MARK_SHEETS, "rounds") else {"categories": by_name(lists, CATEGORY, "name", "problem_statements")}


def _is_category(row) -> bool:
    """Whether there are problem statements in this part of a file, or whether it is one itself."""
    return has(row, CATEGORY, "problem_statements") and isinstance(Reader().parts(row, CATEGORY, "")["problem_statements"], (list, dict))


def _problems(reader, value, where: str, category: str) -> list[dict]:
    """The problem statements of one list. category: the one that holds them, or "" where each of them says it."""
    rows = reader.rows(by_name(value, PROBLEM, "title", "details"), where, MOST_PROBLEMS)
    found = [_problem(reader, row, f"{where}, problem statement {n}") for n, row in enumerate(rows, start=1) if not _is_empty(row)]
    return [problem | {"category": category or problem["category"]} for problem in found]


def _is_empty(row) -> bool:
    """A part of the sample that nobody has filled in."""
    return isinstance(row, dict) and not any(isinstance(value, (list, dict)) or str(value or "").strip() for value in row.values())


def _problem(reader, row, where: str) -> dict:
    more = {}
    given = {"title": row} if isinstance(row, str) else reader.parts(row, PROBLEM, where, rest=more)
    title = reader.text(given.get("title"), f"{where}, title")
    if not title and isinstance(row, (str, dict)):
        reader.wrong(where, 'there is no title in it. It stands after "title".')
    its_number = reader.text(given.get("number"), f"{where}, number", 40)
    if not own_number(title) and not COUNTS.fullmatch(its_number):
        title = f"{its_number} {title}"
    title, whole = title_and_more(title)
    words = [whole, _words(reader, given.get("details"), f"{where}, details")]
    for name, value in more.items():  # what else is known about it, such as "difficulty" or "expected_result"
        if said := _said(value):
            words.append(f"{capfirst(as_a_name(name).replace('_', ' '))}: {said}")
        elif value:
            reader.unknown.append(name)
    details = "\n".join(filter(None, words))
    if len(details) > MOST_WORDS:
        reader.wrong(f"{where}, details", f"it is longer than {MOST_WORDS} characters.")
    problem = {"title": title, "category": reader.text(given.get("category"), f"{where}, category", LONGEST["category"])}
    if details or "details" in given:
        problem["details"] = details
    if "most_teams" in given:
        most = reader.number(given["most_teams"], f"{where}, most_teams", 1, 1000, places=0)
        problem["most_teams"] = None if most is None else int(most)
    return problem


def _words(reader, value, where: str) -> str:
    """A text, or several texts as one with a line for each."""
    return "\n".join(reader.texts(value, where)) if isinstance(value, list) else reader.text(value, where, one_line=False)


def _said(value) -> str:
    """The same for something that needn't be in a file, or "" where it is neither."""
    several = value if isinstance(value, list) else [value]
    if any(isinstance(each, bool) or not isinstance(each, (str, int, float)) for each in several):
        return ""
    return ", ".join(str(each).strip() for each in several)


# --- What it does here -----------------------------------------------------------------------------------------------------


@dataclass
class Line:
    """A problem of the file, and the one here that has the same title."""

    problem: Problem | None  # None: it is a new one
    then: dict  # what stands there afterwards
    changes: bool = field(init=False)  # whether something else stands there now

    def __post_init__(self):
        self.changes = self.problem is None or any(getattr(self.problem, part) != value for part, value in self.then.items())


@dataclass
class Plan:
    parts: dict[str, list[Line]]  # by category, and under "" those that are in none
    categories: list[str]  # all of them afterwards
    new_categories: list[str]
    others: list[Problem] = field(default_factory=list)  # they are here and not in the file, and no team has picked them
    unused: list[str] = field(default_factory=list)  # and the categories that nothing is in then, and no team either
    warnings: list[str] = field(default_factory=list)
    says_yes: bool = False  # the event has something with this file that it didn't have before

    @property
    def lines(self) -> list[Line]:
        return [line for some in self.parts.values() for line in some]

    @property
    def new(self) -> int:
        return sum(line.problem is None for line in self.lines)

    @property
    def changed(self) -> int:
        return sum(line.problem is not None and line.changes for line in self.lines)

    @property
    def changes(self) -> bool:
        return bool(self.new or self.changed or self.new_categories or self.says_yes)


def plan(event, spec: dict) -> Plan:
    """What this file would do here, before it does."""
    rules, in_file = rules_of(event), {plain(name): name for name in spec["categories"]}
    names, titles = {plain(name): name for name in rules.categories}, {_same(problem.title): problem for problem in problems_of(event)}
    found = Plan(parts={name: [] for name in spec["categories"]}, new_categories=[name for key, name in in_file.items() if key not in names],
                 categories=[*in_file.values(), *(name for key, name in names.items() if key not in in_file)])
    for row in spec["problems"]:
        problem = titles.pop(_same(row["title"]), None)
        then = (_now(problem) if problem else NEW) | {part: value for part, value in row.items() if part != "category" or value}
        found.parts.setdefault((names | in_file).get(plain(then["category"]), ""), []).append(Line(problem, then))
    stay = [problem for problem in titles.values() if problem.picked or not spec["problems"]]
    found.others = [problem for problem in titles.values() if problem not in stay]
    if spec["categories"]:
        in_use = [*event.teams.values_list("category", flat=True), *(line.then["category"] for line in found.lines), *(each.category for each in stay)]
        found.unused = [name for key, name in names.items() if key not in {*in_file, *map(plain, in_use)}]
    if spec["left_out"]:
        found.warnings.append(spec["left_out"])
    if spec["problems"] and stay:
        found.warnings.append(f"{counted(len(stay), 'problem statement is', 'problem statements are')} not in the file, and "
                              f"{'stays, because a team has picked it' if len(stay) == 1 else 'stay, because teams have picked them'}.")
    said_no = {"Each team picks a problem statement": spec["problems"] and not event.has("problems"),
               "Each team is in a category": spec["categories"] and not rules.by_category}
    found.warnings += [f"{says} from then on. You can switch it off again under How teams work here." for says, now in said_no.items() if now]
    found.says_yes = any(said_no.values())
    return found


def _same(title) -> str:
    return " ".join(title.split()).lower()


def _now(problem) -> dict:
    return {part: getattr(problem, part) for part in NEW}


@transaction.atomic
def bring_in(event, spec: dict, *, only_these: bool = False) -> Plan:
    """Put what stands in the file on the list. only_these: whatever isn't in the file goes, unless a team has picked it or is in it."""
    Event.objects.select_for_update(no_key=True).get(pk=event.pk)
    found, any_picked = plan(event, spec), event.teams.exclude(problem=None).exists()
    if only_these:
        Problem.objects.filter(pk__in=[problem.pk for problem in found.others]).delete()
    rows = [_saved(event, line) for line in found.lines]
    others = event.problems.exclude(pk__in=[row.pk for row in rows])
    if any_picked:  # everybody knows the numbers by now, so only new ones come to the end
        number(sorted([*rows, *others], key=lambda row: (row.position == 0, row.position)))
    else:
        number([*rows, *others])
    ask_for(event, problems=bool(spec["problems"]) or event.has("problems"), by_category=bool(spec["categories"]) or rules_of(event).by_category,
            categories=[name for name in found.categories if not only_these or name not in found.unused])
    return found


def _saved(event, line) -> Problem:
    problem = line.problem or Problem(event=event, position=0)
    if line.changes:
        for part, value in line.then.items():
            setattr(problem, part, value)
        problem.save()
    return problem
