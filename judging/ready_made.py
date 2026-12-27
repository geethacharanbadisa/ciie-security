"""What a mark sheet starts with, so that nobody has to write one from nothing: the lines of the round before it, or else what
judges usually look at. Every line can be changed or taken away, and others can be added."""

from decimal import Decimal

from django.forms import model_to_dict

from .rubric import previous_round

MARKS = Decimal(10)  # what each of these lines is worth

FOR_IDEAS = [
    ("The problem", "Is it a real problem, and do they know who has it?"),
    ("The idea", "Is it new, and does it solve the problem?"),
    ("Can it work", "Could they really build it, with the time and money they would have?"),
    ("What it changes", "How many people would it help, and how much?"),
    ("How they show it", "Do they explain it clearly, and answer questions well?"),
]
FOR_PITCHES = [
    ("The problem", "Is it a real problem, and do they know who has it?"),
    ("The solution", "Does it solve the problem better than what people use today?"),
    ("Who pays for it", "Who would buy it, how many of them are there, and how does it earn money?"),
    ("The team", "Can these people make it happen, and what have they done so far?"),
    ("The pitch", "Is it clear, does it make you want to hear more, and do they answer questions well?"),
]


def usual_lines(event) -> list[dict]:
    """The values of each line, as Criterion has them, for an event of this kind."""
    lines = FOR_PITCHES if event.kind_id == "pitching" else FOR_IDEAS
    return [{"label": label, "description": description, "max_marks": MARKS} for label, description in lines]


def lines_to_start_with(round_) -> list[dict]:
    """What stands on the mark sheet of a round that has none yet."""
    before = previous_round(round_)
    same = [model_to_dict(line, ["label", "description", "max_marks", "strong_text", "weak_text"]) for line in before.criteria.all()] if before else []
    return same or usual_lines(round_.event)
