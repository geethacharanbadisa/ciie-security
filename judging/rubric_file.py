"""The rounds of an event with their mark sheets as one file: the questions that the judges answer about a team, and the options that they pick
from. Whoever downloads it gets what is here now, writes something else into it, and brings it back.

What stands in such a file, which is JSON (HOW says it in the file itself):

    note_for_the_judges         a text at the top of every mark sheet
    rounds                      [{name, about, counts_percent, questions, ask_the_team, answer_in_words, to_go_on}]
        questions               [{question, what_it_means, marks, options, strong_team, weak_team, tag}]
            options             what 1, 2, 3, 4 and 5 stars stand for: five texts, or fewer that are spread over the stars
        to_go_on                {marks, question, at_least, a_judge_may_ask}
    names_for_marks             [{name, from_percent, meaning}]
    red_flags, recommendations  [text]
    own_marks_out_of            a number

What a file leaves out stays as it is here. The same things under other names are read too, and among those are the names in the files that this
website made until 2026. What a file changes here, once it is read, stands in rubric_changes.py.
"""

import json
import re
from decimal import Decimal

from django.utils.text import get_text_list

from ops.json_files import Reader, by_name, has, read
from ops.words import counted

from . import rubric
from .models import DEFAULT_BANDS, STAR_SCALE
from .ready_made import MARKS, how_often, lines_to_start_with, usual_lines, usual_rounds

# The parts of a file, and of what is in it: {our name: other names that say the same}.
FILE = {
    "note_for_the_judges": ("guidance", "note", "note_for_judges", "instructions"),
    "rounds": ("mark_sheets", "marksheets", "rubric"),
    "names_for_marks": ("bands", "grades"),
    "red_flags": ("flags",),
    "recommendations": ("recommendation",),
    "own_marks_out_of": ("self_score_out_of", "self_score"),
    "round_weights": ("weights",),  # how much each round counts, as one list
    "format": (), "version": (),
}
ROUND = {
    "name": ("round", "round_name", "title"),
    "about": ("focus", "description"),
    "counts_percent": ("counts", "weight", "weightage", "weight_percent"),
    "questions": ("criteria", "lines", "items", "parameters"),
    "ask_the_team": ("suggested_questions", "questions_for_the_team", "questions_to_ask"),
    "answer_in_words": ("comment_prompts", "comments", "written_answers"),
    "to_go_on": ("advance",),
    "total": ("total_marks", "marks", "out_of"),
}
QUESTION = {
    "question": ("name", "criterion", "criteria", "label", "title", "parameter", "text"),
    "what_it_means": ("description", "meaning", "guidance", "explanation", "details"),
    "marks": ("max", "max_marks", "maximum_marks", "out_of", "points", "max_points"),
    "options": ("choices", "answers", "levels", "scale", "stars"),
    "strong_team": ("strong", "a_strong_team"),
    "weak_team": ("weak", "a_weak_team"),
    "tag": ("code",),
}
OPTION = {"text": ("option", "means", "meaning", "label", "name", "description"), "stars": ("star", "rating", "score", "value"), "marks": ("points",)}
TO_GO_ON = {"marks": ("min_total", "at_least_marks"), "question": ("key_criterion",), "at_least": ("key_min_band",),
            "a_judge_may_ask": ("may_advance_anyway",)}
BAND = {"name": ("band", "label"), "from_percent": ("min_percent", "min", "from"), "to_percent": ("max_percent", "max", "to"),
        "meaning": ("description", "means")}

# Where the parts are kept here.
OF_A_ROUND = {"name": "name", "about": "focus", "ask_the_team": "suggested_questions", "answer_in_words": "comment_prompts"}
OF_A_LINE = {"question": "label", "what_it_means": "description", "marks": "max_marks", "options": "options", "strong_team": "strong_text",
             "weak_team": "weak_text", "tag": "tag"}
OF_ALL = {"note_for_the_judges": "guidance", "names_for_marks": "bands", "red_flags": "red_flags", "recommendations": "recommendations",
          "own_marks_out_of": "self_score_max"}

NEW_ROUND = {"name": "", "about": "", "counts_percent": None, "questions": [], "ask_the_team": "", "answer_in_words": [], "to_go_on": None}
NEW_LINE = {"what_it_means": "", "marks": MARKS, "options": [], "strong_team": "", "weak_team": "", "tag": ""}
NO_RULE = {"marks": None, "question": "", "at_least": "", "a_judge_may_ask": False}

HOW = {
    "first": "Change the texts between the quotes, and leave the names before the colons as they are. What you take out of the file stays as it is on "
             "the website. When you bring the file in, you see what it changes before anything happens.",
    "note_for_the_judges": "A text at the top of every mark sheet.",
    "rounds": "Each round has a part of its own between { and }.",
    "about": "What this round is about. It stands on its mark sheet too.",
    "counts_percent": "How much this round counts. All the rounds together are 100.",
    "questions": "What the judges look at. There can be as many as you like.",
    "what_it_means": "A line that explains the question to the judges.",
    "marks": "What the question is worth.",
    "options": "What 1, 2, 3, 4 and 5 stars stand for, and the worst comes first. A judge picks one of them: 5 stars are all the marks, 1 star is a "
               "fifth of them. With an empty list, [], the judges give stars without words.",
    "strong_team": "How a strong team does here.", "weak_team": "How a weak team does here.", "tag": "A short mark next to the question, such as Q3.",
    "ask_the_team": "What the judges can ask the teams.",
    "answer_in_words": "Questions that a judge answers by typing.",
    "to_go_on": "What a team needs to go on to the next round: marks, and if you like, at a question, at_least one of the names_for_marks. "
                "a_judge_may_ask is true or false: whether a judge can ask to let a team go on all the same.",
    "names_for_marks": "Names for good and bad marks, each from so many per cent of the marks. The last one starts at 0.",
    "red_flags": "Things to watch out for, which a judge can tick.",
    "recommendations": "What a judge can recommend in the last round. They pick one.",
    "own_marks_out_of": "The judge asks the team what marks they would give themselves, out of so many. Without a number, null, nobody asks.",
}


# --- What is here now ------------------------------------------------------------------------------------------------


def spaced(text: str) -> str:
    """With one space between two words, as a name comes out of a file."""
    return " ".join(text.split())


def in_a_file(line) -> dict:
    """A line of a mark sheet in the words of a file. One that isn't saved yet is a dict with the values of a Criterion."""
    value = {column: line.get(column) for column in OF_A_LINE.values()} if isinstance(line, dict) else vars(line)
    parts = {part: NEW_LINE.get(part, "") if value[column] is None else value[column] for part, column in OF_A_LINE.items()}
    return parts | {"question": spaced(parts["question"]), "tag": spaced(parts["tag"])}


def here(round_) -> dict:
    """What stands at this round, in the words of a file."""
    lines = list(round_.criteria.all())
    key = next((spaced(line.label) for line in lines if line.pk == round_.key_criterion_id), "")
    rule = {"marks": round_.min_total, "question": key, "at_least": round_.key_min_band if key else "", "a_judge_may_ask": round_.allow_override}
    return {"name": spaced(round_.name), "about": round_.focus, "counts_percent": None if round_.weight is None else round_.weight * 100,
            "questions": [in_a_file(line) for line in lines],
            "ask_the_team": "\n".join(line.strip() for line in round_.suggested_questions.splitlines() if line.strip()),
            "answer_in_words": round_.comment_prompts, "to_go_on": rule if rule != NO_RULE else None}


def plainly(value):
    """The same without anything that JSON doesn't know: 30 rather than Decimal("30.00")."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {name: plainly(each) for name, each in value.items()}
    return [plainly(each) for each in value] if isinstance(value, (list, tuple)) else value


def for_download(event) -> dict:
    """What the judges of this event see now. A round without questions gets the usual ones, and so does an event without rounds."""
    settings, rounds = rubric.settings_for(event), []
    for round_ in event.rounds.prefetch_related("criteria"):
        now = here(round_)
        rounds.append(now | {"questions": now["questions"] or [in_a_file(line) for line in lines_to_start_with(round_)]})
    if not rounds:
        usual = [in_a_file(line) for line in usual_lines(event)]
        rounds = [NEW_ROUND | {"name": name, "counts_percent": weight and weight * 100, "questions": usual}
                  for name, weight in usual_rounds(event, how_often(event))]
    rare = {part for part in ("strong_team", "weak_team", "tag") if not any(line[part] for each in rounds for line in each["questions"])}
    if not settings.all_rounds_count or all(each["counts_percent"] is None for each in rounds):
        rare.add("counts_percent")
    if not rubric.eliminating(event) and not any(each["to_go_on"] for each in rounds):
        rare.add("to_go_on")

    def written(each) -> dict:
        rule = each["to_go_on"] or NO_RULE
        parts = {**{part: each[part] for part in ROUND if part in each}, "ask_the_team": each["ask_the_team"].splitlines(),
                 "to_go_on": {part: value if value != "" else None for part, value in rule.items()},
                 "questions": [{part: value for part, value in line.items() if part not in rare} for line in each["questions"]]}
        return {part: value for part, value in parts.items() if part not in rare}

    names = [{"name": band["name"], "from_percent": band["min"], **({"meaning": band["meaning"]} if band.get("meaning") else {})}
             for band in rubric.bands(event)]
    parts = {"note_for_the_judges": settings.guidance, "rounds": [written(each) for each in rounds], "names_for_marks": names,
             "red_flags": settings.red_flags, "recommendations": settings.recommendations, "own_marks_out_of": settings.self_score_max}
    return plainly({"how_to_fill_this_in": {part: words for part, words in HOW.items() if part not in rare}, **parts})


def as_text(what) -> str:
    """The way it stands in a file."""
    return json.dumps(what, indent=2, ensure_ascii=False) + "\n"


# --- For an AI ----------------------------------------------------------------------------------------------------------

FOR_AN_AI = """I have questions for the judges of an event, and a website that reads them as JSON. Write them as one JSON file that the website can read.

It has to look like this example, with exactly these names before the colons:

{example}
How to do it:
- {rounds}
- marks is what a question is worth. Where I don't say it, write {marks}.
- options are what 1, 2, 3, 4 and 5 stars stand for: five short texts, and the worst comes first. Where I have no options for a question, write five that fit.
- what_it_means is one line that explains the question to the judges.
- Leave out no question, and don't add any that I didn't ask for.
- Give me only the JSON, and nothing before or after it.
{wrong}
These are my questions:
"""


def words_for_an_ai(event, wrong=()) -> str:
    """What somebody tells an AI that writes such a file for them. wrong: what this website said about the last one."""
    names = [round_.name for round_ in event.rounds.all()] or [name for name, _ in usual_rounds(event, how_often(event))]
    questions = [{part: in_a_file(line)[part] for part in ("question", "what_it_means", "marks", "options")} for line in usual_lines(event)[:2]]
    return FOR_AN_AI.format(
        example=as_text(plainly({"rounds": [{"name": names[0], "questions": questions}]})), marks=MARKS,
        rounds=f'My event has one round, with the name "{names[0]}".' if len(names) == 1 else
        f"My event has these rounds: {get_text_list(names, 'and')}. Write a part for each round that I have questions for, with its name.",
        wrong="".join(["\nThe website said this about the last file. Put it right:\n", *(f"- {why}\n" for why in wrong)]) if wrong else "")


# --- What stands in a file ----------------------------------------------------------------------------------------------


def parse(text: str) -> dict:
    """What stands in this file, checked: {"rounds": [...], and of the other parts those that it has}. A FileError says everything that is wrong."""
    data, reader = read(text), Reader()
    if isinstance(data, list):
        data = {"rounds" if any(map(_is_round, data)) else "questions": data}
    if not has(data, FILE, "rounds") and has(data, ROUND, "questions"):  # one round, or just its questions
        given = reader.parts(data, ROUND | FILE, "")
        rounds = [{part: given.pop(part) for part in ROUND if part in given}]
    else:
        given = reader.parts(data, FILE, "")
        rounds = by_name(given.pop("rounds", None), ROUND, "name", "questions")
    found = {"rounds": [_round(reader, row, f"Round {n}") for n, row in enumerate(reader.rows(rounds, "rounds", 20), start=1)]}
    reader.twice([each["name"] for each in found["rounds"]], "rounds", "two of them")
    _counts(reader, found["rounds"], given.pop("round_weights", None))
    for part, value in given.items():
        if part == "note_for_the_judges":
            found[part] = reader.text(value, part, one_line=False)
        elif part == "names_for_marks":
            found[part] = _bands(reader, value)
        elif part == "own_marks_out_of":
            number = reader.number(value, part, 1, 1000, places=0)
            found[part] = None if number is None else int(number)
        elif part in OF_ALL:
            found[part] = reader.texts(value, part, 100 if part == "recommendations" else None)
    if found == {"rounds": []}:
        reader.wrong("", 'there are no "rounds" with "questions" in it. Download the sample to see how such a file looks.')
    reader.raise_if_wrong()
    return found | {"left_out": reader.left_out}


def _is_round(row) -> bool:
    return has(row, ROUND, "questions") and isinstance(Reader().parts(row, ROUND, "")["questions"], (list, dict))


def _round(reader, row, where: str) -> dict:
    """The parts of a round that the file has. It has its name, though perhaps an empty one."""
    given, found = reader.parts(row, ROUND, where), {}
    found["name"] = name = reader.text(given.get("name"), f"{where}, name", 100)
    if name and name != where:
        where = f"{where} ({name})"
    if "about" in given:
        found["about"] = reader.text(given["about"], f"{where}, about", one_line=False)
    if "ask_the_team" in given:
        found["ask_the_team"] = "\n".join(reader.texts(given["ask_the_team"], f"{where}, ask_the_team"))
    if "answer_in_words" in given:
        found["answer_in_words"] = reader.texts(given["answer_in_words"], f"{where}, answer_in_words", 200)
    if "counts_percent" in given:
        found["counts_percent"] = reader.number(given["counts_percent"], f"{where}, counts_percent", 0, 100, places=9)
    if "questions" in given:
        rows = by_name(given["questions"], QUESTION, "question", "options")
        found["questions"] = lines = [_question(reader, each, f"{where}, question {n}")
                                      for n, each in enumerate(reader.rows(rows, f"{where}, questions", 50), start=1)]
        reader.twice([line["question"] for line in lines], where, "two questions")
        total = reader.number(given.get("total"), f"{where}, total", 0, 100000)
        if total is not None and all("marks" in line for line in lines) and total != (together := sum(line["marks"] for line in lines)):
            reader.wrong(where, f"the questions are worth {plainly(together)} marks together, but the file says {plainly(total)}.")
    if "to_go_on" in given:
        rule = reader.parts(given["to_go_on"] or {}, TO_GO_ON, f"{where}, to_go_on")
        found["to_go_on"] = {
            "marks": reader.number(rule.get("marks"), f"{where}, to_go_on, marks", 0, 100000),
            "question": reader.text(rule.get("question"), f"{where}, to_go_on, question"),
            "at_least": reader.text(rule.get("at_least"), f"{where}, to_go_on, at_least"),
            "a_judge_may_ask": reader.yes_or_no(rule.get("a_judge_may_ask"), f"{where}, to_go_on, a_judge_may_ask")}
        if bool(found["to_go_on"]["question"]) != bool(found["to_go_on"]["at_least"]):
            reader.wrong(f"{where}, to_go_on", "question and at_least only mean something together.")
        if found["to_go_on"] == NO_RULE:
            found["to_go_on"] = None
    return found


def _question(reader, row, where: str) -> dict:
    """The parts of a question that the file has."""
    given = {"question": row} if isinstance(row, str) else reader.parts(row, QUESTION, where)
    found = {"question": reader.text(given.get("question"), where, 200)}
    if found["question"]:
        where = f"{where} ({found['question'][:60]})"
    elif isinstance(row, (str, dict)):
        reader.wrong(where, 'there is no question in it. It stands after "question".')
    for part, most in {"what_it_means": 500, "strong_team": None, "weak_team": None, "tag": 60}.items():
        if part in given:
            found[part] = reader.text(given[part], f"{where}, {part}", most, one_line=part == "tag")
    if (marks := reader.number(given.get("marks"), f"{where}, marks", Decimal("0.5"), 1000)) is not None:
        found["marks"] = marks
    if "options" in given:
        found["options"] = _options(reader, given["options"], f"{where}, options")
    return found


def _options(reader, value, where: str) -> list[str]:
    """What 1, 2, 3, 4 and 5 stars stand for. Fewer than five are spread over them, with the worst and the best one at the ends."""
    if isinstance(value, dict):  # {"1": "Not at all", ...} or {"Not at all": 1, ...}
        pairs = [(name, each) if isinstance(each, (int, float)) else (each, re.sub(r"\D", "", name)) for name, each in value.items()]
        value = [{"text": words, "stars": stars} for words, stars in pairs]
    words, places = [], []
    for each in reader.rows(value, where, STAR_SCALE):
        given = reader.parts(each, OPTION, where) if isinstance(each, dict) else {"text": each}
        if given.get("marks") is not None:
            reader.wrong(where, "they can't have marks of their own. 5 stars are all the marks of the question, and 1 star is a fifth of them.")
        words.append(reader.text(given.get("text"), where, 200))
        places.append(reader.number(given.get("stars"), where, 1, STAR_SCALE, places=0))
    if not any(words):
        return []
    if None in places or len(set(places)) < len(places):
        if len(words) == 1:
            reader.wrong(where, "one alone is no choice. Write two to five of them.")
            return []
        places = [round(1 + n * (STAR_SCALE - 1) / (len(words) - 1)) for n in range(len(words))]
    by_stars = dict(zip(map(int, places), words))
    return [by_stars.get(stars, "") for stars in range(1, STAR_SCALE + 1)]


def _counts(reader, rounds, weights) -> None:
    """How much the rounds count, as whole numbers out of 100. Some files have one list for all of them, and some say it as parts of 1."""
    if weights is not None:
        numbers = [reader.number(each, "round_weights", 0, 100, places=9) for each in reader.rows(weights, "round_weights", 20)]
        if len(numbers) != len(rounds):
            are = "is" if len(numbers) == 1 else "are"
            reader.wrong("round_weights", f"there {are} {counted(len(numbers), 'number')} for {counted(len(rounds), 'round')}.")
        for round_, number in zip(rounds, numbers):
            round_["counts_percent"] = number
    given = [round_["counts_percent"] for round_ in rounds if round_.get("counts_percent") is not None]
    whole = Decimal(100) if given and abs(sum(given) - 1) < Decimal("0.02") else Decimal(1)
    for round_ in rounds:
        if round_.get("counts_percent") is not None:
            round_["counts_percent"] = round(round_["counts_percent"] * whole)


def _bands(reader, value) -> list[dict]:
    """The names for good and bad marks, the best one first, the way RubricSettings keeps them. An empty list brings back the usual ones."""
    if not value:
        return DEFAULT_BANDS
    bands = []
    for n, row in enumerate(reader.rows(by_name(value, BAND, "name", "from_percent"), "names_for_marks", 10), start=1):
        where = f"names_for_marks, number {n}"
        given = reader.parts(row, BAND, where)
        band = {"name": reader.text(given.get("name"), where, 40), "min": reader.number(given.get("from_percent"), f"{where}, from_percent", 0, 100)}
        if not band["name"] or given.get("from_percent") is None:
            reader.wrong(where, "it needs a name and from_percent.")
        if (top := reader.number(given.get("to_percent"), f"{where}, to_percent", 0, 100)) is not None:
            band["max"] = top
        if meaning := reader.text(given.get("meaning"), where):
            band["meaning"] = meaning
        bands.append(band)
    reader.twice([band["name"] for band in bands], "names_for_marks", "two of them")
    if any(band["min"] is None for band in bands):
        return []
    bands.sort(key=lambda band: -band["min"])
    for better, worse in zip(bands, bands[1:]):
        if worse.get("max", worse["min"]) >= better["min"]:
            reader.wrong("names_for_marks", f'"{worse["name"]}" and "{better["name"]}" are for the same marks.')
    return plainly(bands)
