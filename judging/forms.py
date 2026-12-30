"""The boxes on the pages about rounds, mark sheets and marks."""

import re
from collections import Counter
from decimal import Decimal
from math import ceil

from django import forms
from django.utils.text import capfirst, get_text_list

from events.fields import MomentInput, with_a_line
from ops.words import counted
from people.fields import LinesField

from . import rubric
from .models import STAR_SCALE, Criterion, Round, RubricSettings, marks_for_rating
from .plan import JUDGES, MENTORS, ROOMS
from .planner import Wishes
from .ready_made import MARKS, THREE_COUNT, usual_lines


def plain_number(value):
    """A mark as typed, not as stored: 20 rather than 20.00, 7.5 rather than 7.50."""
    return None if value is None else f"{value.normalize():f}"


# --- For those who prepare the judging ---------------------------------------------------------------


class SetUpForm(forms.Form):
    """Two questions that make the first rounds of an event, each with its mark sheet."""

    USUAL, SAME, OWN, FILE = "usual", "same", "own", "file"

    ONCE = (1, with_a_line("Once", "Every team in one round, and the best marks win."))
    SOME_GO_ON = [ONCE, (2, with_a_line("Twice", "First all the teams, and then the best of them in a final."))]
    ALL_GO_ON = [ONCE, (2, with_a_line("Twice", "Every team both times, and both count the same.")),
                 (3, with_a_line("Three times", f"Every team each time. The later ones count more: "
                                                f"{get_text_list([round(part * 100) for part in THREE_COUNT], 'and')} out of 100."))]

    looks_at = forms.ChoiceField(label="What do the judges look at?", widget=forms.RadioSelect, initial=USUAL)
    source = forms.ModelChoiceField(label="Which event?", queryset=None, required=False, empty_label="Choose an event")
    often = forms.TypedChoiceField(label="How often do they look at the teams?", required=False, coerce=int, empty_value=0, widget=forms.RadioSelect)

    def __init__(self, *args, event, others, **kwargs):
        """others: the events whose rounds can be used here too."""
        super().__init__(*args, **kwargs)
        things = get_text_list([line["label"][0].lower() + line["label"][1:] for line in usual_lines(event)], "and")
        looks_at = [(self.USUAL, with_a_line("The usual things", f"{capfirst(things)}, each out of {MARKS}.")),
                    (self.SAME, with_a_line("The same as at another event", "With the same rounds.")),
                    (self.OWN, with_a_line("Our own questions", "You write them on the next page.")),
                    (self.FILE, with_a_line("Our own questions from a file", "For all the rounds at once. There is a sample, and words for an AI."))]
        self.fields["looks_at"].choices = [choice for choice in looks_at if others or choice[0] != self.SAME]
        self.fields["source"].queryset, self.fields["source"].is_needed = others, True
        self.fields["often"].choices = often = self.SOME_GO_ON if rubric.eliminating(event) else self.ALL_GO_ON
        self.initial["often"] = len(often)
        for name, asked in (("source", others), ("often", event.has("rounds"))):
            if not asked:
                del self.fields[name]

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("looks_at") == self.SAME:
            if not cleaned.get("source") and not self["source"].errors:
                self.add_error("source", "Choose the event.")
        elif cleaned.get("looks_at") != self.FILE and "often" in self.fields and not cleaned.get("often") and not self["often"].errors:
            self.add_error("often", "Choose one.")
        return cleaned


class RoundForm(forms.ModelForm):
    """A round: its name, when the judges give marks, and what they should know. Its mark sheet is a MarkSheet."""

    FOR_JUDGES = ["focus", "suggested_questions", "answers"]
    TO_GO_ON = ["min_total", "key_criterion", "key_min_band", "allow_override"]

    answers = LinesField(label="What the judges answer in words", required=False, help_text="One question on each line.")
    key_min_band = forms.ChoiceField(label="And that at least", required=False)

    class Meta:
        model = Round
        fields = ["name", "opens_at", "closes_at", "focus", "suggested_questions", "min_total", "key_criterion", "key_min_band",
                  "allow_override", "release_marks_at"]
        labels = {
            "name": "Name of the round", "opens_at": "The judges give marks from", "closes_at": "Until",
            "focus": "What this round is about", "suggested_questions": "What the judges can ask the teams",
            "min_total": "To go on, a team needs at least", "key_criterion": "And it has to be good at",
            "allow_override": "A judge may ask to let a team go on anyway", "release_marks_at": "The teams see their marks from",
        }
        help_texts = {
            "opens_at": "", "closes_at": "Leave both empty if you don't know yet. You can also open and close the round with one press.",
            "focus": "It stands at the top of every mark sheet.", "suggested_questions": "",
            "min_total": "The average of its judges. An admin still decides who goes on.", "key_criterion": "",
            "release_marks_at": "Leave it empty to show them yourself, with one press.",
        }
        widgets = {
            "opens_at": MomentInput, "closes_at": MomentInput, "release_marks_at": MomentInput,
            "focus": forms.Textarea(attrs={"rows": 2}), "suggested_questions": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, for_judges: bool, releases: bool, **kwargs):
        """for_judges: whoever fills this in may also change what the judges see. releases: they may show teams their marks."""
        super().__init__(*args, **kwargs)
        round_ = self.instance
        if not for_judges:
            left_out = [*self.FOR_JUDGES, *self.TO_GO_ON]
        elif not rubric.eliminating(round_.event):
            left_out = self.TO_GO_ON
        else:
            left_out = [] if round_.key_criterion_id or round_.allow_override else self.TO_GO_ON[1:]
        for name in left_out + ([] if releases else ["release_marks_at"]):
            del self.fields[name]
        if "answers" in self.fields:
            self.fields["answers"].initial = round_.comment_prompts
        if "min_total" in self.fields:
            self.initial["min_total"] = plain_number(round_.min_total)
        if "key_criterion" in self.fields:
            self.fields["key_criterion"].queryset = round_.criteria.all()
            self.fields["key_min_band"].choices = [("", "—")] + [(band["name"], band["name"]) for band in rubric.bands(round_.event)]

    def clean_name(self):
        name = self.cleaned_data["name"]
        if self.instance.event.rounds.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("There is a round with this name already.")
        return name

    def clean(self):
        cleaned = super().clean()
        opens, closes = cleaned.get("opens_at"), cleaned.get("closes_at")
        if closes and not opens:
            self.add_error("opens_at", "Say when it opens too.")
        elif closes and closes <= opens:
            self.add_error("closes_at", "The round has to close after it opens.")
        if cleaned.get("key_criterion") and not cleaned.get("key_min_band"):
            self.add_error("key_min_band", "Choose how good.")
        return cleaned

    def save(self, commit=True):
        if "answers" in self.cleaned_data:
            self.instance.comment_prompts = self.cleaned_data["answers"]
        return super().save(commit)

    def main(self) -> list:
        return [self[name] for name in ("name", "opens_at", "closes_at")]

    def more(self) -> list:
        """The boxes that most rounds do without."""
        return [field for field in self if field.name not in ("name", "opens_at", "closes_at")]

    @property
    def more_is_open(self) -> bool:
        return any(field.errors for field in self.more())


class LineForm(forms.ModelForm):
    """One line of a mark sheet: what the judges look at, how many marks it is worth, and what each star stands for."""

    class Meta:
        model = Criterion
        fields = ["label", "max_marks", "description", "strong_text", "weak_text"]
        labels = {"label": "What they look at", "max_marks": "Out of", "description": "What it means",
                  "strong_text": "A strong team", "weak_text": "A weak team"}
        help_texts = {"description": ""}
        widgets = dict.fromkeys(["description", "strong_text", "weak_text"], forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial["max_marks"] = Decimal(plain_number(self.initial.get("max_marks")) or 10)
        self.fields["max_marks"].widget.attrs.update({"step": "any", "min": "1", "data-line-marks": True})
        words = self.initial.get("options") or self.instance.options or [""] * STAR_SCALE
        for stars, stand_for in enumerate(words, start=1):
            self.fields[f"star_{stars}"] = forms.CharField(
                label=counted(stars, "star"), max_length=200, required=False, initial=stand_for, widget=forms.Textarea(attrs={"rows": 1}))

    def clean(self):
        cleaned = super().clean()
        words = [" ".join(cleaned.get(f"star_{stars}", "").split()) for stars in range(1, STAR_SCALE + 1)]
        self.instance.options = words if any(words) else []
        return cleaned

    def stars(self) -> list:
        """The boxes for what each star stands for."""
        return [self[f"star_{stars}"] for stars in range(1, STAR_SCALE + 1)]

    def strong_and_weak(self) -> list:
        """These say the same as 5 stars and 1 star, so they are only there where a mark sheet has them already."""
        return [self[name] for name in ("strong_text", "weak_text") if self[name].value() or self[name].errors]

    def explains(self) -> list:
        return [self["description"], *self.stars(), *self.strong_and_weak()]

    @property
    def explained(self) -> str:
        """What it means, or else what the stars stand for."""
        return self["description"].value() or " · ".join(field.value() for field in self.explains() if field.value())

    @property
    def is_explained_wrongly(self) -> bool:
        return any(field.errors for field in self.explains())


class BaseMarkSheet(forms.BaseInlineFormSet):
    """The lines of a mark sheet, together. Marks that were given already hold them."""

    def clean(self):
        super().clean()
        for form in self.deleted_forms:
            if form.instance.pk and form.instance.scores.exists():
                raise forms.ValidationError(f'The judges gave marks for "{form.instance.label}" already, so it has to stay.')
        for form in self.forms:
            if form.instance.pk and form.cleaned_data and not form.cleaned_data.get("DELETE"):
                top = form.instance.scores.filter(rating__isnull=True).order_by("-marks").values_list("marks", flat=True).first()
                if top is not None and form.cleaned_data.get("max_marks") is not None and form.cleaned_data["max_marks"] < top:
                    form.add_error("max_marks", f"A judge gave {top.normalize():f} for it already.")

    def save(self, commit=True):
        """New lines come after the ones that are there."""
        last = max((form.instance.position for form in self.initial_forms), default=0)
        for number, form in enumerate(self.extra_forms, start=1):
            form.instance.position = last + number
        return super().save(commit)


def mark_sheet(round_, data=None, start=()) -> BaseMarkSheet:
    """The lines of this round's mark sheet and an empty one. start: the lines that a new sheet has at first, as values for a
    LineForm. Without them it has a few empty ones."""
    has_lines = bool(round_.pk) and round_.criteria.exists()
    make = forms.inlineformset_factory(Round, Criterion, form=LineForm, formset=BaseMarkSheet, extra=1 if has_lines else len(start) or 3)
    return make(data, instance=round_, prefix="line", initial=None if data else start)


class SheetsForm(forms.ModelForm):
    """What goes for all the mark sheets of an event, and what makes the best team."""

    all_rounds_count = forms.TypedChoiceField(
        label="Which team is the best one?", coerce=lambda value: value == "True", widget=forms.RadioSelect, choices=[
            (False, with_a_line("The best one in the last round", "The rounds before only say who gets there.")),
            (True, with_a_line("The best one in all rounds together", "You can say how much each round counts."))])

    class Meta:
        model = RubricSettings
        fields = ["guidance", "eliminate_teams", "all_rounds_count"]
        labels = {"guidance": "A note for the judges", "eliminate_teams": "Only some teams go on to the next round"}
        help_texts = {"guidance": "It stands at the top of every mark sheet.",
                      "eliminate_teams": "After a round an admin ticks the teams that go on. Off: every team is in every round."}
        widgets = {"guidance": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.rounds = list(self.instance.event.rounds.all())
        if not self.instance.event.has("rounds"):
            del self.fields["eliminate_teams"]
        if len(self.rounds) < 2:
            del self.fields["all_rounds_count"]
            self.rounds = []
        for round_ in self.rounds:
            self.fields[f"share_{round_.pk}"] = forms.IntegerField(
                label=round_.name, required=False, min_value=0, max_value=100,
                initial=None if round_.weight is None else round(round_.weight * 100))

    def shares(self) -> list:
        """The boxes that say how much each round counts, out of 100."""
        return [self[f"share_{round_.pk}"] for round_ in self.rounds]

    def clean(self):
        cleaned = super().clean()
        shares = [cleaned.get(f"share_{round_.pk}") for round_ in self.rounds]
        if cleaned.get("all_rounds_count") and any(share is not None for share in shares) and not any(self[name].errors for name in self.fields):
            together = sum(share or 0 for share in shares)
            if None in shares or together != 100:
                raise forms.ValidationError(f"Together the rounds have to count 100. They count {together} now.")
        return cleaned

    def weights(self) -> dict:
        """{round: how much it counts, as a part of 1}, once all rounds count."""
        if not self.cleaned_data.get("all_rounds_count"):
            return {}
        shares = {round_: self.cleaned_data[f"share_{round_.pk}"] for round_ in self.rounds}
        return {round_: None if share is None else Decimal(share) / 100 for round_, share in shares.items()}


class ExtrasForm(forms.ModelForm):
    """What else can stand on the mark sheets of an event. Most do without it."""

    bands = LinesField(label="Names for good and bad marks", rows=4,
                       help_text='The best one first, each with the per cent of the marks that it takes: "Strong 85". The last one starts at 0.')
    red_flags = LinesField(label="Red flags that a judge can tick", required=False, rows=4, help_text="One on each line.")
    self_score_max = forms.IntegerField(
        label="The marks that a team would give itself, out of", min_value=1, max_value=1000, required=False,
        help_text="The judge asks the team and writes it down. Leave it empty if they don't ask.")
    recommendations = LinesField(label="What a judge can recommend in the last round", required=False, help_text="One on each line. They choose one of them.")

    class Meta:
        model = RubricSettings
        fields = ["bands", "red_flags", "self_score_max", "recommendations"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial["bands"] = [f"{band['name']} {band['min']:g}" for band in rubric.bands(self.instance.event)]

    def clean_bands(self) -> list[dict]:
        bands = []
        for line in self.cleaned_data["bands"]:
            parts = re.fullmatch(r"(.+?)\s+(\d+(?:\.\d+)?)\s*%?", line)
            if not parts:
                raise forms.ValidationError(f'"{line}" should look like "Strong 85".')
            bands.append({"name": parts[1], "min": float(parts[2])})
        bands.sort(key=lambda band: -band["min"])
        if not bands or bands[-1]["min"] != 0:
            raise forms.ValidationError("The last one has to start at 0.")
        return rubric.as_before(bands, self.instance.bands)


class JudgesForATeam(forms.RadioSelect):
    """How many judges a team gets. The numbers with which all the judges could work in groups are marked: static/css/ui.css shows
    the question about that only with one of them."""

    judges = 0

    def create_option(self, name, value, *args, **kwargs):
        option = super().create_option(name, value, *args, **kwargs)
        if in_groups_of(value, self.judges):
            option["attrs"]["data-groups"] = True
        return option


def in_groups_of(size: int, judges: int) -> bool:
    """Whether so many judges make two groups of this size or more."""
    return 1 < size <= judges // 2


def _whether_judges_change(where_to: str) -> forms.TypedChoiceField:
    return forms.TypedChoiceField(
        label="Do the judges change after a round?", coerce=lambda value: value == "True", widget=forms.RadioSelect, choices=[
            (False, with_a_line("No, the same ones all the time", "They see a team from the first round to the last.")),
            (True, with_a_line("Yes, other ones in every round", f"After a round they go on to {where_to}."))])


class ShareOutForm(forms.Form):
    """How many judges look at each team, and whether the judges stay together."""

    per_team = forms.TypedChoiceField(label="How many judges look at each team?", coerce=int, widget=JudgesForATeam)
    in_groups = forms.TypedChoiceField(
        label="Do the judges stay together?", required=False, coerce=lambda value: value == "True", empty_value=False, widget=forms.RadioSelect,
        choices=[(True, with_a_line("Yes, in groups", "A team shows its work once, to its whole group.")),
                 (False, with_a_line("No, they mix", "Every team gets other judges, so one strict judge decides less."))])
    judges_change = _whether_judges_change("other teams")
    every_round = forms.BooleanField(label="Do this for every round", required=False)
    afresh = forms.BooleanField(
        label="Start again", required=False, help_text="First all the judges give their teams back. Only those that they have begun with stay.")

    def __init__(self, *args, round_, judges: int, teams: int, rounds: int, given: bool, **kwargs):
        """judges, teams: how many there are for this round, with 0 teams while nobody knows yet. rounds: how many the event has.
        given: whether some judge has teams already."""
        super().__init__(*args, **kwargs)
        self.judges, per_team, event = judges, self.fields["per_team"], round_.event
        settings, many = rubric.settings_for(event), [*range(1, min(judges, 5)), judges]
        per_team.widget.judges = judges
        per_team.choices = [(n, _judges_and_teams(n, judges, teams)) for n in many]
        self.few_are_left = rubric.eliminating(event) and rubric.previous_round(round_) is not None
        per_team.initial = judges if self.few_are_left else max((n for n in many if n <= settings.judges_per_team), default=1)
        if self.few_are_left and judges > 1:
            per_team.help_text = "It is fairest when all the judges look at every team that is still in."
        self.initial |= {"in_groups": event.has("times"), "judges_change": settings.judges_change, "every_round": not rubric.eliminating(event)}
        for name, asked in (("in_groups", in_groups_of(2, judges)), ("judges_change", rounds > 1), ("every_round", rounds > 1), ("afresh", given)):
            if not asked:
                del self.fields[name]

    def clean(self):
        cleaned = super().clean()
        cleaned["in_groups"] = bool(cleaned.get("in_groups")) and in_groups_of(cleaned.get("per_team", 0), self.judges)
        return cleaned

    @property
    def settings(self) -> dict:
        """What the event remembers of these answers, by the names of its settings. How many judges look at the few teams of a last
        round says nothing about the other rounds."""
        kept = {} if self.few_are_left else {"judges_per_team": self.cleaned_data["per_team"]}
        return kept | {name: self.cleaned_data[name] for name in ("judges_change",) if name in self.fields}


def _judges_and_teams(per_team: int, judges: int, teams: int):
    """An answer to how many judges a team gets, with how many teams that makes for each of them."""
    name, each = f"All {judges}" if per_team == judges > 1 else per_team, teams * per_team / judges
    if not teams:
        return name
    many = max(round(each), 1)
    return with_a_line(name, f"{'' if each == many else 'About '}{counted(many, 'team')} each")


class PlanForm(forms.Form):
    """What the website should know before it makes a plan of who goes where (planner.py). It asks only what matters at this event."""

    per_team = forms.TypedChoiceField(label="How many judges look at each team?", coerce=int, widget=forms.RadioSelect)
    judges_change = _whether_judges_change("other teams, on the same floor")
    who_mentors = forms.ChoiceField(label="Who mentors the teams?", required=False, widget=forms.RadioSelect)
    most = forms.IntegerField(label="How many teams fit in a room?", min_value=1, max_value=999)
    keep = forms.MultipleChoiceField(
        label="What stays as it is?", required=False, widget=forms.CheckboxSelectMultiple,
        help_text="Untick what the website should give out again. What the judges have begun with always stays.")
    mix = forms.IntegerField(required=False, min_value=0, widget=forms.HiddenInput)

    def __init__(self, data=None, *, now):
        """now: the plan as it is before this one."""
        super().__init__(data)
        self.now, self.judges = now, now.event.jobs.judges().active().count() if now.rounds else 0
        mentors, given_out = now.event.jobs.mentors().active().count(), now.given_out
        self._ask_about_judges()
        self._ask_who_mentors(mentors, given_out[MENTORS])
        without = [room.name for room in now.rooms if room.capacity is None]
        if without:
            self.fields["most"].help_text = f"For {_a_few(without)}, which {'has' if len(without) == 1 else 'have'} no number yet."
            self.fields["most"].initial = self._usual_size()
        else:
            del self.fields["most"]
        self.fields["keep"].choices = [
            (what, with_a_line(name, f"{counted(given_out[what], 'team has', 'teams have')} {one}"))
            for what, name, one in ((ROOMS, "The rooms", "a room"), (MENTORS, "The mentors", "a mentor"), (JUDGES, "The judges", "judges"))
            if given_out[what]]
        self.fields["keep"].initial = [what for what, _ in self.fields["keep"].choices]
        if not self.fields["keep"].choices:
            del self.fields["keep"]

    def _ask_about_judges(self) -> None:
        if self.judges:
            many = range(1, min(self.judges, 5) + 1)
            self.fields["per_team"].choices = [(n, _judges_and_teams(n, self.judges, len(self.now.teams))) for n in many]
            self.fields["per_team"].initial = min(self.now.per_team, self.judges)
        else:
            del self.fields["per_team"]
        if self.judges and len(self.now.rounds) > 1:
            self.fields["judges_change"].initial = self.now.judges_change
        else:
            del self.fields["judges_change"]

    def _ask_who_mentors(self, mentors, given_out) -> None:
        if not self.now.event.has("mentors") or not (mentors or self.judges):
            del self.fields["who_mentors"]
            return
        def about(people) -> str:
            return f"{counted(people, 'person', 'people')}, about {counted(max(round(len(self.now.teams) / people), 1), 'team')} each."
        choices = [(MENTORS, with_a_line("The mentors", about(mentors)))] if mentors else []
        if self.judges:
            choices.append((JUDGES, with_a_line("The judges", f"{about(self.judges)} Nobody judges a team that they mentor.")))
        choices.append(("", with_a_line("Leave that as it is", f"{counted(given_out, 'team has', 'teams have')} a mentor.") if given_out else
                        with_a_line("Nobody for now", "You can add mentors later.")))
        self.fields["who_mentors"].choices, self.fields["who_mentors"].initial = choices, choices[0][0]

    def _usual_size(self) -> int:
        """How many teams fit in most of the other rooms, or how many it takes in each room for all the teams."""
        known = Counter(room.capacity for room in self.now.rooms if room.capacity is not None)
        return known.most_common(1)[0][0] if known else ceil(len(self.now.teams) / len(self.now.rooms))

    @property
    def answers_for_the_rest(self) -> list[tuple[str, str]]:
        """What to answer so that only what is missing is given out. Where nobody mentors so far, that stays so."""
        found = {name: field.initial for name, field in self.fields.items() if name != "mix"}
        if not self.now.given_out[MENTORS]:
            found.pop("who_mentors", None)
        return [(name, one) for name, value in found.items() for one in (value if isinstance(value, list) else [value])]

    @property
    def answers(self) -> list[tuple[str, str]]:
        """[(a box, what was answered in it)], to ask for the same plan again. mix is not among them."""
        return [(name, value) for name in self.fields if name != "mix" for value in self.data.getlist(name)]

    def wishes(self) -> Wishes:
        chosen = self.cleaned_data
        return Wishes(per_team=chosen.get("per_team") or self.now.per_team, judges_change=chosen.get("judges_change", self.now.judges_change),
                      who_mentors=chosen.get("who_mentors", ""), keep=frozenset(chosen.get("keep", ())), most=chosen.get("most"),
                      mix=chosen["mix"] or 0)


def _a_few(names) -> str:
    """"R101 and R102", or "R101, R102, R103 and 9 more"."""
    return get_text_list(names if len(names) < 5 else [*names[:3], f"{len(names) - 3} more"], "and")


class AwayForm(forms.Form):
    """A judge can't come: when, and who marks their teams instead."""

    SHARED, NOBODY = "shared", "nobody"

    when = forms.ModelChoiceField(label="When can't they come?", queryset=None, required=False, empty_label="In every round")
    to = forms.ChoiceField(label="Who marks their teams instead?")

    def __init__(self, *args, judge, rounds: list, others: list, in_a_group: bool, **kwargs):
        """rounds: the ones in which they have teams to mark. others: [(a judge who could take one of these, how many teams they
        have)]. in_a_group: their teams have other judges, who stay together."""
        super().__init__(*args, **kwargs)
        self.rounds, self.others = rounds, {str(other.pk): other for other, _ in others}
        self.fields["when"].queryset = judge.event.rounds.filter(pk__in=[round_.pk for round_ in rounds])
        self.fields["when"].label_from_instance = lambda round_: f"Only in {round_.name}"
        self.fields["when"].is_needed = True
        nobody = (self.NOBODY, "Nobody: one judge fewer")
        self.fields["to"].choices = [nobody] if not others else [
            (self.SHARED, "The other judges share them"), nobody,
            ("One judge gets them all", [(other.pk, f"{other} ({counted(many, 'team')} now)") for other, many in others])]
        self.initial["to"] = self.NOBODY if in_a_group else self.SHARED
        if len(rounds) < 2:
            del self.fields["when"]

    def chosen(self) -> tuple[list, list | None]:
        """(the rounds, who can get the teams), as allocation.pass_on takes them."""
        when, to = self.cleaned_data.get("when"), self.cleaned_data["to"]
        return [when] if when else self.rounds, None if to == self.SHARED else [] if to == self.NOBODY else [self.others[to]]


# --- For the judges, and for those who may change marks -----------------------------------------------


class MarksForm(forms.Form):
    def __init__(self, *args, criteria, scores, assignment, extras=None, **kwargs):
        """scores: {criterion id: Score}. extras: {"prompts": [...], "red_flags": [...], "self_score_max": N,
        "recommendations": [...] (final round), "allow_override": bool}. Without extras the form has just the star
        ratings and remarks. Judges give 1 to 5 stars per criterion; the marks are worked out on the server."""
        super().__init__(*args, **kwargs)
        self.criteria = list(criteria)
        self.scores = scores
        self.extras = extras or {}
        for c in self.criteria:
            given = scores.get(c.pk)
            self.fields[f"c_{c.pk}"] = forms.TypedChoiceField(
                label=c.label, help_text=c.description, required=False, coerce=int, empty_value=None,
                choices=[(n, counted(n, "star")) for n in range(1, STAR_SCALE + 1)],
                initial=given.rating if given else None, widget=forms.RadioSelect,
                error_messages={"invalid_choice": f"Choose from 1 to {STAR_SCALE} stars."},
            )
        self.fields["remarks"] = forms.CharField(
            label="Remarks", required=False, max_length=2000, initial=assignment.remarks,
            widget=forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        )
        x = self.extras
        self.prompts = list(x.get("prompts") or [])
        for i, prompt in enumerate(self.prompts):
            self.fields[f"comment_{i}"] = forms.CharField(
                label=prompt, required=False, max_length=1000, initial=(assignment.comments or {}).get(prompt, ""),
                widget=forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            )
        if x.get("red_flags"):
            self.fields["red_flags"] = forms.MultipleChoiceField(
                label="Red flags", required=False, choices=[(f, f) for f in x["red_flags"]],
                initial=assignment.red_flags or [], widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
            )
        if x.get("self_score_max"):
            self.fields["self_score"] = forms.DecimalField(
                label=f"The marks that the team would give itself (out of {x['self_score_max']})", required=False, min_value=0,
                max_value=x["self_score_max"], decimal_places=2, max_digits=6, initial=assignment.self_score,
                widget=forms.NumberInput(attrs={"class": "form-control", "style": "max-width:8rem"}),
            )
        if x.get("recommendations"):
            self.fields["recommendation"] = forms.ChoiceField(
                label="What do you recommend?", required=False, initial=assignment.recommendation,
                choices=[("", "—")] + [(r, r) for r in x["recommendations"]], widget=forms.Select(attrs={"class": "form-select"}),
            )
        if x.get("allow_override"):
            self.fields["advance_anyway"] = forms.BooleanField(
                label="Let this team go on anyway (for example, because it changed its idea well)", required=False,
                initial=assignment.advance_anyway,
            )

    def comment_rows(self):
        return [self[f"comment_{i}"] for i in range(len(self.prompts))]

    def extra_values(self):
        d = self.cleaned_data
        out = {"comments": {p: (d.get(f"comment_{i}") or "").strip() for i, p in enumerate(self.prompts)}}
        for key in ("red_flags", "self_score", "recommendation", "advance_anyway"):
            if key in self.fields:
                out[key] = d.get(key)
        return out

    def rows(self):
        """Per criterion: the criterion, its field, the stars chosen (1-5 or None), what each star count is worth, the
        marks now showing and the stored score (whose marks may predate star ratings)."""
        out = []
        for c in self.criteria:
            field = self[f"c_{c.pk}"]
            try:
                chosen = int(field.value())
            except (TypeError, ValueError):
                chosen = None
            if chosen not in range(1, STAR_SCALE + 1):
                chosen = None
            score = self.scores.get(c.pk)
            stars = [(n, plain_number(marks_for_rating(n, c.max_marks))) for n in range(1, STAR_SCALE + 1)]
            shown = stars[chosen - 1][1] if chosen else (plain_number(score.marks) if score else None)
            out.append({"criterion": c, "field": field, "chosen": chosen, "stars": stars, "marks": shown,
                        "max": plain_number(c.max_marks), "score": score,
                        "typed_marks": bool(score and score.rating is None and not chosen)})
        return out

    def ratings(self):
        return {c: self.cleaned_data.get(f"c_{c.pk}") for c in self.criteria}

    def require_all(self):
        """Before submitting, every criterion needs stars (or marks it already has). Unrated never means zero."""
        missing = [c for c in self.criteria if self.cleaned_data.get(f"c_{c.pk}") is None and c.pk not in self.scores]
        for c in missing:
            self.add_error(f"c_{c.pk}", "Choose stars before submitting.")
        return not missing


class ChangeMarksForm(MarksForm):
    """MarksForm plus a required reason (for admins, and organisers who may change marks)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["reason"] = forms.CharField(
            label="Reason (recorded, and shown in the marks Excel)", max_length=500,
            widget=forms.TextInput(attrs={"class": "form-control"}),
        )
