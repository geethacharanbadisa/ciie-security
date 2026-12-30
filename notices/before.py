"""The ready-made letters before an event."""

from collections import defaultdict
from datetime import time, timedelta
from functools import cached_property
from math import ceil

from django.db.models import Min
from django.urls import reverse
from django.utils import timezone
from django.utils.text import capfirst, get_text_list

from access.models import EventJob
from events.notify import when_and_where
from events.selectors import everyone_to_tell
from helpdesk.selectors import ANSWERS
from judging.rubric import sheets_of
from mailer.letters import Button, Facts
from mailer.selectors import for_many_a_day
from ops.moments import CLOCK, in_words
from ops.words import counted
from people.models import Person
from programme.selectors import plan_of
from registrations.answers import unanswered
from registrations.models import Registration
from registrations.notify import about_the_team, added_letter, own_page, tell_all_added, their_questions, times_of_round, way_in
from registrations.selectors import everyone_at, why_they_stay
from teams.looking import can_ask
from teams.selectors import fetch_people, locked_reason, mentored_teams, not_in_a_team, rules_of, teams_with_people, who_speaks_for, work_of
from times.selectors import next_time, round_to_plan, times_in, times_of_each

from .letter import Addressee, Letter, at, day, in_short, named, today

Job = EventJob.Job
EVENING = time(17)  # when a reminder goes out by itself
PICK = "pick a problem statement"
CALLS = ("Calls for help", "You see every team that calls for help, in any room. Say that you are coming, and go there.")  # for whoever was picked


def _with_their_teams(places) -> list[Registration]:
    """These places, with everyone who is in one of their teams, and whether they came, looked up at once."""
    places = list(places.prefetch_related("presences"))
    fetch_people([place.team for place in places if place.is_in_a_team])
    return places


class Added(Letter):
    """For whoever got a place while the event was a draft, or from a sheet, and never got an email about it."""

    key, name, button = "added", "You've been added", "Tell them"

    def is_for_now(self):
        return not self.event.is_over and not self.event.is_hackathon  # that one has a page for its invites

    def everyone(self):
        heard = self.event.emails.filter(about__in=["invite", "login"]).values("person")
        places = everyone_at(self.event).filter(source=Registration.Source.IMPORT, added_email_at=None).exclude(person__in=heard)
        return [Addressee(place.person, place) for place in _with_their_teams(places)]

    def says(self, n):
        return f"{counted(n, "person hasn't", "people haven't")} heard that they have a place."

    def subject(self, to):
        return added_letter(to.place)[0]

    def parts(self, to):
        return added_letter(to.place)[1]

    def send(self, people, note=""):
        return tell_all_added([to.place for to in people], note)


class Jobs(Letter):
    """What everyone who helps does there. It can go out again once somebody has other teams or rooms, or a round another time."""

    key, name, button = "jobs", "What you do at the event", "Tell them"

    def is_for_now(self):
        return not self.event.is_over

    def everyone(self):
        return [Addressee(person, about=does, version=in_short(*does)) for person, does in what_they_do(self.event).items()]

    def says(self, n):
        return f"{counted(n, "person who helps hasn't", "people who help haven't")} heard what they do here, or what is new about it."

    def subject(self, to):
        return f"What you do at {self.event.title}"

    def parts(self, to):
        return [f"Thank you for helping at {self.event.title}. This is what you do there:", Facts([*to.about, *when_and_where(self.event)]),
                Button("My events", way_in(to.person, reverse("my_events"))), "Can't do it? Then please tell the organisers soon."]


def what_they_do(event) -> dict[Person, list[tuple[str, str]]]:
    """{who helps at the event: [(a word for it, what it is)]}: their jobs, and the teams or the rooms that go with them."""
    names, details, mentored, to_mark = defaultdict(list), defaultdict(list), mentored_teams(event), _teams_to_mark(event)
    for job in event.jobs.active().select_related("person").prefetch_related("rooms"):
        names[job.person].append(f"{'an' if job.job == Job.ORGANISER else 'a'} {job.get_job_display().lower()}")
        if job.job == Job.JUDGE:
            details[job.person] += to_mark[job.pk]
        elif job.job == Job.MENTOR and job.person_id in mentored:
            details[job.person].append(("The teams you help", named(mentored[job.person_id])))
        elif job.job == Job.VOLUNTEER and event.has("rooms") and job.rooms.all():
            details[job.person].append(("Your rooms", ", ".join(room.name for room in job.rooms.all())))
        if job.job != Job.ORGANISER and event.has("help") and job.allows(ANSWERS) and CALLS not in details[job.person]:
            details[job.person].append(CALLS)
    return {person: [("You are", get_text_list(theirs, "and")), *details[person]] for person, theirs in names.items()}


def _teams_to_mark(event) -> dict[int, list[tuple[str, str]]]:
    """{the job of a judge: [(a round, when it is and which teams they mark in it)]}"""
    found = defaultdict(list)
    for round_ in event.rounds.all() if event.has("judges") else []:
        teams = defaultdict(list)
        for sheet in sheets_of(round_).select_related("team"):
            teams[sheet.faculty_id].append(sheet.team)
        when = f"{times_of_round(round_)}: " if round_.opens_at else ""
        for judge, theirs in teams.items():
            found[judge].append((round_.name, f"{when}{named(theirs)}"))
    return found


class Answers(Letter):
    """For whoever has to answer a question at sign-up and hasn't, because somebody else added them."""

    key, name = "answers", "Please answer a question"

    @cached_property
    def questions(self) -> list:
        return list(self.event.questions_asked())

    def is_for_now(self):
        return bool(self.questions) and not self.event.is_over

    def everyone(self):
        return [Addressee(place.person, place, version=today()) for place in everyone_at(self.event) if unanswered(place, self.questions)]

    def says(self, n):
        return f"{counted(n, 'person still has', 'people still have')} questions to answer."

    def subject(self, to):
        return f"Please answer a question: {self.event.title}"

    def parts(self, to):
        return [f"You have a place at {self.event.title}.", *their_questions(to.place)]


class NoTeam(Letter):
    """For whoever isn't in a team, while people can still make their own."""

    key, name = "no-team", "You're not in a team yet"

    def is_for_now(self):
        return self.event.has("teams") and not self.event.is_over and (can_ask(self.event) or not locked_reason(self.event))

    def everyone(self):
        return [Addressee(place.person, place, version=today()) for place in not_in_a_team(self.event)]

    def says(self, n):
        return f"{counted(n, "person isn't", "people aren't")} in a team yet."

    def subject(self, to):
        return f"You're not in a team yet: {self.event.title}"

    @cached_property
    def how(self) -> str:
        if not can_ask(self.event):
            return "Start one on the website, or ask someone who leads a team to add you."
        find = "On the website you find teams that have a free place, and ask one to take you."
        return find if locked_reason(self.event) else f"{find} Or you start your own."

    def parts(self, to):
        return [f"People come to {self.event.title} in teams of {rules_of(self.event).size}, and you're not in one yet.", self.how, *own_page(to.place)]


class Ideas(Letter):
    """One for each team that still has to pick a problem, to send in its idea or to add a link to it, to whoever leads it."""

    key, name, rule = "ideas", "Don't forget your idea", "last_moment"
    to_whom = "the leader of each team that still has to send one in"

    def __init__(self, event):
        super().__init__(event)
        self.name = f"Don't forget your {event.idea_word}"

    @cached_property
    def work(self):
        return work_of(self.event)

    def left_for(self, team, whose="its") -> list[str]:
        """What this team still has to do, and can do now."""
        left = [PICK] if self.work.can_pick and not team.problem_id else []
        if self.work.can_send and not team.has_idea:
            left.append(f"send in {self.event.an_idea}")
        elif self.work.can_send and (missing := self.work.missing_from(team, whose)):
            left.append(f"add {missing}")
        return left

    def is_for_now(self):
        return self.work.can_pick or self.work.can_send

    def everyone(self):
        late = {team.pk: team for team in teams_with_people(self.event) if self.left_for(team)}
        speakers = who_speaks_for(late).select_related("registration__person", "registration__event__kind")
        return [Addressee(one.registration.person, one.registration, late[one.team_id], today(), one.registration.created_at) for one in speakers]

    def says(self, n):
        words = dict.fromkeys("add a link" if words.startswith("add ") else words for to in self.everyone() for words in self.left_for(to.about))
        return f"{counted(n, 'team still has', 'teams still have')} to {' or '.join(words)}."

    def subject(self, to):
        what = f"to {PICK}" if self.left_for(to.about) == [PICK] else f"your {self.event.idea_word}"
        return f"Don't forget {what}: {self.event.title}"

    def parts(self, to):
        return [f"{to.about.name} still has to {' and '.join(self.left_for(to.about))} for {self.event.title}.",
                f"You can do it until {in_words(self.work.until)}.", *own_page(to.place), "You get this for your whole team. Please tell the others."]

    def no_use_after(self, to):
        return self.work.until

    def fits(self):
        """Not where the last moment is on the event's first day: the letter of the evening before says it then (DayBefore)."""
        return self.work.is_asked and timezone.localdate(self.work.until) != timezone.localdate(self.event.starts_at)

    def goes_out(self):
        return at(timezone.localdate(self.work.until) - timedelta(days=1), EVENING), self.work.until


class Times(Letter):
    """When each team is on in the round that comes next, to everyone in it. Again when its time or its place is another one."""

    key, name, button = "times", "When your team is on", "Tell them"

    def is_for_now(self):
        return self.event.has("times") and not self.event.is_over

    def everyone(self):
        round_ = round_to_plan(self.event)
        ahead = [own for own in times_in(self.event, round_).prefetch_related("team__members__registration__person") if not own.is_over]
        return [Addressee(member.registration.person, member.registration, own, in_short(round_ and round_.pk, own.starts_at, own.minutes, own.where))
                for own in ahead for member in own.team.members.all()]

    def says(self, n):
        return f"{counted(n, "person hasn't", "people haven't")} heard when their team is on, or that it is on at another time."

    def subject(self, to):
        return f"Your team is on at {in_words(to.about.starts_at, CLOCK)}: {self.event.title}"

    def parts(self, to):
        own, to.place.event = to.about, self.event
        facts = [("Team", own.team.name), ("When", f"{in_words(own.starts_at)}, for {counted(own.minutes, 'minute')}"),
                 ("Where", own.where or self.event.venue)]
        return [f"This is when your team is on{f' in {own.round}' if own.round else ''} at {self.event.title}.",
                Facts([(label, value) for label, value in facts if value]), *own_page(to.place), "If the time changes, you see it there."]

    def no_use_after(self, to):
        return to.about.ends_at


class DayBefore(Letter):
    """When and where it is, and what somebody has to know for the day: one letter for everyone who comes or helps."""

    key, name, button, rule = "before", "The day before", "Remind them now", "day_before"
    to_whom = "everyone who has a place or helps"

    def is_for_now(self):
        return timezone.now() < self.event.starts_at

    def everyone(self):
        version = f"{timezone.localdate(self.event.starts_at):%Y%m%d}"
        found = {place.person: Addressee(place.person, place, [], version, place.created_at) for place in _with_their_teams(everyone_at(self.event))}
        helping_since = dict(self.event.jobs.active().order_by().values_list("person").annotate(Min("created_at")))
        for person, does in what_they_do(self.event).items():
            to = found.setdefault(person, Addressee(person, version=version, since=helping_since[person.pk]))
            to.about, to.since = does, min(to.since, helping_since[person.pk])
        return list(found.values())

    def says(self, n):
        return f"{counted(n, 'person', 'people')} can hear once more when and where it is."

    def subject(self, to):
        return f"{self.event.title} is on {day(self.event.starts_at)}"

    @cached_property
    def facts(self) -> list[tuple[str, str]]:
        """When and where it is, and the first thing in its plan, which can come before the event begins."""
        first = next(iter(plan_of(self.event).lines), None)
        return when_and_where(self.event) + ([("It begins with", f"{first.words}, {in_words(first.starts_at)}")] if first else [])

    @cached_property
    def times(self) -> dict:
        return times_of_each(self.event, self.event.teams.all())

    @cached_property
    def ideas(self) -> Ideas:
        return Ideas(self.event)

    @cached_property
    def how_to_join(self) -> str:
        """What somebody without a team can still do, or "" where only the organisers can do something."""
        if not NoTeam(self.event).is_for_now():
            return ""
        if not can_ask(self.event):
            return "Start a team, or ask someone who leads one to add you"
        return "Find a team on the website" if locked_reason(self.event) else "Find a team on the website, or start one"

    def _team(self, place) -> list[tuple[str, str]]:
        """Who is in it, when it is on, and what there is still to do."""
        if not place.is_in_a_team:
            return [("Still to do", self.how_to_join)] if self.how_to_join else []
        team, facts = place.team, about_the_team(place)
        if own := next_time(self.times[team.pk]):
            facts.append(("Your team is on", f"{in_words(own.starts_at)}{f', {own.where}' if own.where else ''}"))
        if left := self.ideas.left_for(team, "your"):
            facts.append(("Still to do", f"{capfirst(' and '.join(left))}, until {in_words(self.ideas.work.until)}"))
        return facts

    def parts(self, to):
        first, facts = f"{self.event.title} is on {day(self.event.starts_at)}.", self.facts
        if to.place is None:
            return [f"{first} Thank you for helping!", Facts(facts + to.about), Button("My events", way_in(to.person, reverse("my_events")))]
        can_leave = not why_they_stay(to.place)
        return [f"{first} See you there!", Facts(facts + self._team(to.place) + to.about), *their_questions(to.place), *own_page(to.place),
                f"Can't come? Then please {'give your place back on the website' if can_leave else 'tell the organisers'}."]

    def no_use_after(self, to):
        return self.event.starts_at

    def fits(self):
        return not self.event.is_over

    @cached_property
    def people(self) -> int:
        return everyone_to_tell(self.event).count()

    @property
    def days(self) -> int:
        """How many days it takes until everyone has it."""
        return max(1, ceil(self.people / for_many_a_day()))

    def goes_out(self):
        """The evening before, or some days earlier where so many people come that they don't fit into the emails of a day."""
        return at(timezone.localdate(self.event.starts_at) - timedelta(days=self.days), EVENING), self.event.starts_at

    def why_then(self):
        return f"So early because it takes {self.days} days until all {self.people} people have it." if self.days > 1 else ""

    def example(self, organiser):
        return super().example(organiser) or Addressee(organiser, about=[])
