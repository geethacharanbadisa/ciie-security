"""What somebody, or an AI for them, wrote down for this website as JSON: the mark sheets of an event, or its problem statements.

Few people have written such a file before. So a little more is read than JSON allows: what an AI puts around it, a comma too many, and names that
are spelled in another way. What can't be read is told in plain words, and all of it at once.
"""

import codecs
import json
import re
from collections import Counter
from decimal import Decimal

from django.utils.text import capfirst, get_text_list

BIGGEST = 1024 * 1024  # bytes
NOT_READ = "how_to"  # a part whose name begins like this is for whoever fills the file in

FENCED = re.compile(r"```\w*[ \t]*\n(.*?)\n[ \t]*```", re.S)
# What stands between quotes stays. Of the rest, a remark goes, and a comma before a closing bracket.
TOO_MUCH = re.compile(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/|,(?=\s*[\]}])', re.S)
CURLY = str.maketrans("“”„‟", '""""')
NUMBER = re.compile(r"\s*(-?\d{1,9}(?:\.\d{1,9})?)\s*(?:%|per ?cent|percent|marks?|points?)?\s*", re.I)
WHY = {  # how json.JSONDecodeError begins: what that means
    "Expecting ',' delimiter": "a comma is missing there, or a text has quotes inside it",
    "Expecting property name": "a name has to stand between quotes there, and a comma after it all is too many",
    "Expecting ':' delimiter": "a colon is missing there",
    "Expecting value": "a text has to stand between quotes there, or something is missing",
    "Unterminated string": "a quote opens there and never closes",
    "Invalid \\": "a \\ has to be written twice there",
    "Extra data": "the file is over there already, and something comes after it",
}


class FileError(Exception):
    """This can't come in; .problems says every reason in plain words."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__(" ".join(self.problems))


# --- From the page to Python ---------------------------------------------------------------------------------------


def given(request) -> str:
    """What somebody pasted into the box "text", or else what stands in the file that they chose."""
    if text := request.POST.get("text", "").strip():
        if len(text) > BIGGEST:
            raise FileError(["That is over 1 MB, which is far more than such a file needs."])
        return text
    file = request.FILES.get("file")
    if file is None:
        raise FileError(["Choose the file first, or paste what stands in it."])
    if file.size > BIGGEST:
        raise FileError(["That file is over 1 MB, which is far more than such a file needs."])
    return _as_text(file.read())


def _as_text(raw: bytes) -> str:
    if raw.startswith((b"PK", b"%PDF", b"\xd0\xcf\x11\xe0")):
        raise FileError(["That is an Excel, Word or PDF file. Give it to an AI with the words on this page, and bring in what it writes."])
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):  # an old Notepad
        return raw.decode("utf-16", errors="replace")
    if b"\0" in raw:
        raise FileError(["That file has no text in it."])
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def read(text: str) -> dict | list:
    """What stands in the file. A mistake that many make is put right on the way."""
    alone = _alone(text.lstrip("\ufeff"))
    if not alone.strip():
        raise FileError(["There is nothing in it."])
    farthest = None
    for tried in (alone, _tidy(alone), _tidy(alone.translate(CURLY))):
        try:
            data = json.loads(tried, strict=False, object_pairs_hook=_once_each, parse_constant=lambda name: None)
        except json.JSONDecodeError as why:
            if farthest is None or why.pos > farthest.pos:
                farthest = why
        except (ValueError, RecursionError):  # a number with thousands of digits, or thousands of brackets in one another
            raise FileError(["This can't be read."]) from None
        else:
            if isinstance(data, (dict, list)):
                return data
            raise FileError(["This isn't the right kind of file: it has to begin with { or [."])
    raise FileError([_in_words(farthest)])


def _alone(text: str) -> str:
    """The same text with blanks in the place of what an AI wrote before and after the file, so that every line keeps its number."""
    def blank(part):
        return re.sub(r"[^\n]", " ", part)

    if fenced := FENCED.search(text):
        first, end = fenced.span(1)
    else:
        first = min((place for place in (text.find("{"), text.find("[")) if place >= 0), default=0)
        end = max(text.rfind("}"), text.rfind("]")) + 1 or len(text)
    return blank(text[:first]) + text[first:end] + blank(text[end:])


def _tidy(text: str) -> str:
    for _ in range(2):  # a comma before a remark is only one before a bracket once the remark is gone
        text = TOO_MUCH.sub(lambda found: found[1] or "\n" * found[0].count("\n"), text)
    return text


def _once_each(pairs) -> dict:
    """A part of the file as a dict, which would quietly keep only the last one of two with the same name."""
    twice = [name for name, many in Counter(name for name, _ in pairs).items() if many > 1]
    if twice:
        raise FileError([f'"{name}" stands twice in the same part of the file. Write it once.' for name in twice])
    return dict(pairs)


def _in_words(why: json.JSONDecodeError) -> str:
    if why.pos >= len(why.doc.rstrip()):
        return "The file stops before its end. If an AI wrote it, ask it for all of it again."
    line = why.doc.split("\n")[why.lineno - 1].strip()
    reason = next((words for begins, words in WHY.items() if why.msg.startswith(begins)), "something is wrong there")
    return f"This can't be read. Look at line {why.lineno}: {reason}. The line is: {line[:80]}{'…' if len(line) > 80 else ''}"


# --- What stands in it -----------------------------------------------------------------------------------------------


def plain(name: str) -> str:
    """The name of a part without its spelling: "What it means", "what-it-means" and "whatItMeans" are all what_it_means."""
    return re.sub(r"[^a-z0-9]+", "_", re.sub(r"(?<=[a-z])(?=[A-Z])", "_", str(name)).lower()).strip("_")


def has(row, words: dict, ours: str) -> bool:
    """Whether this part of the file has something with this name, or with another one that it may have."""
    return isinstance(row, dict) and not {ours, *words[ours]}.isdisjoint(map(plain, row))


def by_name(value, words: dict, name: str, holds: str):
    """Some write a list with a name before each of its parts: {"Health": [...]} becomes [{name: "Health", holds: [...]}] here. words: what
    such a part can have, so that a part itself isn't taken for a list."""
    def is_a_part(something) -> bool:
        return isinstance(something, dict) and any(has(something, words, ours) for ours in words)

    if not isinstance(value, dict) or is_a_part(value):
        return value
    return [{name: key, **(inside if is_a_part(inside) else {holds: inside})} for key, inside in value.items() if not plain(key).startswith(NOT_READ)]


class Reader:
    """Takes apart what stands in a file. It notes down everything that is wrong, so that somebody can put all of it right at once, and
    which names nobody knows here. `where` is a place in the file in words, such as "Round 1, question 2"."""

    def __init__(self):
        self.problems: list[str] = []
        self.unknown: list[str] = []

    def wrong(self, where: str, what: str) -> None:
        self.problems.append(f"{where}: {what}" if where else capfirst(what))

    def parts(self, row, words: dict, where: str, rest: dict | None = None) -> dict:
        """What this part of the file has, by our own names. words: {our name: the other names that it may have}. What isn't there is left
        out, and what is there but empty is None. rest: here goes what has a name that nobody knows, for whoever can use it all the same."""
        if not isinstance(row, dict):
            self.wrong(where, 'it should be a part of its own between { and }, with a name before each colon.')
            return {}
        there, found = {plain(name): (name, value) for name, value in row.items()}, {}
        for ours, others in words.items():
            name = next((name for name in (ours, *others) if name in there), None)
            if name is not None:
                value = there.pop(name)[1]
                found[ours] = None if value in ("", [], {}) else value
        others = {name: value for spelled, (name, value) in there.items() if not spelled.startswith(NOT_READ)}
        if rest is None:
            self.unknown += [name for name in others if name not in self.unknown]
        else:
            rest.update(others)
        return found

    def rows(self, value, where: str, most: int) -> list:
        """A list, also where somebody left out the brackets because there is only one."""
        rows = [] if value is None else value if isinstance(value, list) else [value]
        if len(rows) > most:
            self.wrong(where, f"there are {len(rows)}, and {most} is the most.")
        return rows[:most]

    def text(self, value, where: str, most: int | None = None, *, one_line=True) -> str:
        if value is None:
            return ""
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            self.wrong(where, "it should be a text between quotes.")
            return ""
        text = " ".join(str(value).split()) if one_line else str(value).strip()
        if most and len(text) > most:
            self.wrong(where, f"it is longer than {most} characters.")
        return text

    def texts(self, value, where: str, most: int | None = None) -> list[str]:
        """Several texts: a list of them, or one text with a line for each."""
        given = value.splitlines() if isinstance(value, str) else [] if value is None else value
        if not isinstance(given, list):
            self.wrong(where, 'it should be a list of texts, like ["One", "Two"].')
            return []
        return [text for each in given if (text := self.text(each, where, most))]

    def number(self, value, where: str, least, most, *, places=2) -> Decimal | None:
        """A number between these two, also when somebody wrote "10 marks" or "25%"."""
        if value is None:
            return None
        found = None if isinstance(value, bool) else NUMBER.fullmatch(str(value))
        number = Decimal(found[1]) if found else None
        if number is None or not least <= number <= most:
            self.wrong(where, f"it should be a number from {least} to {most}.")
            return None
        if number != round(number, places):
            self.wrong(where, f"it should be a number with at most {places} decimals." if places else "it should be a whole number.")
            return None
        return number

    def yes_or_no(self, value, where: str) -> bool:
        said = {"yes": True, "true": True, "no": False, "false": False, "none": False}.get(str(value).strip().lower())
        if said is None:
            self.wrong(where, "it should be true or false.")
        return bool(said)

    def twice(self, names, where: str, what: str) -> None:
        """Two of these can't have the same name."""
        for name, many in Counter(name.lower() for name in names if name).items():
            if many > 1:
                self.wrong(where, f'{what} have the name "{name}".')

    def raise_if_wrong(self) -> None:
        if self.problems:
            raise FileError(dict.fromkeys(self.problems))

    @property
    def left_out(self) -> str:
        """What the page says about names that nobody knows here."""
        if not self.unknown:
            return ""
        some = [f'"{name}"' for name in self.unknown[:8]] + (["more"] if len(self.unknown) > 8 else [])
        return f"The website doesn't know {get_text_list(some, 'and')}, so what stands there is left out."
