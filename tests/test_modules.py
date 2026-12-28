"""The modules of the website stand in an order, and each one uses only those before it. So a change in one module can't break
another one that nobody thought of. Only pages and commands may use them all, because they put things together. What a module
keeps, it writes itself: a page asks its services for it."""

import ast
import re

from tests.source import source_files

ORDER = [
    "ops", "mailer", "people", "spreadsheets", "details", "access", "events", "results", "registrations", "teams", "judging",
    "attendance", "checkin", "times", "programme", "helpdesk", "certificates", "feedback", "notices", "reports", "uploads", "home", "hackathon",
    "sqlconsole", "admins",
]
# What a module takes from a later one all the same, and why. This list only gets shorter.
EXCEPTIONS = {
    ("access", "events.models"),  # a job is always a job at an event
    ("registrations", "teams.selectors"), ("registrations", "teams.services"),  # who gives their place back leaves their team too
}


def imports(code: str) -> list[tuple[str, bool]]:
    """Every import in this code: what it takes, and whether it stands inside a function."""
    tree = ast.parse(code)
    inside = {node for function in ast.walk(tree) if isinstance(function, ast.FunctionDef) for node in ast.walk(function)}
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(name.name, node in inside) for name in node.names]
        elif isinstance(node, ast.ImportFrom):
            place = "." * node.level + (node.module or "")
            # "from teams import services" takes teams.services, "from teams.services import leave" does too.
            found += [(f"{place}.{name.name}" if place in ORDER else place, node in inside) for name in node.names]
    return found


WRITES = {"save", "delete", "create", "get_or_create", "update_or_create", "bulk_create", "bulk_update"}


def writes(code: str) -> list[str]:
    """Every place in this code that changes the database by itself. A form may be asked to save what it holds."""
    found = []
    for node in ast.walk(ast.parse(code)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        of, does = node.func.value, node.func.attr
        asks = isinstance(of, ast.Name) and of.id in ("form", "services")
        if does in WRITES and not asks or does == "update" and isinstance(of, ast.Call):  # a query, and not a dict
            found.append(ast.unparse(node.func))
    return found


def puts_together(path: str) -> bool:
    return path.endswith("views.py") or "/management/" in path


def test_every_module_has_its_place_in_the_order():
    assert {path.partition("/")[0] for path in source_files()} - {"config"} == set(ORDER)


def test_a_module_uses_only_those_before_it():
    against = {}
    for path, code in source_files().items():
        module = path.partition("/")[0]
        if module == "config" or puts_together(path):
            continue
        later = ORDER[ORDER.index(module) + 1:]
        against |= {(module, taken): path for taken, _ in imports(code) if taken.partition(".")[0] in later}
    assert against.keys() - EXCEPTIONS == set(), {pair: against[pair] for pair in against.keys() - EXCEPTIONS}
    assert EXCEPTIONS <= against.keys(), "Take what nobody needs any more out of the list."


def test_no_import_of_our_own_is_hidden_inside_a_function():
    """Two modules that need each other are easy to miss when one of them imports the other in the middle of a function. Django
    asks for it in apps.py only: nothing else is ready when it starts."""
    hidden = [f"{path}: {taken}" for path, code in source_files().items() if not path.endswith("apps.py")
              for taken, inside in imports(code) if inside and (taken.startswith(".") or taken.partition(".")[0] in ORDER)]
    assert hidden == []


def test_pages_and_selectors_change_nothing_by_themselves():
    """A page says what somebody wants, and the services of a module do it: the same for every page, with the same checks."""
    by_themselves = {path: found for path, code in source_files().items()
                     if path.endswith(("views.py", "selectors.py")) and (found := writes(code))}
    assert by_themselves == {}


def test_only_one_place_writes_a_time_in_words():
    """The database keeps times by the clock of Greenwich, and whoever writes one out by hand forgets that: ops/moments.py doesn't."""
    by_hand = re.compile(r"_at\.strftime|_at:%|date_format\(timezone")
    assert [path for path, code in source_files().items() if by_hand.search(code) and path != "ops/moments.py"] == []
