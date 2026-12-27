"""When an event gets another day or time, what is planned for it moves along: sign-up, the times for problems and ideas, the
rounds, the times of the teams and the lists of who came."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from attendance.services import add_list, first_list, make_links, note, one_for_each_round
from home.moving import change_and_move
from judging.models import Round
from teams.models import Room
from teams.selectors import rules_of
from teams.services import set_rules
from tests.marking import give, give_marks, make_round, make_teams
from times.models import TeamTime

pytestmark = pytest.mark.django_db
DAY, HOUR, MINUTE = timedelta(days=1), timedelta(hours=1), timedelta(minutes=1)


@pytest.fixture
def pitching(make_event):
    """In three days from 10 AM to 1 PM. Its first round opens with the event, and the final an hour before its end."""
    event = make_event(kind="pitching", title="Pitch Night")
    make_round(event, "First pitch", opens_at=event.starts_at, closes_at=event.starts_at + HOUR)
    make_round(event, "Final", opens_at=event.starts_at + 2 * HOUR, closes_at=None, release_marks_at=event.ends_at + HOUR)
    return event


def move(event, *, start=timedelta(), end=None) -> list[str]:
    """The event starts and ends so much later. Says what moved along."""
    return change_and_move(event, starts_at=event.starts_at + start, ends_at=event.ends_at + (start if end is None else end))[1]


def rounds_of(event) -> list:
    return [(round_.opens_at, round_.closes_at, round_.release_marks_at) for round_ in Round.objects.filter(event=event)]


def test_an_event_on_another_day_takes_its_rounds_along(pitching):
    before = rounds_of(pitching)
    assert move(pitching, start=7 * DAY) == ["the rounds"]
    assert rounds_of(pitching) == [tuple(at and at + 7 * DAY for at in round_) for round_ in before]


def test_the_whole_event_an_hour_later(pitching):
    before = rounds_of(pitching)
    move(pitching, start=HOUR)
    assert rounds_of(pitching) == [tuple(at and at + HOUR for at in round_) for round_ in before]


def test_an_event_that_only_begins_earlier_keeps_the_rest_of_its_day(pitching):
    """The round that begins with it still does, for as long as before."""
    first, final = rounds_of(pitching)
    move(pitching, start=-HOUR, end=timedelta())
    assert rounds_of(pitching) == [(first[0] - HOUR, first[1] - HOUR, None), final]
    # On another day, and longer than before.
    pitching.refresh_from_db()
    move(pitching, start=DAY + HOUR, end=DAY + 3 * HOUR)
    assert rounds_of(pitching) == [(first[0] + DAY, first[1] + DAY, None), tuple(at and at + DAY for at in final)]


def test_nothing_moves_while_the_event_starts_when_it_did(pitching):
    before = rounds_of(pitching)
    assert move(pitching, end=HOUR) == [] and change_and_move(pitching, title="Pitch Day")[1] == []
    assert rounds_of(pitching) == before


def test_a_round_that_a_judge_has_begun_with_stays(pitching, judge_at):
    first, final = pitching.rounds.all()
    first.opens_at, first.closes_at = timezone.now() - HOUR, None
    first.save()
    team, = make_teams(pitching, "Rocket")
    for round_ in (first, final):
        TeamTime.objects.create(team=team, round=round_, starts_at=round_.opens_at, minutes=10)
    give_marks(*give(judge_at(pitching), first, team), submit=False)
    assert move(pitching, start=DAY) == ["the times of the teams", "the rounds"]
    first_now, final_now = pitching.rounds.all()
    assert (first_now.opens_at, final_now.opens_at) == (first.opens_at, final.opens_at + DAY)
    assert [time.starts_at for time in TeamTime.objects.all()] == [first.opens_at, final.opens_at + DAY]


def test_the_times_of_the_teams_without_rounds(make_event):
    """Only teams that are on from the start of the event are on earlier when it begins earlier."""
    event = make_event(kind="session", title="Show", blocks=["names", "teams", "times"])
    for number, team in enumerate(make_teams(event, "Rocket", "Comet")):
        TeamTime.objects.create(team=team, starts_at=event.starts_at + number * 10 * MINUTE, minutes=10)
    times = lambda: [time.starts_at - event.starts_at for time in TeamTime.objects.all()]  # noqa: E731
    assert move(event, start=-HOUR, end=timedelta()) == ["the times of the teams"] and times() == [-HOUR, -HOUR + 10 * MINUTE]
    TeamTime.objects.update(starts_at=event.starts_at + HOUR)
    event.refresh_from_db()
    assert move(event, start=HOUR, end=timedelta()) == []


def test_sign_up_and_the_last_moments_move_but_not_what_is_past(make_event):
    now = timezone.now()
    event = make_event(kind="ideathon", title="Idea Day", registration_opens_at=now - DAY, registration_closes_at=now + DAY)
    set_rules(event, problems_from=now - HOUR, ideas_until=now + 2 * DAY)
    assert move(event, start=7 * DAY) == ["the sign-up times", "the times for problems and ideas"]
    event = type(event).objects.get()
    assert (event.registration_opens_at, event.registration_closes_at) == (now - DAY, now + 8 * DAY)
    assert (rules_of(event).problems_from, rules_of(event).ideas_until) == (now - HOUR, now + 9 * DAY)


def test_the_lists_of_who_came(pitching, organiser, place_of):
    """A list with a time of its own moves, and a link of a classroom too. A list that was used stays."""
    at = pitching.starts_at + HOUR
    after_lunch, used = add_list(pitching, "After lunch", at, by=organiser), add_list(pitching, "Tea", at, by=organiser)
    link, = make_links(pitching, [Room.objects.create(event=pitching, name="L502")], "Morning", at, 20, by=organiser)
    note(used, place_of(pitching, "Asha Rao"), True, by=organiser)
    one_for_each_round(pitching, by=organiser)
    assert move(pitching, start=DAY) == ["the rounds", "the lists of who came"]
    for on in (after_lunch, used, link):
        on.refresh_from_db()
    assert (after_lunch.opens_at, used.opens_at) == (at + DAY, at)
    assert (link.opens_at, link.closes_at) == (at + DAY, at + DAY + 20 * MINUTE)
    of_the_final = pitching.attendance_lists.get(name="Final")
    assert of_the_final.starts_at == pitching.starts_at + 2 * HOUR + DAY  # it goes by its round
    assert first_list(pitching).opens_at is None


def test_the_page_says_what_moved(client, pitching, admin_user):
    client.force_login(admin_user)
    box = lambda at: timezone.localtime(at).strftime("%Y-%m-%dT%H:%M")  # noqa: E731
    page = reverse("event_when", args=[pitching.slug])
    said = client.post(page, {"starts_at": box(pitching.starts_at + DAY), "ends_at": box(pitching.ends_at + DAY)}, follow=True)
    assert "Saved. The rounds moved along with it." in said.content.decode()
    said = client.post(page, {"starts_at": box(pitching.starts_at + DAY), "ends_at": box(pitching.ends_at + DAY)}, follow=True)
    assert "moved along" not in said.content.decode()
