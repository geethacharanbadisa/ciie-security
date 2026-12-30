"""The boxes about teams: where somebody starts one and names the people in it, and where the organisers say how teams work."""

import csv
from collections import Counter

from django import forms
from django.db.models import Count

from events.fields import MomentInput, with_a_line
from ops.words import counted
from people.fields import LinesField
from people.finder import id_or_email
from people.models import Person
from spreadsheets.reading import plain

from .looking import can_ask
from .models import LINKS, Problem, Room, Team, TeamRules, clean_room_code, clean_team_number, parse_room_code, shorter, title_and_more
from .selectors import by_floor, categories_of, category_by, category_names, find_team, links_asked, rules_of, teams_in_order

LARGEST_TEAM = 20
LONGEST_LINK = Team._meta.get_field("link").max_length


class TeammateForm(forms.Form):
    """One teammate: their KL ID or email, and their name in case they are new to the website."""

    who = forms.CharField(label="KL ID or email", max_length=254)
    name = forms.CharField(label="Name, if they are new here", max_length=150, required=False)

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        who, name = self.fields["who"], self.fields["name"]
        if event.needs_kl_ids:
            who.label = "KL ID"
        who.error_messages["required"] = f"Give their {who.label}."
        who.widget.attrs.update(autocomplete="off", autocapitalize="off", spellcheck="false")
        name.widget.attrs["autocomplete"] = "off"

    def clean_who(self):
        return id_or_email(self.cleaned_data["who"])

    @property
    def teammate(self) -> dict:
        """The person, as teams.signup takes them; nothing for a line that was left empty."""
        return {**self.cleaned_data["who"], "name": self.cleaned_data["name"]} if self.cleaned_data else {}

    def show(self, problem) -> None:
        """Show what a TeamError says next to the box it is about."""
        self.add_error(problem.box or "who", str(problem))


class NewTeamForm(forms.Form):
    """A team and its people, as its leader types them."""

    name = forms.CharField(label="Name of your team", max_length=150)

    def __init__(self, data=None, *, event, **kwargs):
        super().__init__(data, prefix="team", **kwargs)
        rules = rules_of(event)
        self.low, self.size = rules.smallest, rules.size
        self.most = rules.largest - 1  # the leader is in the team too
        lines = forms.formset_factory(TeammateForm, extra=min(max(self.low - 1, 1), self.most), max_num=self.most, absolute_max=self.most)
        self.lines = lines(data, prefix="mates", form_kwargs={"event": event})

    @property
    def how_many(self) -> str:
        return f"A team has {self.size} people, with you."

    def is_valid(self):
        return all([super().is_valid(), self.lines.is_valid()])

    @property
    def teammates(self) -> list[dict]:
        return [line.teammate for line in self._named]

    @property
    def _named(self) -> list[TeammateForm]:
        return [line for line in self.lines if line.teammate]

    def show(self, problem) -> None:
        """Show what a TeamError says next to the boxes it is about."""
        named = self._named
        for n, wrong in problem.lines.items():
            named[n].show(wrong)
        if not problem.lines:
            self.add_error(problem.box if problem.box in self.fields else None, str(problem))


class SignUpTeamForm(NewTeamForm):
    """The same for someone who signs up. They may come without a team too, unless everybody here comes alone."""

    lead = forms.ChoiceField(label="Do you have a team?", widget=forms.RadioSelect)
    field_order = ["lead", "name"]

    def __init__(self, data=None, *, event, **kwargs):
        super().__init__(data, event=event, **kwargs)
        later = "Then your leader adds you, or you find a team here." if can_ask(event) else "A leader can add you, or you start a team later."
        self.fields["lead"].choices = [
            ("yes", with_a_line("I lead a team", "Name it and add your teammates. They get a place too, and an email.")),
            ("no", with_a_line("Not yet, or I don't lead it", f"You get a place on your own. {later}")),
        ]
        if not self.most:
            del self.fields["lead"]
        if self.alone:
            self.fields["name"].required = False

    @property
    def alone(self) -> bool:
        return "lead" in self.fields and self["lead"].value() == "no"

    def is_valid(self):
        return forms.Form.is_valid(self) if self.alone else super().is_valid()


class WhichTeamForm(forms.Form):
    """Where some people go: a team that is here already, or a new one."""

    team = forms.ChoiceField(label="A team that is here already", required=False)
    new_name = forms.CharField(label="Or a new team with this name", max_length=150, required=False)

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        self.teams = {str(team.pk): team for team in teams_in_order(event)}
        self.fields["team"].choices = [("", "Choose a team"), *((pk, self._label(team)) for pk, team in self.teams.items())]
        self.fields["new_name"].widget.attrs["autocomplete"] = "off"
        for field in self.fields.values():
            field.is_needed = True
        if not self.teams:
            del self.fields["team"]
            self.fields["new_name"].label = "Name of the new team"

    @staticmethod
    def _label(team) -> str:
        return f"{team.name} ({counted(team.size, 'person', 'people')})"

    @property
    def team_chosen(self):
        return self.teams.get(self.cleaned_data.get("team"))

    def show(self, problem) -> None:
        """Show what a TeamError says, next to the box it is about."""
        self.add_error("new_name" if problem.box == "name" else None, str(problem))


def _which_category(names, given, **how) -> forms.ChoiceField:
    """One of these names. given: the one that it is now, in whatever way it is spelled."""
    given = next((name for name in names if plain(name) == plain(given)), given)
    choices = [(name, name or "Choose one") for name in dict.fromkeys(["", *names, given])]
    return forms.ChoiceField(label="Category", choices=choices, initial=given, **how)


class IdeaForm(forms.ModelForm):
    """What a team wants to do, as somebody in it writes it down."""

    project_description = forms.CharField(
        label="What is it about?", max_length=5000, required=False, widget=forms.Textarea(attrs={"rows": 6}),
        help_text="A few sentences are enough: what the problem is, and how you solve it.")

    class Meta:
        model = Team
        fields = ["project_title", "category", "project_description", *LINKS]
        labels = {"link": "Link to your slides", "code_link": "Link to your code", "video_link": "Link to a short video"}
        help_texts = {
            "category": "The one that fits best.",
            "link": "Put them on Google Drive or another website. Share them with “Anyone with the link”, or the judges can't open them.",
            "code_link": "On GitHub or somewhere like it. It has to be open to everyone, or the judges can't see it.",
            "video_link": "On YouTube or Google Drive. Two minutes that show how it works are enough.",
        }
        widgets = dict.fromkeys(LINKS, forms.URLInput(attrs={"placeholder": "https://"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        title = self.fields["project_title"]
        title.label, title.required = f"Name of your {self.instance.event.idea_word}", True
        asked = links_asked(self.instance.event)
        for name in LINKS:
            if name in asked:
                self.fields[name].assume_scheme = "https"  # for whoever types github.com/our-team
            else:
                del self.fields[name]
        self.pick_a_category(category_names(self.instance.event))
        self.more_links = self._ask_for_more_links()

    def pick_a_category(self, names) -> None:
        """One of these. Another one that an organiser or a sheet gave the team stays to choose from. Nobody is asked without any names, or
        where the problem of the team says it."""
        if not names or category_by(self.instance.event, self.instance.problem):
            del self.fields["category"]
        else:
            self.fields["category"] = _which_category(names, self.instance.category, help_text=self.fields["category"].help_text)
            self.initial["category"] = self.fields["category"].initial

    def _ask_for_more_links(self) -> dict[str, str]:
        """{a box: what the link in it is of} for each of the others that this event asks for. One that the team gave stays to be changed
        when nobody asks for it any more."""
        given = dict(self.instance.more_links)
        boxes = {f"more_{plain(name).replace(' ', '_')}": name for name in dict.fromkeys([*rules_of(self.instance.event).more_links, *given])}
        for box, name in boxes.items():
            self.fields[box] = forms.URLField(label=name, max_length=LONGEST_LINK, required=False, assume_scheme="https", initial=given.get(name),
                                              widget=forms.URLInput(attrs={"placeholder": "https://"}))
        return boxes

    @property
    def idea(self) -> dict:
        """The answers, as teams.ideas takes them."""
        given = self.cleaned_data
        return {
            "title": given["project_title"], "words": given["project_description"], "links": {name: given[name] for name in LINKS if name in given},
            "more_links": {name: given[box] for box, name in self.more_links.items()},
        }

    @property
    def category(self) -> str:
        """The one that was picked, or the one that the team has where nobody is asked."""
        return self.cleaned_data.get("category", self.instance.category)


class AskForm(forms.Form):
    """What somebody says to a team that they would like to join."""

    words = forms.CharField(
        label="Say something about yourself", max_length=300, required=False, widget=forms.Textarea(attrs={"rows": 3}),
        help_text="For example: I know Python, and I like to explain things.")


class LookingForm(forms.ModelForm):
    """Whether others can ask to join a team, and who it looks for."""

    class Meta:
        model = Team
        fields = ["takes_people", "looks_for"]
        labels = {"takes_people": "Others can ask to join", "looks_for": "Who are you looking for?"}
        help_texts = {"takes_people": "You say yes or no to everyone who asks.", "looks_for": "For example: somebody who can design. Everyone without a team can read it."}


# --- For the organisers -------------------------------------------------------------------------


class NewEmptyTeamForm(forms.Form):
    """The name of a team that an organiser makes. The people in it are ticked on the same page."""

    name = forms.CharField(label="Name of the team", max_length=150)


class TeamForm(forms.ModelForm):
    """A team, without the people in it and what they work on. What the event doesn't have isn't asked."""

    class Meta:
        model = Team
        fields = ["name", "number", "room", "mentor", "mentor_name"]
        labels = {"name": "Name", "number": "Number", "mentor": "Mentor (a faculty member of this event)",
                  "mentor_name": "Or a mentor without an account"}
        help_texts = {"number": "Each team has its own. Leave it empty when your teams have no numbers."}

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.event = event
        if event.has("rooms"):
            self.fields["room"].queryset = event.rooms.all()
        else:
            del self.fields["room"]
        if event.has("mentors"):
            self.fields["mentor"].queryset = Person.objects.filter(pk__in=event.jobs.faculty().values("person")).order_by("full_name")
            self.fields["mentor"].help_text = ("This gives them the mentor's job, and they can never be allocated to judge this team. "
                                               "Someone who isn't in the list is added under Who does what first.")
        else:
            del self.fields["mentor"], self.fields["mentor_name"]

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if find_team(self.instance.event, name) not in (None, self.instance):
            raise forms.ValidationError("Another team already has this name.")
        return name

    def clean_number(self):
        number = clean_team_number(self.cleaned_data.get("number"))
        if number and self.instance.event.teams.filter(number=number).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Another team already has this number.")
        return number


class TeamWorkForm(IdeaForm):
    """What a team works on, as an organiser writes it down. They can give it any problem, even a full one."""

    class Meta(IdeaForm.Meta):
        fields = ["problem", *IdeaForm.Meta.fields]
        labels = {"problem": "Problem statement", "link": "Link to the slides", "code_link": "Link to the code", "video_link": "Link to the video"}
        help_texts = {"problem": "", "category": "If you sort the teams, such as into Health and Farming."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        event, title = self.instance.event, self.fields["project_title"]
        title.label, title.required = f"Name of the {event.idea_word}", False
        self.fields["project_description"].help_text = ""
        if event.has("problems"):
            self.fields["problem"].queryset, self.fields["problem"].empty_label = event.problems.all(), "None yet"
        else:
            del self.fields["problem"]

    def pick_a_category(self, names) -> None:
        """An organiser can type a new one, and can leave it empty."""
        if names:
            words = "A problem statement brings its own category along." if self.instance.event.has("problems") else ""
            self.fields["category"] = _which_category(names, self.instance.category, required=False, help_text=words)
            self.initial["category"] = self.fields["category"].initial

    @property
    def work(self) -> dict:
        """The answers, as teams.ideas.change_work takes them."""
        return {"problem": self.cleaned_data.get("problem", self.instance.problem), "category": self.category, **self.idea}


class RoomForm(forms.ModelForm):
    """A room is known by its number: the block and the floor are read from it."""

    class Meta:
        model = Room
        fields = ["name", "capacity"]
        labels = {"capacity": "How many teams fit?"}
        help_texts = {"capacity": "Empty: as many as like. 0: no team goes there."}

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.event = event

    def clean_name(self):
        name = clean_room_code(self.cleaned_data["name"])
        if not parse_room_code(name):
            raise forms.ValidationError("Use a room number like L502: the block letters, then the floor, then the two-digit room.")
        if self.instance.event.rooms.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(f"There is already a room {name} in this event.")
        return name


class RoomSizesForm(forms.Form):
    """How many teams fit in each room of an event, with a box for every room."""

    def __init__(self, *args, rooms, **kwargs):
        """rooms: each with .taken, so many teams are there now."""
        super().__init__(*args, **kwargs)
        self.rooms = {f"room_{room.pk}": room for room in rooms}
        for name, room in self.rooms.items():
            self.fields[name] = forms.IntegerField(label=room.name, required=False, min_value=0, max_value=999, initial=room.capacity)
            self.fields[name].widget.attrs |= {"inputmode": "numeric", "data-taken": room.taken}

    def floors(self) -> list[tuple[str, list[tuple]]]:
        """[(a floor, [(a room, its box)])]"""
        boxes = {room: self[name] for name, room in self.rooms.items()}
        return [(floor, [(room, boxes[room]) for room in rooms]) for floor, rooms in by_floor(boxes)]

    @property
    def sizes(self) -> dict[Room, int | None]:
        return {room: self.cleaned_data[name] for name, room in self.rooms.items()}


class WhichRoomForm(forms.Form):
    """Where some teams go: one of the rooms, or none."""

    room = forms.ChoiceField(label="Which room?")

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        self.rooms = {str(room.pk): room for room in event.rooms.annotate(taken=Count("teams")).order_by("block", "floor", "name")}
        self.fields["room"].choices = [("", "Choose a room"), *((pk, self._label(room)) for pk, room in self.rooms.items()), ("none", "No room")]

    @staticmethod
    def _label(room) -> str:
        most = "" if room.capacity is None else f" of {room.capacity}"
        return f"{room} ({room.taken}{most} {'team' if (room.taken if room.capacity is None else room.capacity) == 1 else 'teams'})"

    @property
    def room_chosen(self) -> Room | None:
        return self.rooms.get(self.cleaned_data["room"])


class WhichCategoryForm(forms.Form):
    """What some teams belong to: a category that is there already, a new one, or none."""

    category = forms.ChoiceField(label="Which category?", required=False)
    new = forms.CharField(label="Or a new one", max_length=Team._meta.get_field("category").max_length, required=False)

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        there = categories_of(event)
        self.fields["category"].choices = [("", "Choose one"), *((name, f"{name} ({counted(len(teams), 'team')})") for name, teams in there.items()),
                                           ("none", "No category")]
        self.fields["new"].widget.attrs["autocomplete"] = "off"
        for field in self.fields.values():
            field.is_needed = True
        if not there:
            del self.fields["category"]
            self.fields["new"].label, self.fields["new"].help_text = "Name of the category", "For example Health or Farming."

    def clean(self):
        given = super().clean()
        if not (given.get("category") or given.get("new")):
            raise forms.ValidationError("Choose a category, or type a new one.")
        return given

    @property
    def chosen(self) -> str:
        given = self.cleaned_data
        return " ".join(given["new"].split()) or ("" if given["category"] == "none" else given["category"])


class TeamSizeForm(forms.ModelForm):
    """How big a team is. It is a part of the page Who can come."""

    smallest = forms.IntegerField(label="Smallest team", min_value=1, max_value=LARGEST_TEAM, help_text="1 if someone may come alone.")
    largest = forms.IntegerField(label="Largest team", min_value=1, max_value=LARGEST_TEAM, help_text="Everyone in the team, with its leader.")

    class Meta:
        model = TeamRules
        fields = ["smallest", "largest"]

    def clean(self):
        smallest, largest = self.cleaned_data.get("smallest"), self.cleaned_data.get("largest")
        if smallest and largest and largest < smallest:
            self.add_error("largest", "The largest team can't be smaller than the smallest.")
        return self.cleaned_data


def _yes_or_no(label, help_text) -> forms.TypedChoiceField:
    return forms.TypedChoiceField(label=label, help_text=help_text, coerce=lambda value: value == "True", choices=[(True, "Yes"), (False, "No")],
                                  widget=forms.RadioSelect)


class TeamRulesForm(TeamSizeForm):
    """Everything about how teams work at an event. What doesn't mean anything there isn't asked."""

    MOST_LINKS, LONGEST_NAME = 10, 60  # of the links that only this event asks for

    has_problems = _yes_or_no("Does each team pick a problem statement?", "From a list that you make.")
    by_category = _yes_or_no("Is each team in a category?", "Such as Health or Farming. The marks show who is best in each one.")
    categories = LinesField(label="The categories", required=False, max_length=6000, rows=5,
                            help_text="One on each line. You can type them here, or bring them in from the file.")
    more_links = LinesField(label="Other links, such as to a website or to photos", required=False, max_length=1000, help_text=(
        "One on each line, for example: Website, Photos, Instagram. Each team gets a box for each one, and can leave it empty. "
        "For photos, videos and files they give a link, such as to Google Drive."))

    class Meta(TeamSizeForm.Meta):
        fields = ["smallest", "largest", "people_make_teams", "people_can_ask", "has_problems", "problems_from", "by_category", "categories",
                  "ideas_until", "asks_for_code", "asks_for_video", "more_links"]
        labels = {
            "people_make_teams": "People make their own teams", "people_can_ask": "People without a team can ask to join one",
            "problems_from": "Teams see them from", "ideas_until": "The last moment for the teams", "asks_for_code": "A link to their code",
            "asks_for_video": "A link to a short video",
        }
        help_texts = {
            "people_make_teams": "Off: only the organisers put people in teams. Once the judges have theirs, nobody starts or leaves one any more.",
            "people_can_ask": "They see the teams that have room, and the leader says yes or no.",
            "problems_from": "Empty: right away. Until then only the organisers see them.",
            "ideas_until": "Until then they can pick, send in and change things. Empty: until the event is over. The organisers always can.",
        }
        widgets = {"problems_from": MomentInput, "ideas_until": MomentInput}

    def __init__(self, *args, may_lock: bool, **kwargs):
        super().__init__(*args, **kwargs)
        event = self.instance.event
        self.initial["has_problems"] = event.has("problems")
        if not may_lock:
            del self.fields["people_make_teams"]
        if not event.has("ideas"):
            del self.fields["asks_for_code"], self.fields["asks_for_video"], self.fields["more_links"]

    def clean_categories(self) -> list[str]:
        """Each of them once, as it was typed first. One that a problem is in can't go."""
        names = _each_once(self.cleaned_data["categories"], Team._meta.get_field("category").max_length)
        problems = Counter(plain(category) for category in self.instance.event.problems.exclude(category="").values_list("category", flat=True))
        for name in self.instance.categories:
            if (many := problems[plain(name)]) and plain(name) not in map(plain, names):
                many = counted(many, "problem statement is", "problem statements are")
                raise forms.ValidationError(f"“{name}” has to stay, because {many} in it.")
        return names

    def clean_more_links(self) -> list[str]:
        names = _each_once(self.cleaned_data["more_links"], self.LONGEST_NAME)
        if len(names) > self.MOST_LINKS:
            raise forms.ValidationError(f"{self.MOST_LINKS} are the most.")
        if there := [name for name in names if plain(name) in map(plain, LINKS.values())]:
            raise forms.ValidationError(f"There is a box for “{there[0]}” already.")
        return names

    def clean(self):
        starts, ends = self.cleaned_data.get("problems_from"), self.cleaned_data.get("ideas_until")
        if starts and starts >= (ends or self.instance.event.ends_at):
            self.add_error("problems_from", "Teams need some time to pick one before the last moment.")
        return super().clean()

    @property
    def answers(self) -> dict:
        """As teams.ideas.ask_for takes them."""
        given = dict(self.cleaned_data)
        return {"problems": given.pop("has_problems"), **given}


def _each_once(lines, most) -> list[str]:
    """Names that were typed below each other. most: how many letters each of them can have."""
    names = {}
    for line in filter(plain, lines):
        names.setdefault(plain(line), " ".join(line.split()))
    if too_long := [name for name in names.values() if len(name) > most]:
        raise forms.ValidationError(f"“{shorter(too_long[0], 40)}” is too long: {most} letters are the most.")
    return list(names.values())


class ProblemForm(forms.ModelForm):
    class Meta:
        model = Problem
        fields = ["title", "category", "details", "most_teams"]
        labels = {"title": "The problem statement", "details": "More about it", "most_teams": "How many teams can pick it?"}
        help_texts = {"title": "In one line.", "category": "The teams that pick it are in this category too.",
                      "details": "What teams need to know to start.", "most_teams": "Empty: as many as like."}
        widgets = {"details": forms.Textarea(attrs={"rows": 6})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if names := category_names(self.instance.event):
            self.fields["category"] = _which_category(names, self.instance.category, required=False, help_text=self.fields["category"].help_text)
            self.initial["category"] = self.fields["category"].initial
        else:
            del self.fields["category"]

    def clean_most_teams(self):
        most = self.cleaned_data["most_teams"]
        if most == 0:
            raise forms.ValidationError("At least 1, or leave it empty.")
        return most


class ProblemsForm(forms.Form):
    """A whole list of problems at once."""

    category = forms.ChoiceField(required=False)
    lines = forms.CharField(label="The problem statements", widget=forms.Textarea(attrs={"rows": 10}),
                            help_text="One on each line. You can also copy two columns from Excel: the problem statement, and more about it.")

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        if names := category_names(event):
            self.fields["category"] = _which_category(names, "", required=False, help_text="For all of these.")
        else:
            del self.fields["category"]

    def clean_lines(self) -> list[tuple[str, str]]:
        """[(title, more words)], as teams.ideas takes them."""
        text = self.cleaned_data["lines"]
        # Excel copies cells with a tab between them, and puts quotes around one that has lines of its own.
        rows = csv.reader(text.splitlines(keepends=True), delimiter="\t") if "\t" in text else ([line] for line in text.splitlines())
        problems = [self._problem([cell.strip() for cell in row]) for row in rows]
        return [problem for problem in problems if problem[0]]

    @staticmethod
    def _problem(cells) -> tuple[str, str]:
        if len(cells) > 1 and cells[0].strip(".)").isdigit():
            cells = cells[1:]  # a column that only counts
        words, *more = [*filter(None, cells)] or [""]
        title, whole = title_and_more(words)
        return title, "\n".join([*filter(None, [whole]), *more])
