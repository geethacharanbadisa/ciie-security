"""What the judging of an event starts with, so that nobody has to write it from nothing: its rounds, and what stands on a mark
sheet, which is what stood on the one before it or else what judges usually look at. All of it can be changed afterwards."""

from decimal import Decimal

from django.forms import model_to_dict

from .rubric import eliminating, previous_round

MARKS = Decimal(10)  # what each of these lines is worth
THREE_COUNT = [Decimal("0.25"), Decimal("0.35"), Decimal("0.40")]  # how much each of three rounds counts, where all of them do

FOR_IDEAS = [
    ("The problem", "Is it a real problem, and do they know who has it?"),
    ("The idea", "Is it new, and does it solve the problem?"),
    ("Can it work", "Could they really build it, with the time and money they would have?"),
    ("What it changes", "How many people would it help, and how much?"),
    ("How they show it", "Do they explain it clearly, and answer questions well?"),
]
FOR_PROJECTS = [
    ("The problem", "Is it a real problem, and do they know who has it?"),
    ("The solution", "Is it new, and does it solve the problem?"),
    ("What works", "How much of it did they really build, and does it run when they show it?"),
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


def usual_rounds(event, often: int) -> list[tuple[str, Decimal | None]]:
    """[(a name, how much it counts, as Round.weight has it)], for an event at which the judges look at the teams so often."""
    if often < 2:
        return [("Judging", None)]
    if eliminating(event):
        return [("First look", None), ("Final", None)]
    return [(f"Round {n}", counts) for n, counts in enumerate(THREE_COUNT if often == 3 else [None] * often, start=1)]


def usual_lines(event) -> list[dict]:
    """The values of each line, as Criterion has them, for an event of this kind."""
    lines = {"pitching": FOR_PITCHES, "hackathon": FOR_PROJECTS}.get(event.kind_id, FOR_IDEAS)
    return [{"label": label, "description": description, "max_marks": MARKS} for label, description in lines]


def lines_to_start_with(round_) -> list[dict]:
    """What stands on the mark sheet of a round that has none yet."""
    before = previous_round(round_)
    same = [model_to_dict(line, ["label", "description", "max_marks", "strong_text", "weak_text"]) for line in before.criteria.all()] if before else []
    return same or usual_lines(round_.event)
