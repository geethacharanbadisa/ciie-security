"""What a file with mark sheets changes at an event. Whoever brings one in sees the plan of it first, and then all of it comes in, or nothing.

A round of the file takes the place of the one with the same name, and what the file leaves out stays as it is. Once the judges gave marks in a round,
its mark sheet stays too, unless an admin unlocks it.
"""

from copy import copy
from dataclasses import dataclass
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.text import get_text_list

from events.models import Event
from ops.json_files import FileError, Reader

from . import rubric
from .models import Criterion, Round
from .rubric_file import NEW_LINE, NEW_ROUND, NO_RULE, OF_A_LINE, OF_A_ROUND, OF_ALL, here, plainly, spaced


@dataclass
class Place:
    """A round of the file, and the one here whose place it takes."""

    round: Round | None  # None: it is a new one
    now: dict  # what stands there now, in the words of a file
    then: dict  # and what stands there afterwards

    @property
    def changes(self) -> bool:
        return self.now != self.then

    @property
    def together(self) -> Decimal:
        return sum((line["marks"] for line in self.then["questions"]), Decimal(0))


@dataclass
class Plan:
    places: list[Place]
    for_all: dict  # what else changes: {a part of OF_ALL: what RubricSettings keeps for it afterwards}
    warnings: list[str]

    @property
    def changes(self) -> bool:
        return bool(self.for_all) or any(place.changes for place in self.places)


def _whose_places(rounds, rows) -> list[Round | None]:
    """The round here for each of the file: the one with the same name. In a file with all the rounds, one that has another name now is the one that is
    as far down the list. Where a file has only some of them, it is a new one."""
    by_its_name = {spaced(round_.name).lower(): round_ for round_ in rounds}
    found = [by_its_name.get(row["name"].lower()) for row in rows]
    for n, round_ in enumerate(rounds):
        if len(rows) >= len(rounds) and found[n] is None and round_ not in found:
            found[n] = round_
    return found


def plan(event, spec: dict) -> Plan:
    """What this file would do here, before it does. A FileError says why it can't come in."""
    rounds, settings = list(event.rounds.prefetch_related("criteria")), rubric.settings_for(event)
    rows, reader = spec["rounds"], Reader()
    if len(rows) == 1 and not rows[0]["name"] and len(rounds) > 1:
        raise FileError(['This file has questions, but it doesn\'t say for which round. Give each round a part with its "name", as in the sample.'])
    bands = {band["name"].lower(): band["name"] for band in spec.get("names_for_marks", rubric.bands(event))}
    places = [_place(event, reader, row, round_, n, bands) for n, (row, round_) in enumerate(zip(rows, _whose_places(rounds, rows)), start=1)]
    new, stay = [place for place in places if not place.round], [round_ for round_ in rounds if round_ not in [place.round for place in places]]
    if new and len(rounds) + len(new) > 1 and not event.has("rounds"):
        reader.wrong("", "this event has only one round. Put all the questions into that one.")
    _together(reader, places, stay, settings.all_rounds_count)
    reader.raise_if_wrong()
    for_all = {part: spec[part] for part in OF_ALL if part in spec}
    if "names_for_marks" in for_all:
        for_all["names_for_marks"] = rubric.as_before(for_all["names_for_marks"], settings.bands)
    warnings = [spec["left_out"]] if spec.get("left_out") else []
    if stay and places:
        warnings.append(f"{get_text_list([round_.name for round_ in stay], 'and')} {'is' if len(stay) == 1 else 'are'} not in the file, and "
                        f"{'stays as it is' if len(stay) == 1 else 'stay as they are'}.")
    return Plan(places, {part: value for part, value in for_all.items() if value != getattr(settings, OF_ALL[part])}, warnings)


def _place(event, reader, row, round_, number, bands) -> Place:
    now = here(round_) if round_ else NEW_ROUND
    then = now | row | {"name": row["name"] or now["name"] or (f"Round {number}" if event.has("rounds") else "Judging")}
    where, before = then["name"], {line["question"].lower(): line for line in now["questions"]}
    if "questions" in row:
        then["questions"] = [NEW_LINE | before.get(line["question"].lower(), {}) | line for line in row["questions"]]
    if not then["questions"] and ("questions" in row or not round_):
        reader.wrong(where, "it has no questions.")
    if rule := then["to_go_on"]:
        names = {line["question"].lower(): line["question"] for line in then["questions"]}
        if rule["question"] and rule["question"].lower() not in names and "to_go_on" not in row:  # the question went away
            rule = rule | {"question": "", "at_least": ""}
        elif rule["question"] and rule["question"].lower() not in names:
            reader.wrong(f"{where}, to_go_on", f'"{rule["question"]}" is none of its questions.')
        if rule["at_least"] and rule["at_least"].lower() not in bands:
            reader.wrong(f"{where}, to_go_on", f'"{rule["at_least"]}" is none of the names_for_marks.')
        rule = rule | {"question": names.get(rule["question"].lower(), ""), "at_least": bands.get(rule["at_least"].lower(), "")}
        then["to_go_on"] = rule if rule != NO_RULE else None
    place = Place(round_, now, then)
    if rule and place.changes and (rule["marks"] or 0) > place.together:
        reader.wrong(f"{where}, to_go_on", f"a team needs {plainly(rule['marks'])} marks, but the questions are worth {plainly(place.together)} together.")
    if round_ and place.changes:
        _is_free(reader, place)
    return place


def _is_free(reader, place) -> None:
    """Whether the judges' marks allow this change. Once there are any, a mark sheet stays as it is, unless an admin unlocks it, and even then the
    questions that have marks stay."""
    round_, on_the_page = place.round, {"name", "counts_percent"}  # these two change on other pages at any time
    if all(place.now[part] == place.then[part] for part in place.now if part not in on_the_page) or not rubric.has_marks(round_):
        return
    if not round_.rubric_unlocked:
        reader.wrong("", f"there are marks in {round_.name} already, so its mark sheet has to stay. Take that round out of the file, or let an admin "
                         "unlock it on its own page.")
        return
    lines = {line["question"].lower(): line for line in place.then["questions"]}
    for line in round_.criteria.all():
        if becomes := lines.get(spaced(line.label).lower()):
            line.max_marks = becomes["marks"]
            try:
                line.clean()
            except ValidationError as why:
                reader.wrong(f"{round_.name}, {line.label}", " ".join(why.messages))
        elif line.scores.exists():
            reader.wrong(round_.name, f'the judges gave marks for "{line.label}" already, so it has to stay.')


def _together(reader, places, stay, all_count: bool) -> None:
    """Where all the rounds count and one of them says how much, they have to count 100 together. Rounds that count the same can say so with numbers
    that miss it by a little, such as three times 33. all_count: whether they all count now."""
    says = any(place.then["counts_percent"] != place.now["counts_percent"] for place in places)
    counts = {place.then["name"]: place.then["counts_percent"] for place in places}
    counts |= {round_.name: None if round_.weight is None else round_.weight * 100 for round_ in stay}
    if not says and (not all_count or all(place.round for place in places)) or set(counts.values()) <= {None}:
        return
    if silent := [name for name, count in counts.items() if count is None]:
        reader.wrong("", f"say for every round how much it counts (counts_percent), or for none. {get_text_list(silent, 'and')} "
                         f"{'has' if len(silent) == 1 else 'have'} no number.")
    elif (together := sum(counts.values())) != 100:
        if len(set(counts.values())) == 1 and abs(together - 100) < len(counts) and not stay:
            for place in places:
                place.then["counts_percent"] = None
        else:
            reader.wrong("", f"together the rounds have to count 100 (counts_percent). With this file they count {plainly(together)}.")


@transaction.atomic
def bring_in(event, spec: dict) -> Plan:
    """Put what stands in the file in the place of what is here. The first round of an event opens by itself when the event starts."""
    Event.objects.select_for_update(no_key=True).get(pk=event.pk)
    found, last = plan(event, spec), event.rounds.last()
    for number, place in enumerate((place for place in found.places if not place.round), start=(last.position if last else 0) + 1):
        place.round = Round(event=event, position=number, opens_at=event.starts_at if number == 1 else None)
    for place in found.places:
        if place.changes:
            _put_in(place)
    settings = copy(rubric.settings_for(event))
    for part, value in found.for_all.items():
        setattr(settings, OF_ALL[part], value)
    if any(round_.get("counts_percent") is not None for round_ in spec["rounds"]):
        settings.all_rounds_count = True
    settings.save()
    rubric.look_again()
    return found


def _put_in(place) -> None:
    round_, then, rule = place.round, place.then, place.then["to_go_on"] or NO_RULE
    for part, column in OF_A_ROUND.items():
        setattr(round_, column, then[part])
    round_.weight = None if then["counts_percent"] is None else then["counts_percent"] / Decimal(100)
    round_.min_total, round_.key_min_band, round_.allow_override = rule["marks"], rule["at_least"], rule["a_judge_may_ask"]
    round_.total_marks = place.together
    round_.save()
    if then["questions"] != place.now["questions"]:
        before, lines = list(Criterion.objects.filter(round=round_)), {}
        for position, question in enumerate(then["questions"], start=1):
            name = question["question"].lower()
            line = next((line for line in before if spaced(line.label).lower() == name), None)
            if line:
                before.remove(line)
            lines[name] = line = line or Criterion(round=round_)
            for part, column in OF_A_LINE.items():
                setattr(line, column, question[part])
            line.position = position
            line.save()
        for line in before:
            line.delete()
        round_.key_criterion = lines.get(rule["question"].lower())
    elif rule["question"]:
        round_.key_criterion = next((line for line in Criterion.objects.filter(round=round_) if spaced(line.label) == rule["question"]), None)
    else:
        round_.key_criterion = None
    round_.save(update_fields=["key_criterion"])
