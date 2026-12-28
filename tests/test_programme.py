"""The plan of the day, typed once and read by everyone, with what is on now and what comes next. And news without emails."""

from datetime import date, timedelta
from importlib import import_module

import pytest
from django.apps import apps
from django.urls import reverse
from django.utils import timezone

from access.rules import Rights
from access.services import give_job
from events.models import Event, EventKind
from home.again import once_more, set_up_at
from home.moving import change_and_move
from home.stops import in_groups, stops_of
from notices.before import DayBefore
from ops.moments import in_words, nearby
from programme import services
from programme.models import News, Point
from programme.selectors import news_of, newest_news, today_at
from programme.typed import Line, PlanError, as_typed, read
from teams.models import Room
from tests.clock import at_hours
from tests.marking import give_teams, make_round
from tests.reading import main_words, words

FRIDAY, SATURDAY = date(2027, 1, 22), date(2027, 1, 23)
HOUR, MINUTE = timedelta(hours=1), timedelta(minutes=1)


# --- Reading what somebody typed ----------------------------------------------------------------------


def understood(text, *days) -> list[str]:
    """The lines of a plan in a few words: "Fri 9:00 AM Registration", or "Fri 11:00 PM to 1:00 AM Round 2"."""
    lines = read(text, list(days or (FRIDAY, SATURDAY)), longest=150)
    return [f"{in_words(line.starts_at, 'D g:i A')}{f' to {in_words(line.ends_at, 'g:i A')}' if line.ends_at else ''} {line.words}" for line in lines]


def test_one_line_for_each_thing_with_its_time_first():
    text = """9:00 AM Registration at the gate
              10:00 AM to 11:00 AM Opening, main hall

              1 PM: Lunch
              11 pm - 1 am Round 2
              12:30 AM Midnight snack
              9.30 a.m. Results"""
    assert understood(text) == ["Fri 9:00 AM Registration at the gate", "Fri 10:00 AM to 11:00 AM Opening, main hall", "Fri 1:00 PM Lunch",
                                "Fri 11:00 PM to 1:00 AM Round 2", "Sat 12:30 AM Midnight snack", "Sat 9:30 AM Results"]


@pytest.mark.parametrize(("typed", "line"), [
    ("• 9:00 AM – Registration", "Fri 9:00 AM Registration"),  # from a chat
    ("*9:00 AM* Registration", "Fri 9:00 AM Registration"),
    ("2) 9 AM Registration", "Fri 9:00 AM Registration"),
    ("9:00 AM\tRegistration\tMain hall", "Fri 9:00 AM Registration, Main hall"),  # from a table
    ("12 noon Lunch", "Fri 12:00 PM Lunch"),
    ("12:00 midnight Tea", "Fri 12:00 AM Tea"),
    ("13:15 Lunch", "Fri 1:15 PM Lunch"),
    ("9 - 10 AM Opening", "Fri 9:00 AM to 10:00 AM Opening"),
    ("11 to 1 PM Talk", "Fri 11:00 AM to 1:00 PM Talk"),
    ("9 PM - 10:30 Round 2", "Fri 9:00 PM to 10:30 PM Round 2"),
    ("9 AM 5 teams show their work", "Fri 9:00 AM 5 teams show their work"),
    ("9 AM - 5 teams show their work", "Fri 9:00 AM 5 teams show their work"),
    ("9:00 AM to 9:00 AM Opening", "Fri 9:00 AM Opening"),
])
def test_there_are_many_ways_to_write_a_time(typed, line):
    assert understood(typed) == [line]


def test_a_clock_with_24_hours_needs_no_am_or_pm():
    assert understood("9:00 Registration\n10:00 Opening\n14:30 Talk\n6:00 Tea") == [
        "Fri 9:00 AM Registration", "Fri 10:00 AM Opening", "Fri 2:30 PM Talk", "Sat 6:00 AM Tea"]


@pytest.mark.parametrize("name", ["Sat 23 Jan", "Saturday, 23rd January 2027:", "saturday", "Jan 23", "Day 2", "Day 2 (Saturday)"])
def test_a_line_can_name_the_day(name):
    assert understood(f"Fri\n9 AM Opening\n{name}\n10 AM Results") == ["Fri 9:00 AM Opening", "Sat 10:00 AM Results"]


def test_the_days_can_stand_in_any_order():
    assert understood("Day 2\n9 AM Results\nDay 1\n10 AM Opening") == ["Fri 10:00 AM Opening", "Sat 9:00 AM Results"]


@pytest.mark.parametrize(("typed", "why"), [
    ("Registration", '"Registration" doesn\'t begin with a time, such as 9:00 AM.'),
    ("1st round\n9 AM Tea", '"1st round" doesn\'t begin with a time, such as 9:00 AM.'),
    ("9 AM", '"9 AM" says when, but not what.'),
    ("9 AM " + "x" * 151, "is too long: 150 letters are the most."),
    ("25:00 Tea", '"25:00 Tea" has a time that no clock shows.'),
    ("9:75 AM Tea", '"9:75 AM Tea" has a time that no clock shows.'),
    ("13:00 AM Tea", '"13:00 AM Tea" has a time that no clock shows.'),
    ("9:00 Opening", '"9:00 Opening" needs AM or PM after the time.'),
    ("9:00 Opening\n1:00 Lunch\n2 PM Talk", '2 lines need AM or PM after the time, such as "9:00 Opening".'),
    ("24 Jan\n9 AM Tea", '"24 Jan" is not a day of this event.'),
    ("9 AM Opening\n8 AM Tea\n7 AM Results", '"7 AM Results" is earlier than the line above it, and the event has no day after that.'),
])
def test_what_nobody_can_understand_is_quoted(typed, why):
    with pytest.raises(PlanError, match=".") as said:
        understood(typed)
    assert why in str(said.value)


def test_a_plan_is_not_a_book():
    with pytest.raises(PlanError, match="A plan has at most 100 lines."):
        understood("9 AM Tea\n" * 101)


@pytest.mark.parametrize("days", [[FRIDAY], [FRIDAY, SATURDAY]])
def test_what_was_saved_can_be_changed_and_read_again(days):
    lines = read("8:30 AM Doors\n9 AM to 10 AM Opening\n12 PM Lunch" + ("\nDay 2\n12 AM Snack" if len(days) > 1 else ""), days, 150)
    text = as_typed(lines, days)
    assert read(text, days, 150) == lines
    assert text.splitlines()[:2] == (["Fri 22 Jan", "8:30 AM Doors"] if len(days) > 1 else ["8:30 AM Doors", "9:00 AM to 10:00 AM Opening"])


# --- Writing it, and reading it -----------------------------------------------------------------------


@pytest.fixture
def hackathon(make_event, organiser):
    """In three days from 10 AM to 1 PM. Its first round is from 11 AM to noon."""
    event = make_event(kind="hackathon", title="Build Day", teams=(1, 3))
    make_round(event, "First look", opens_at=event.starts_at + HOUR, closes_at=event.starts_at + 2 * HOUR)
    give_job(event, organiser, "organiser")
    return event


PLAN = "9:30 AM Registration at the gate\n10:00 AM Opening, main hall\n12:15 PM to 1:00 PM Lunch"


@pytest.fixture
def planned(hackathon):
    services.write_plan(hackathon, read(PLAN, [timezone.localdate(hackathon.starts_at)], 150))
    return hackathon


def test_typed_once_and_everyone_reads_it(hackathon, organiser, page_of, client):
    slug = hackathon.slug
    assert "Nothing is planned yet" in page_of(organiser, "day_plan", slug)
    assert "First look, " in words(page_of(organiser, "day_plan_change", slug))  # nobody has to type the rounds
    page = words(page_of(organiser, "day_plan_change", slug, send={"plan": PLAN}))
    assert "Saved. This is how everyone reads it." in page
    client.logout()
    read_here = main_words(client.get(hackathon.get_absolute_url()))
    assert ("Plan of the day 9:30 AM Registration at the gate 10:00 AM Opening, main hall 11:00 AM First look until 12:00 PM "
            "12:15 PM Lunch until 1:00 PM") in read_here
    assert "On now" not in read_here  # it is in three days


def test_what_is_wrong_is_said_and_nothing_is_lost(planned, organiser, page_of):
    page = page_of(organiser, "day_plan_change", planned.slug, send={"plan": "9:30 AM Doors\nLunch at one", "known": PLAN})
    assert '"Lunch at one" doesn\'t begin with a time, such as 9:00 AM.' in words(page) and "9:30 AM Doors\nLunch at one</textarea>" in page
    assert planned.plan.count() == 3


def test_a_line_that_moves_stays_the_same_line(planned, organiser, page_of):
    known = dict(planned.plan.values_list("words", "pk"))
    text = "9:30 AM Doors open\n10:30 AM Opening, main hall\n12:15 PM to 1:00 PM Lunch\n1:00 PM Results"
    page_of(organiser, "day_plan_change", planned.slug, send={"plan": text, "known": PLAN})
    now = dict(planned.plan.values_list("words", "pk"))
    assert now["Doors open"] == known["Registration at the gate"] and now["Opening, main hall"] == known["Opening, main hall"]
    assert now["Lunch"] == known["Lunch"] and now["Results"] not in known.values()
    assert Point.pgh_event_model.objects.filter(pgh_obj_id=known["Lunch"]).count() == 1  # it was only written once
    page_of(organiser, "day_plan_change", planned.slug, send={"plan": "", "known": text})
    assert not planned.plan.exists()


def test_somebody_else_changed_it_meanwhile(planned, organiser, page_of):
    page_of(organiser, "day_plan_change", planned.slug, send={"plan": "10:00 AM Opening", "known": PLAN})
    page = page_of(organiser, "day_plan_change", planned.slug, send={"plan": f"{PLAN}\n1 PM Results", "known": PLAN})
    assert "Somebody else changed the plan while you typed." in words(page) and planned.plan.count() == 1
    page_of(organiser, "day_plan_change", planned.slug, send={"plan": f"{PLAN}\n1 PM Results", "known": "10:00 AM Opening\r\n"})
    assert planned.plan.count() == 4


def test_when_it_runs_late_everything_after_that_moves(planned, organiser, page_of):
    opening = planned.plan.get(words="Opening, main hall")
    page = words(page_of(organiser, "day_plan_later", planned.slug, send={"first": opening.pk, "minutes": "15", "way": "later"}))
    assert "2 lines are 15 minutes later now." in page
    assert as_typed(planned.plan.all(), [None]) == "9:30 AM Registration at the gate\n10:15 AM Opening, main hall\n12:30 PM to 1:15 PM Lunch"
    assert planned.rounds.get().opens_at == planned.starts_at + HOUR
    page_of(organiser, "day_plan_later", planned.slug, send={"first": opening.pk, "minutes": "15", "way": "earlier"})
    assert as_typed(planned.plan.all(), [None]) == PLAN
    assert "Choose from which one on" in words(page_of(organiser, "day_plan_later", planned.slug, send={"first": "0", "minutes": "15"}))


def test_the_plan_moves_with_the_event_and_the_next_one_begins_with_it(planned, admin_user):
    starts = planned.starts_at + timedelta(days=14)
    new = once_more(planned, admin_user, title="Build Day 2", starts_at=starts, ends_at=starts + 3 * HOUR, venue="")
    assert as_typed(new.plan.all(), [None]) == PLAN and new.plan.first().starts_at == starts - 30 * MINUTE
    assert "3 lines in the plan of the day" in set_up_at(new) and planned.plan.count() == 3
    event, moved, _ = change_and_move(new, starts_at=starts + 2 * HOUR, ends_at=new.ends_at + 2 * HOUR)
    assert "the plan of the day" in moved and as_typed(event.plan.all(), [None]).startswith("11:30 AM Registration at the gate\n12:00 PM Opening")


def test_who_may_write_the_plan_and_the_news(planned, organiser, make_person, page_of):
    helper = make_person()
    give_job(planned, helper, "organiser", switches={"edit_event": False})
    page = page_of(helper, "day_plan", planned.slug)
    assert "Opening, main hall" in page and "Change the plan" not in page and "Running late?" not in page
    pages = [("day_plan_change", {"plan": ""}), ("day_plan_later", {"minutes": "5"}), ("event_news", {"words": "Hi"})]
    assert [page_of(helper, name, planned.slug, send=send) for name, send in pages] == [403, 403, 403]
    assert page_of(make_person(), "day_plan", planned.slug) == 403 and "Running late?" in page_of(organiser, "day_plan", planned.slug)


def test_an_event_without_these_blocks_has_none_of_it(make_event, admin_user, page_of, client):
    talk = make_event(kind="session")
    assert page_of(admin_user, "day_plan", talk.slug) == page_of(admin_user, "event_news", talk.slug) == 404
    assert today_at(talk) is None and client.get(reverse("event_today", args=[talk.slug])).status_code == 404


def test_the_letter_for_the_day_before_says_what_comes_first(planned, place_of):
    place = place_of(planned, "Asha Rao")
    letter = DayBefore(planned)
    to = next(to for to in letter.everyone() if to.person == place.person)
    assert f"It begins with: Registration at the gate, {in_words(planned.starts_at - 30 * MINUTE)}" in "\n".join(map(str, letter.parts(to)))


# --- What is on now -----------------------------------------------------------------------------------


@pytest.fixture
def on_now(hackathon):
    """The hackathon while it is on, since two hours and for three more, with a plan of these lines: (what, from, until), in hours from now."""

    def plan(*lines, round_=None) -> Event:
        event, now = at_hours(hackathon, -2, 3), timezone.now()
        services.write_plan(event, [Line(now + start * HOUR, end and now + end * HOUR, what) for what, start, end in lines])
        event.rounds.update(opens_at=round_ and now + round_[0] * HOUR, closes_at=round_ and round_[1] and now + round_[1] * HOUR)
        return event

    return plan


@pytest.mark.parametrize(("lines", "round_", "now", "next_up"), [
    # Each goes on until the next one begins.
    ([("Doors", -2, None), ("Opening", -1, None), ("Lunch", 1, None)], None, ["Opening"], ["Lunch"]),
    # What has an end is over then, and what went on before it goes on.
    ([("Hacking", -2, None), ("Lunch", -1, -0.5), ("Tea", 2, 2.5)], None, ["Hacking"], ["Tea"]),
    ([("Hacking", -2, None), ("Lunch", -1, 0.5)], None, ["Lunch"], []),
    # Two things at the same time.
    ([("Hacking", -2, 3), ("Lunch", -1, None), ("A talk", -1, None), ("Tea", 1, None), ("Music", 1, None)], None, ["A talk", "Lunch", "Hacking"], ["Tea", "Music"]),
    # The rounds of the judges are in it.
    ([("Hacking", -2, None), ("Dinner", 2, None)], (-1, 1), ["First look"], ["Dinner"]),
    ([("Hacking", -2, None)], (1, None), ["Hacking"], ["First look"]),
    ([("Lunch", -2, -1)], None, [], []),
])
def test_what_is_on_now_and_what_comes_next(on_now, lines, round_, now, next_up):
    today = today_at(on_now(*lines, round_=round_))
    assert ([line.words for line in today.on_now], [line.words for line in today.next_up]) == (now, next_up)


def test_on_the_day_the_top_of_the_page_says_it_to_everyone(on_now, client):
    event = on_now(("Hacking", -1, None), ("Dinner, canteen", 1, 2))
    page = client.get(event.get_absolute_url())
    dinner = nearby(event.plan.last().starts_at)
    assert f"On now Hacking Next: {dinner} Dinner, canteen The whole plan" in main_words(page)
    again = page.content.decode().split('hx-get="')[1].split('"')[0].replace("&amp;", "&")
    assert again.startswith(f"/e/{event.slug}/today/?seen=") and client.get(again).status_code == 204  # nothing new
    services.tell(event, None, "Dinner is ready.")
    assert "Dinner is ready." in words(client.get(again).content.decode())


def test_a_day_is_named_only_for_what_is_far_away():
    now = timezone.now()
    assert nearby(now + 3 * HOUR) == in_words(now + 3 * HOUR, "g:i A")
    assert nearby(now - 20 * HOUR) == in_words(now - 20 * HOUR)


def test_the_organisers_find_what_they_need_that_day_at_the_top(on_now, organiser, page_of, team_of):
    """What waits right now is first of all. Projects are there while teams can hand them in, and times only where teams have some."""
    event = on_now(("Hacking", -1, None), ("Dinner", 1, 2))
    stops = {stop.title: stop.says for stop in stops_of(event, Rights(organiser, event))}
    assert stops["Plan of the day"] == f"On now: Hacking. Next: Dinner, {nearby(event.plan.last().starts_at)}."
    (today, first), (rest, others) = in_groups(event, stops_of(event, Rights(organiser, event)))
    assert today == "Today" and [stop.title for stop in first] == ["Who came", "Plan of the day", "Teams that need help", "News", "Judges and marks"]
    assert rest == "Everything else" and [stop.title for stop in others][:3] == ["The event's page", "Who does what", "People"]
    assert {"Projects", "Times"} <= {stop.title for stop in others}
    team_of(event, "Asha Rao", "Rockets")
    (_, first), _ = in_groups(event, stops_of(event, Rights(organiser, event)))
    assert [stop.title for stop in first][-2:] == ["Projects", "Judges and marks"]
    page = words(page_of(organiser, "event_home", event.slug))
    assert page.index("Teams that need help") < page.index("Everything else") < page.index("The event's page")
    ahead = at_hours(event, 4, 9)
    assert len(in_groups(ahead, stops_of(ahead, Rights(organiser, ahead)))) == 1


# --- News ---------------------------------------------------------------------------------------------


def test_news_are_on_every_page_of_the_event_at_once(hackathon, organiser, team_of, make_person, judge_at, page_of, client, mailoutbox):
    team, place = team_of(hackathon, "Asha Rao", "Rockets")
    judge, mentor, volunteer = judge_at(hackathon), make_person(), make_person()
    give_teams(hackathon.rounds.get(), [judge], [team])
    give_job(hackathon, mentor, "mentor")
    give_job(hackathon, volunteer, "volunteer")[0].rooms.add(Room.objects.create(event=hackathon, name="L502"))
    page = page_of(organiser, "event_news", hackathon.slug, send={"words": "  Bring your   ID card: https://example.com/id "})
    assert "It is on the event's page now." in words(page) and "https://wa.me/?text=%2ABuild+Day%2A%0ABring+your+ID+card" in page
    for person, name in ((place.person, "own_team"), (judge.person, "judge_teams"), (mentor, "mentor_teams"), (volunteer, "hackathon_volunteer_today")):
        assert 'Bring your ID card: <a href="https://example.com/id"' in page_of(person, name, hackathon.slug), name
        assert "News: Bring your ID card: https://example.com/id" in words(page_of(person, "my_events")), name
    client.logout()
    assert "Bring your ID card" in main_words(client.get(hackathon.get_absolute_url()))
    assert not mailoutbox and not hackathon.emails.exists()


def test_news_can_be_taken_down_and_a_second_press_does_nothing(hackathon, organiser, page_of):
    for _ in range(2):
        page = page_of(organiser, "event_news", hackathon.slug, send={"words": "Lunch is ready."})
    line = hackathon.news.get()
    assert line.written_by == organiser and "Organiser One" in page
    assert "It is gone from the event's page." in words(page_of(organiser, "event_news_remove", hackathon.slug, line.pk, send={}))
    assert not hackathon.news.exists()
    assert "This field is required." in words(page_of(organiser, "event_news", hackathon.slug, send={"words": " "}))


def test_the_newest_comes_first_and_most_of_the_others_wait_behind_a_line(hackathon, client):
    for n in range(5):
        News.objects.create(event=hackathon, words=f"News {n}", written_at=timezone.now() - n * HOUR)
    page = client.get(hackathon.get_absolute_url()).content.decode()
    assert page.count('data-testid="news"') == 5 and page.index("News 0") < page.index("News 1") < page.index("3 older") < page.index("News 2")


def test_the_news_of_the_day_go_with_the_event(hackathon, organiser, page_of, client):
    News.objects.create(event=hackathon, words="Lunch is ready.", written_at=timezone.now() - 5 * HOUR)
    over = at_hours(hackathon, -9, -4)
    assert news_of(over) == [] and newest_news([over]) == {} and "Lunch is ready." not in client.get(over.get_absolute_url()).content.decode()
    services.tell(over, organiser, "The photos are here.")
    assert [line.words for line in news_of(over)] == [newest_news([over])[over.pk].words] == ["The photos are here."]
    page = page_of(organiser, "event_news", over.slug)
    assert page.index("The photos are here.") < page.index("1 from the event") < page.index("Lunch is ready.")


def test_nobody_reads_the_news_of_a_draft_or_of_a_practice_event(hackathon, organiser, place_of, make_person, client):
    services.tell(hackathon, organiser, "Lunch is ready.")
    asha, address = place_of(hackathon, "Asha Rao").person, reverse("event_today", args=[hackathon.slug])
    Event.objects.update(is_practice=True)
    answers = []
    for person in (None, make_person(), asha, organiser):
        client.logout() if person is None else client.force_login(person)
        answers.append(client.get(address).status_code)
    assert answers == [404, 404, 200, 200]
    Event.objects.update(is_practice=False, status=Event.Status.DRAFT)
    assert client.get(address).status_code == 404
    assert "Everyone sees it once the event is on the website." in words(
        client.post(reverse("event_news", args=[hackathon.slug]), {"words": "Tea is ready."}, follow=True).content.decode())


def test_hackathons_from_before_get_the_new_blocks(make_event):
    migration = import_module("events.migrations.0017_a_plan_and_news_at_hackathons")
    old, talk = make_event(kind="hackathon"), make_event(kind="session")
    without = [block for block in old.blocks if block not in ("plan", "news", "help")]
    Event.objects.filter(pk=old.pk).update(blocks=without)
    EventKind.objects.filter(slug="hackathon").update(blocks=without)
    migration.add_them(apps, None)
    blocks = [Event.objects.get(pk=old.pk).blocks, EventKind.objects.get(slug="hackathon").blocks]
    assert blocks == [old.blocks, old.blocks] and Event.objects.get(pk=talk.pk).blocks == talk.blocks
    migration.take_them_out(apps, None)
    assert Event.objects.get(pk=old.pk).blocks == [block for block in old.blocks if block not in ("plan", "news")]
