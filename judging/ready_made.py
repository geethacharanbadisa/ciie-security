"""What the judging of an event starts with, so that nobody has to write it from nothing: its rounds, and what stands on a mark
sheet, which is what stood on the one before it or else what judges usually look at, with what 1 to 5 stars stand for. All of it can be changed
afterwards."""

from decimal import Decimal

from django.forms import model_to_dict

from .rubric import eliminating, previous_round

MARKS = Decimal(10)  # what each of these lines is worth
THREE_COUNT = [Decimal("0.25"), Decimal("0.35"), Decimal("0.40")]  # how much each of three rounds counts, where all of them do

# (what the judges look at, what it means, what 1, 2, 3, 4 and 5 stars stand for)
PROBLEM = ("The problem", "Is it a real problem, and do they know who has it?", [
    "They can't say what the problem is", "It isn't clear who has this problem", "A real problem, but they guess who has it",
    "A real problem, and they know who has it", "They talked to people who have it, and can show it"])
NEW = ("Is it new, and does it solve the problem?", [
    "It doesn't fit the problem", "Others have done the same many times", "It helps a little, or one part of it is new",
    "It solves most of the problem in a new way", "It is new, and it solves the whole problem"])
CHANGES = ("What it changes", "How many people would it help, and how much?", [
    "They can't name anybody it helps", "It helps a few people a little", "It helps a few people a lot, or many a little",
    "It helps many people a lot", "It changes the lives of very many people"])
SHOWN = ("How they show it", "Do they explain it clearly, and answer questions well?", [
    "I still don't know what it is about", "Hard to follow, with few answers", "Mostly clear, with some answers missing",
    "Clear, with good answers to most questions", "Clear from the start, with a good answer to every question"])
FOR_IDEAS = [
    PROBLEM, ("The idea", *NEW),
    ("Can it work", "Could they really build it, with the time and money they would have?", [
        "Nobody could build this", "They don't know how to build it", "It could work, but big parts of the plan are missing",
        "A clear plan with a few open questions", "A clear plan that they could start tomorrow"]),
    CHANGES, SHOWN,
]
FOR_PROJECTS = [
    PROBLEM, ("The solution", *NEW),
    ("What works", "How much of it did they really build, and does it run when they show it?", [
        "There are only slides", "A few screens, but nothing runs", "One part of it runs", "The main part runs, with small faults",
        "Everything that they promise runs"]),
    CHANGES, SHOWN,
]
FOR_PITCHES = [
    PROBLEM,
    ("The solution", "Does it solve the problem better than what people use today?", [
        "It doesn't solve the problem", "What people use today is better", "It is as good as what people use today",
        "It is better in one way that matters", "It is much better, and they can show it"]),
    ("Who pays for it", "Who would buy it, how many of them are there, and how does it earn money?", [
        "They haven't thought about it", "They can't say who would pay", "They know who would pay, but not how much",
        "They know who pays, how much, and how many there are", "Their numbers are right, and somebody wants to buy it already"]),
    ("The team", "Can these people make it happen, and what have they done so far?", [
        "They have done nothing for it yet", "They miss skills that they need", "Good people who have only just begun",
        "The right people, and much of it is done", "The right people, with results to show"]),
    ("The pitch", "Is it clear, does it make you want to hear more, and do they answer questions well?", [
        "Hard to follow", "Clear in parts", "Clear, but many questions stay open", "Clear, with good answers", "Clear, and you want to hear more"]),
]


def usual_rounds(event, often: int) -> list[tuple[str, Decimal | None]]:
    """[(a name, how much it counts, as Round.weight has it)], for an event at which the judges look at the teams so often."""
    if often < 2:
        return [("Judging", None)]
    if eliminating(event):
        return [("First look", None), ("Final", None)]
    return [(f"Round {n}", counts) for n, counts in enumerate(THREE_COUNT if often == 3 else [None] * often, start=1)]


def how_often(event) -> int:
    """How often the judges of such an event usually look at the teams: twice where only some go on to a final, or else three times."""
    return 1 if not event.has("rounds") else 2 if eliminating(event) else 3


def usual_lines(event) -> list[dict]:
    """The values of each line, as Criterion has them, for an event of this kind."""
    lines = {"pitching": FOR_PITCHES, "hackathon": FOR_PROJECTS}.get(event.kind_id, FOR_IDEAS)
    return [{"label": label, "description": description, "options": options, "max_marks": MARKS} for label, description, options in lines]


def lines_to_start_with(round_) -> list[dict]:
    """What stands on the mark sheet of a round that has none yet."""
    before = previous_round(round_)
    parts = ["label", "description", "options", "max_marks", "strong_text", "weak_text"]
    same = [model_to_dict(line, parts) for line in before.criteria.all()] if before else []
    return same or usual_lines(round_.event)
