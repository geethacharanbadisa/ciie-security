"""Excel files about the judging: which judge marks which team, all the marks, and who goes on from a round."""

from collections import Counter
from decimal import Decimal

from django.utils.text import get_text_list, slugify

from details.fields import added_columns
from events.exports import about_this_file, file_name, only_if_filled
from ops.words import counted
from spreadsheets.writing import Book
from teams.exports import Before, add_people, add_teams, idea_headings, kl_ids, problem_of
from teams.models import team_number_order

from . import rubric
from .allocation import not_theirs_any_more
from .models import STAR_SCALE, Assignment, MarkChange
from .prizes import CATEGORY, parts_of
from .selectors import ranking, who_changes_floors


def _number(value):
    return float(value) if isinstance(value, Decimal) else value


def allocations_workbook(event, book) -> None:
    """One row for each team of each judge, what looks wrong about that, and the judges and organisers."""
    rows = (
        Assignment.objects.filter(round__event=event)
        .select_related("round", "faculty__person", "team__room")
        .order_by("round__position", "team__room__name", "faculty__person__full_name", "team__name")
    )
    book.add(
        "Allocations",
        ["Round", "Block", "Floor", "Room", "Faculty", "Faculty email", "Employee ID", "Team no", "Team", "Category", "How", "Status"],
        [
            [a.round.name, *([room.block, room.floor, room.name] if (room := a.team.room) else ["", "", ""]), a.faculty.person.display_name,
             a.faculty.person.email or "", a.faculty.person.employee_id, a.team.number, a.team.name, a.team.category, a.get_source_display(),
             "Submitted" if a.submitted_at else "Not submitted"]
            for a in rows
        ],
        text_columns=["Employee ID", "Team no"], if_filled=only_if_filled(event),
    )
    problems = [*who_changes_floors(event).values(), *not_theirs_any_more(event)]
    fine = [words for words, is_a_rule in {"nobody has to change floors": event.has("rooms"),
                                           "no mentor judges their own team": event.has("mentors")}.items() if is_a_rule]
    book.add("Warnings", ["Check these"], [[p] for p in problems] or [[f"None: {get_text_list(fine, 'and')}." if fine else "None."]])
    _staff(event, book)


def _staff(event, book) -> None:
    """The judges and the organisers of an event, with the details that it asks its faculty for."""
    added_headings, added_cells = added_columns(event, "faculty")
    rows = [
        [job.person.display_name, job.person.email or "", job.person.employee_id, job.person.branch, "Faculty", job.assignments.count(),
         *added_cells(job.person_id)]
        for job in event.jobs.judges().select_related("person").prefetch_related("assignments")
    ] + [
        [job.person.display_name, job.person.email or "", job.person.employee_id or job.person.student_id, job.person.branch,
         f"Organiser ({job.person.get_kind_display()})", ""]
        for job in event.jobs.organisers().select_related("person")
    ]
    book.add("Faculty and organisers", ["Name", "Email", "Employee or KL ID", "Department", "Role", "Teams to judge", *added_headings], rows,
             text_columns=["Employee or KL ID"])


def _so_far(sheets) -> str:
    """The line above the marks while some of them are still to come."""
    handed_in = sum(sheet.is_submitted for sheet in sheets)
    return f"Marking in progress: {handed_in} of {len(sheets)} marksheets submitted" if handed_in < len(sheets) else ""


def marks_workbook(event, book) -> None:
    """The teams, the best first; then a sheet for each round with every mark sheet, what is on those, and who changed marks."""
    rounds = list(event.rounds.select_related("key_criterion").prefetch_related("criteria"))
    sheets = sorted(
        Assignment.objects.filter(round__event=event).select_related("round", "faculty__person", "team__room").prefetch_related("scores"),
        key=lambda a: (a.round.position, team_number_order(a.team), a.faculty.person.display_name.lower()),
    )
    ranked = ranking(event)
    _final(event, rounds, sheets, ranked, book)
    _in_each_category(event, ranked, book)
    for round_ in rounds:
        _round(event, round_, [sheet for sheet in sheets if sheet.round_id == round_.pk], book)
    _rubric(event, rounds, book)
    _changes(event, book)


def _in_each_category(event, ranked, book) -> None:
    """The same teams, category by category, the best first."""
    parts, rows = parts_of(event).get(CATEGORY, {}), []
    for name, teams in parts.items():
        theirs = [row for row in ranked if row.place and row.team in teams]
        in_order = [row.place for row in theirs]
        rows += [[name, in_order.index(row.place) + 1, row.team.number, row.team.name, row.team.project_title, row.place] for row in theirs]
    if rows:
        book.add("By category", ["Category", "Rank in it", "Team no", "Team", idea_headings(event)[0], "Rank among all"], rows,
                 text_columns=["Team no"], if_filled=only_if_filled(event))


def _final(event, rounds, sheets, ranked, book) -> None:
    settings, all_count = rubric.settings_for(event), rubric.settings_for(event).all_rounds_count
    theirs = {team.pk: team for team in event.teams.select_related("problem", "room").prefetch_related("members__registration__person")}
    rows = []
    for row in ranked:
        team, mine = theirs[row.team.pk], [sheet for sheet in sheets if sheet.team_id == row.team.pk and sheet.is_submitted]
        people = sorted((member.registration.person for member in team.members.all()), key=lambda person: person.display_name)
        advice = Counter(sheet.recommendation for sheet in mine if sheet.round_id == rounds[-1].pk and sheet.recommendation)
        rows.append(
            [team.number, team.name, problem_of(team), team.project_title, team.category, ", ".join(person.display_name for person in people),
             kl_ids(people), team.room.name if team.room else ""]
            + [_number(row.percents.get(round_.pk)) for round_ in rounds] + ([_number(row.total)] if all_count else [])
            + [row.place or None, rubric.furthest_round(team, rounds), _number(_self_score_gap(rounds, row, settings.self_score_max)),
               advice.most_common(1)[0][0] if advice else "", sum(len(sheet.red_flags or []) for sheet in mine)]
        )
    book.add(
        "Final",
        ["Team no", "Team", "Problem statement", idea_headings(event)[0], "Category", "Members", "Members' KL IDs", "Room"]
        + [f"{round_.name} (out of 100)" for round_ in rounds]
        + (["Weighted total (out of 100)"] if all_count else [])
        + ["Rank", "Furthest round reached", "Self-score gap (faculty % minus self-score %)", "Recommendation", "Red flags"],
        rows, text_columns=["Team no", "Members' KL IDs"], if_filled=only_if_filled(event), note=_so_far(sheets),
    )


def _self_score_gap(rounds, row, out_of) -> Decimal | None:
    """How far the marks of a team are from what it gave itself, in the last round where a judge wrote that down."""
    for round_ in reversed(rounds):
        own = row.scores[round_.pk]["self_scores"] if out_of and round_.pk in row.scores else []
        if own:
            return (row.percents[round_.pk] - sum(own, Decimal(0)) / len(own) * 100 / out_of).quantize(Decimal("0.01"))
    return None


def _round(event, round_, sheets, book) -> None:
    lines, prompts = list(round_.criteria.all()), round_.comment_prompts
    headings = ["Team no", "Team", "Room", "Evaluator", "Employee ID"]
    for line in lines:
        headings += [f"{line.label} (/{line.max_marks.normalize():f})", f"{line.label} stars", f"{line.label} band"]
    headings += ["Total", "Out of", "Band", *prompts, "Red flags", "Self-score", "Recommendation", "Recommends advancing anyway",
                 "Remarks", "Status", "Submitted at"]
    rows = []
    for sheet in sheets:
        scores = {score.criterion_id: score for score in sheet.scores.all()}
        total = sheet.total() if scores else None
        cells = [sheet.team.number, sheet.team.name, sheet.team.room.name if sheet.team.room else "", sheet.faculty.person.display_name,
                 sheet.faculty.person.employee_id]
        for line in lines:
            marks, stars = (scores[line.pk].marks, scores[line.pk].rating) if line.pk in scores else (None, None)
            cells += [_number(marks), stars, rubric.band_for(event, marks, line.max_marks)]
        cells += [_number(total), _number(round_.out_of), rubric.band_for(event, total, round_.out_of)]
        cells += [(sheet.comments or {}).get(prompt, "") for prompt in prompts]
        cells += [", ".join(sheet.red_flags or []), _number(sheet.self_score), sheet.recommendation, "Yes" if sheet.advance_anyway else "",
                  sheet.remarks, "Submitted" if sheet.submitted_at else ("Draft saved" if scores else "Not started"), sheet.submitted_at]
        rows.append(cells)
    book.add(f"R{round_.position} {round_.name}", headings, rows, text_columns=["Team no", "Employee ID"], if_filled=only_if_filled(event),
             note=_so_far(sheets))


def going_on_file(choice, going_on, by, *, only=None) -> tuple[str, bytes]:
    """(what the file is called, what is in it): the teams of a round, the best first, each with its marks and all that is known about it,
    and everyone who is in them. choice: going_on.choice_of. going_on: the ids of the teams that are ticked. only: the ids of the teams
    to put in, or nothing for all of them."""
    round_, book = choice.round, Book()
    rows = {row.team.pk: row for row in choice.rows if not only or row.team.pk in only}
    is_saved = choice.decided and going_on == choice.ticked

    def marks(team) -> list:
        row = rows[team.pk]
        gave = [f"{sheet.faculty}: {sheet.total().normalize():f}" for sheet in row.sheets if sheet.submitted_at]
        return [*place(team), _number(row.score["total"]) if row.score else None, ", ".join(gave), ", ".join(row.missing), row.group]

    def place(team) -> list:
        return ["Yes" if team.pk in going_on else "No", rows[team.pk].place or None]

    out_of, teams = f"Marks (out of {round_.out_of.normalize():f})", [row.team for row in rows.values()]
    how = {"filters": True, "note": "" if is_saved else "Who goes on is not saved on the website yet."}
    before = Before(("Goes on", "Place", out_of, "Marks of each judge", "Still missing", "Group of judges"), marks)
    add_teams(round_.event, teams, book, before=before, **how)
    add_people(round_.event, teams, book, before=Before(("Goes on", "Place"), place), **how)
    about_this_file(book, round_.event, f"Who goes on from {round_.name}", by)
    return file_name(round_.event, f"who-goes-on-{slugify(round_.name) or round_.position}"), book.content()


def _to_go_on(round_) -> str:
    """What a team needs to go on from this round, in words."""
    needs = []
    if round_.min_total is not None:
        needs.append(f"at least {round_.min_total.normalize():f}")
    if round_.key_criterion_id and round_.key_min_band:
        needs.append(f"{round_.key_criterion.label} at least {round_.key_min_band}")
    text = " and ".join(needs)
    if round_.allow_override:
        text += ("; " if text else "") + "evaluators may recommend advancing anyway"
    return text


def _rubric(event, rounds, book) -> None:
    settings, rows = rubric.settings_for(event), []
    for round_ in rounds:
        rows.append([round_.name, "", "", _number(round_.total_marks), *[""] * 8,
                     _number(rubric.weight(round_)) if settings.all_rounds_count else None, round_.focus, _to_go_on(round_),
                     " / ".join(round_.comment_prompts)])
        rows += [["", line.label, line.tag, _number(line.max_marks), line.description, *(line.options or [""] * STAR_SCALE), line.strong_text,
                  line.weak_text, None] for line in round_.criteria.all()]
    rows += [[], ["Bands", "From % of the maximum", "To %", "Meaning"]]
    rows += [[band["name"], band["min_percent"], band["max_percent"], band["meaning"]] for band in rubric.band_rows(event)]
    rows += [[], ["Student self-score out of", settings.self_score_max or "none"],
             ["Recommendations", "; ".join(settings.recommendations or [])], ["Red flags", "; ".join(settings.red_flags or [])]]
    if settings.guidance:
        rows.append(["Guidance for faculty", settings.guidance])
    book.add("Rubric", ["Round", "Criterion", "Tag", "Max marks", "What it means", *(counted(stars, "star") for stars in range(1, STAR_SCALE + 1)),
                        "Strong", "Weak", "Round weight", "Focus", "Advance rule", "Comment prompts"], rows)


def _changes(event, book) -> None:
    changes = MarkChange.objects.filter(assignment__round__event=event).select_related(
        "assignment__round", "assignment__team", "assignment__faculty__person", "changed_by"
    ).order_by("changed_at")
    book.add(
        "Mark changes",
        ["Changed at", "Changed by", "What", "Round", "Team no", "Team", "Faculty", "Reason", "Before", "After"],
        [
            [c.changed_at, c.changed_by.display_name, c.get_kind_display(), c.assignment.round.name,
             c.assignment.team.number, c.assignment.team.name,
             c.assignment.faculty.person.display_name, c.reason,
             ", ".join(f"{k}: {v:g}" for k, v in c.before.items()), ", ".join(f"{k}: {v:g}" for k, v in c.after.items())]
            for c in changes
        ],
        text_columns=["Team no"],
    )
