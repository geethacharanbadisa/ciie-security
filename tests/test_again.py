"""One more event like one from before: what comes along to the new draft, what doesn't, who may make it, and throwing it away again."""

from datetime import datetime, timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from access.models import EventJob, EventStarter
from access.services import give_job
from certificates.models import CertificateRules, Signer
from details.services import add_field, save_values
from events.models import Event, Question
from events.services import NotAllowed, publish
from home.again import once_more, set_up_at, to_use_again
from home.clearing import throw_away
from judging import rubric
from judging.models import Criterion, Round, RubricSettings
from notices.models import EmailRules
from ops.moments import to_five_minutes
from registrations.models import Registration
from registrations.services import register
from teams.models import Problem, Room, Team
from teams.selectors import rules_of
from teams.services import join, new_team, set_rules
from tests.marking import give, give_marks, make_round
from tests.reading import main_words, words
from uploads.models import ImportMapping

pytestmark = pytest.mark.django_db
Job = EventJob.Job
DAY, HOUR = timedelta(days=1), timedelta(hours=1)


def at(day, hour, minute=0, second=0):
    return timezone.make_aware(datetime(2026, 11, day, hour, minute, second))


@pytest.fixture
def last(make_event, make_person, judge_at):
    """The hackathon of November, over for weeks: 24 hours from nine o'clock on the 27th, with everything that people did there."""
    event = make_event(kind="hackathon", title="Autumn Hackathon", summary="One day, one idea", description="Bring a laptop.", venue="L Block",
                       starts_at=at(27, 9), ends_at=at(28, 9), registration_opens_at=at(1, 8), registration_closes_at=at(25, 20))
    Question.objects.create(event=event, key="food", label="Veg or not?", kind="choice", options=["Veg", "Not"], required=True, position=1)
    Question.objects.create(event=event, key="old", label="Not asked any more", position=2, is_hidden=True)
    student = make_person(full_name="Asha Rao")
    save_values(event, student, {add_field(event, "student", "T-shirt").key: "M"})
    set_rules(event, smallest=3, largest=5, people_make_teams=False, ideas_until=at(27, 18))
    Problem.objects.create(event=event, title="Smart bins")
    volunteer, _ = give_job(event, make_person(), Job.VOLUNTEER)
    room = Room.objects.create(event=event, name="L502", capacity=6)
    Room.objects.create(event=event, name="L503", capacity=8, building="Next to the lift")
    room.volunteers.add(volunteer)
    first = make_round(event, "First look", ("Idea", 10), ("Pitch", 20), opens_at=at(27, 14, 1, 40), closes_at=at(27, 15, 58), weight="0.4",
                       focus="Is it a real problem?", release_marks_at=at(28, 9), rubric_unlocked=True)
    make_round(event, "Final", ("Demo", 50), opens_at=at(20, 9), closes_at=at(20, 10), weight="0.6", comment_prompts=["What would you fund?"])
    settings = rubric.settings_for(event)
    settings.guidance, settings.judges_per_team, settings.judges_change = "Be kind.", 3, True
    settings.save()
    EmailRules.objects.create(event=event, day_before=True, last_moment=False, morning_after=True)
    CertificateRules.objects.create(event=event, helpers_too=True, given_at=at(28, 10))
    Signer.objects.create(event=event, position=1, name="Dr. Rao", role="Director", signature=b"png")
    ImportMapping.objects.create(event=event, kind="students", mapping={"name": "Student Name"})
    team = new_team(event, "Rockets")
    Registration.objects.filter(event=event).delete()
    event.registration_closes_at = None
    Event.objects.filter(pk=event.pk).update(registration_closes_at=None, ends_at=timezone.now() + DAY)  # to let somebody in
    event.refresh_from_db()
    join(register(event=event, person=student)[0], team)
    Event.objects.filter(pk=event.pk).update(registration_closes_at=at(25, 20), ends_at=at(28, 9))
    sheet, = give(judge_at(event), first, team)
    Round.objects.filter(pk=first.pk).update(closes_at=None)
    give_marks(sheet)
    Round.objects.filter(pk=first.pk).update(closes_at=at(27, 15, 58))
    rubric.look_again()
    event.refresh_from_db()
    return event


@pytest.fixture
def january():
    """Nine o'clock on a day three weeks from now, for as long as in November."""
    starts = (timezone.localtime() + 21 * DAY).replace(hour=9, minute=0, second=0, microsecond=0)
    return {"title": "Winter Hackathon", "starts_at": starts, "ends_at": starts + DAY, "venue": "R Block"}


def test_everything_that_was_set_up_comes_along(last, january, admin_user):
    new = once_more(last, admin_user, **january)
    assert (new.title, new.slug, new.venue, new.kind, new.status) == ("Winter Hackathon", "winter-hackathon", "R Block", last.kind, "draft")
    assert (new.summary, new.description, new.blocks, new.kl_only, new.entry) == (last.summary, last.description, last.blocks, last.kl_only, last.entry)
    assert list(new.questions.values_list("key", "label", "options", "required")) == [("food", "Veg or not?", ["Veg", "Not"], True)]
    assert list(new.detail_fields.values_list("key", "label")) == list(last.detail_fields.values_list("key", "label"))
    assert list(new.rooms.values_list("name", "capacity", "building", "block", "floor")) == [("L502", 6, "", "L", "5"), ("L503", 8, "Next to the lift", "L", "5")]
    first, final = new.rounds.all()
    assert [(line.label, line.max_marks) for line in first.criteria.all()] == [("Idea", 10), ("Pitch", 20)]
    assert (first.name, str(first.weight), first.focus, final.name, final.comment_prompts) == (
        "First look", "0.40", "Is it a real problem?", "Final", ["What would you fund?"])
    settings = RubricSettings.objects.get(event=new)
    assert (settings.guidance, settings.judges_per_team, settings.judges_change) == ("Be kind.", 3, True)
    rules = EmailRules.objects.get(event=new)
    assert (rules.day_before, rules.last_moment, rules.morning_after) == (True, False, True)
    assert list(new.signers.values_list("name", "role")) == [("Dr. Rao", "Director")] and bytes(new.signers.get().signature) == b"png"
    assert ImportMapping.objects.get(event=new).mapping == {"name": "Student Name"}
    assert set_up_at(new) == set_up_at(last) == [
        "2 rooms", "2 rounds with their mark sheets", "1 question at sign-up", "1 more thing to note about people", "teams of 3 to 5"]


def test_what_people_did_there_stays_there(last, january, admin_user):
    new = once_more(last, admin_user, **january)
    assert not any(rows.exists() for rows in (new.registrations, new.teams, new.jobs, new.attendance_lists, new.emails, new.results, new.problems, new.person_details))
    assert not any(room.volunteers.exists() for room in new.rooms.all())
    for round_ in new.rounds.all():
        assert not (round_.assignments.exists() or round_.release_marks_at or round_.results_published_at or round_.rubric_unlocked)
    assert CertificateRules.objects.filter(event=new).values_list("helpers_too", "given_at").get() == (True, None)
    assert rules_of(new).people_make_teams  # it was locked there before the judges came
    # And nothing changed at the old one.
    assert last.registrations.count() == last.teams.count() == 1 and Criterion.objects.filter(round__event=last).count() == 3


def test_the_times_move_to_the_new_day(last, january, admin_user):
    """As far as the event itself. A button that was pressed leaves odd seconds, and an odd day before the event was for trying out."""
    far = january["starts_at"] - last.starts_at
    new = once_more(last, admin_user, **january)
    first, final = new.rounds.all()
    assert (first.opens_at, first.closes_at) == (at(27, 14) + far, at(27, 16) + far)
    assert (final.opens_at, final.closes_at) == (None, None)
    assert rules_of(new).ideas_until == at(27, 18) + far
    assert (new.registration_opens_at, new.registration_closes_at) == (at(1, 8) + far, at(25, 20) + far)

    Round.objects.filter(event=last).update(opens_at=None, closes_at=None)
    soon = timezone.localtime() + DAY
    new = once_more(last, admin_user, title="Tomorrow", starts_at=soon, ends_at=soon + DAY, venue="")
    assert new.registration_closes_at is None  # two days before the event is over by now
    assert [round_.opens_at for round_ in new.rounds.all()] == [soon, None]  # the first round opens with the event, as at every new one


def test_an_event_that_takes_longer_keeps_the_hours_of_its_day(last, january, admin_user):
    """It begins two hours earlier and ends on the same hour: the rounds stay in the afternoon."""
    starts = january["starts_at"] - 2 * HOUR
    new = once_more(last, admin_user, **january | {"starts_at": starts})
    assert timezone.localtime(new.rounds.first().opens_at).hour == 14


def test_an_event_that_ends_earlier_takes_its_rounds_and_ideas_along(last, january, admin_user):
    """What went on until its end goes on until the end of the new one."""
    set_rules(last, ideas_until=at(28, 9))
    Round.objects.filter(event=last, position=2).update(opens_at=at(28, 6), closes_at=at(28, 8))
    noon = january["starts_at"] + 22 * HOUR
    new = once_more(last, admin_user, **january | {"ends_at": noon})
    assert [round_.closes_at for round_ in new.rounds.all()] == [january["starts_at"] + 7 * HOUR, noon] and rules_of(new).ideas_until == noon
    Round.objects.filter(event=last, position=2).update(closes_at=at(28, 11))  # there, marks could still come in after the event
    assert once_more(last, admin_user, **january | {"ends_at": noon}).rounds.last().closes_at == january["starts_at"] + 26 * HOUR


@pytest.mark.parametrize(("second", "nearest"), [(0, 0), (149, 0), (151, 300), (299, 300)])
def test_the_nearest_five_minutes(second, nearest):
    noon = at(27, 12)
    assert to_five_minutes(noon + timedelta(seconds=second)) == noon + timedelta(seconds=nearest)


@pytest.mark.parametrize("kind", ["session", "ideathon", "pitching", "normal"])
def test_every_kind_of_event_can_come_again(client, make_event, admin_user, kind):
    old = make_event(kind=kind, title="Talk")
    client.force_login(admin_user)
    starts = timezone.localtime(old.starts_at + 30 * DAY)
    sent = {"title": "Talk", "starts_at": starts.strftime("%Y-%m-%dT%H:%M"), "ends_at": (starts + HOUR).strftime("%Y-%m-%dT%H:%M"), "venue": "", "key": "once"}
    answer = client.post(reverse("event_again", args=[old.slug]), sent, follow=True)
    new = Event.objects.get(slug="talk")
    assert (new.kind, new.blocks, new.entry, new.kl_only, new.status) == (old.kind, old.blocks, old.entry, old.kl_only, "draft")
    assert answer.redirect_chain[-1][0] == reverse("event_check", args=["talk"]) and "Your draft is ready." in words(answer.content.decode())
    assert publish(new, admin_user).status == "published"


# --- The pages ----------------------------------------------------------------------------------------


def test_from_the_first_page_of_a_new_event_to_the_last_look(client, last, january, admin_user, make_event):
    make_event(kind="hackathon", title="An older one", starts_at=at(2, 9), ends_at=at(3, 9))
    make_event(kind="session", title="Only a draft", status="draft")
    make_event(kind="ideathon", title="For practice", is_practice=True)
    client.force_login(admin_user)
    page = client.get(reverse("event_new"))
    assert "Like one from before? Tap it, and everything you set up for it comes along." in main_words(page)
    assert [event.title for event in page.context["from_before"]] == ["Autumn Hackathon"]
    address = reverse("event_again", args=[last.slug])
    assert address in page.content.decode() and address in client.get(reverse("event_home", args=[last.slug])).content.decode()

    page = client.get(address)
    said, page = main_words(page), page.content.decode()
    assert 'value="Autumn Hackathon"' in page and 'value="L Block"' in page and 'data-hours="24"' in page
    assert "2 rooms 2 rounds with their mark sheets 1 question at sign-up" in said and "Teams of 3 to 5" in said
    form = lambda **new: {"title": "Winter Hackathon", "venue": "R Block", "key": "abc", **{  # noqa: E731
        name: new.get(name, january[name]).strftime("%Y-%m-%dT%H:%M") for name in ("starts_at", "ends_at")}}
    assert "The event must end after it starts." in main_words(client.post(address, form(ends_at=january["starts_at"])))
    answer = client.post(address, form(), follow=True)
    assert "Your draft is ready. 2 rooms, 2 rounds with their mark sheets, 1 question at sign-up, 1 more thing to note about people and teams of 3 to 5 came along." in (
        words(answer.content.decode()))
    said = main_words(answer)
    assert "Judging 2 rounds First look: " in said and ", 2:00 PM to 4:00 PM Final: no time yet" in said and "In teams of 3 to 5" in said
    client.post(address, form())  # pressed twice
    assert Event.objects.filter(title="Winter Hackathon").count() == 1


def test_who_may_make_one_more(client, last, make_person, make_event):
    """Whoever may start events, of an event that they may change. They run the new one, and may upload its lists."""
    mine, asha = make_event(kind="session", title="My talk"), make_person()
    give_job(mine, asha, Job.ORGANISER)
    client.force_login(asha)
    address = reverse("event_again", args=[mine.slug])
    assert client.get(address).status_code == 403 and address not in client.get(reverse("event_home", args=[mine.slug])).content.decode()
    EventStarter.objects.create(person=asha)
    assert client.get(address).status_code == 200 and address in client.get(reverse("event_home", args=[mine.slug])).content.decode()
    assert client.get(reverse("event_again", args=[last.slug])).status_code == 403
    assert to_use_again(asha) == [mine]
    new = once_more(mine, asha, title="My next talk", starts_at=timezone.now() + DAY, ends_at=timezone.now() + DAY + HOUR, venue="")
    job = new.jobs.get()
    assert (job.person, job.job) == (asha, Job.ORGANISER) and "import" in job.parts


def test_a_draft_goes_with_what_was_set_up_for_it(client, last, january, admin_user, make_person):
    client.force_login(admin_user)
    new = once_more(last, admin_user, **january)
    answer = client.post(reverse("event_delete", args=[new.slug]), follow=True)
    assert "The draft Winter Hackathon is deleted." in words(answer.content.decode()) and not Event.objects.filter(pk=new.pk).exists()

    new = once_more(last, admin_user, **january)
    Team.objects.create(event=new, name="Rockets")
    for event, why in ((new, "There are people or teams in this event already"), (last, "Only a draft can be deleted.")):
        with pytest.raises(NotAllowed, match=why):
            throw_away(event)
        assert event.rooms.count() == event.rounds.count() == 2
