"""What many parts of a page need is looked up once, and never kept longer than for that page."""

import re
from collections import Counter
from copy import copy

import pytest
from django.db import connection
from django.http import HttpResponse
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from access.services import give_job
from judging import rubric
from judging.services import save_settings
from ops.models import SiteSettings
from ops.once import OnceAPageMiddleware, once
from people.accounts import Level, give_level
from people.models import Person
from tests.marking import make_round, make_teams


def a_page(make):
    return OnceAPageMiddleware(lambda request: HttpResponse(make()))(None).content.decode()


def test_the_first_part_of_a_page_looks_it_up_and_the_others_get_the_same_answer():
    asked = []

    @once
    def double(n):
        asked.append(n)
        return 2 * n

    assert a_page(lambda: f"{double(1)} {double(1)} {double(2)}") == "2 2 4" and asked == [1, 2]
    assert a_page(lambda: double(1)) == "2" and asked == [1, 2, 1]  # the next page starts anew
    assert (double(1), double(1)) == (2, 2) and asked == [1, 2, 1, 1, 1]  # and nothing is kept where no page is being made


def test_after_a_change_it_is_looked_up_again():
    words = ["before"]

    @once
    def word():
        return words[0]

    def change():
        words[0] = "after"
        word.forget()
        return ""

    assert a_page(lambda: f"{word()} {change()}{word()}") == "before after"
    word.forget()  # with nothing kept, there is nothing to forget


def test_a_page_that_fails_leaves_nothing_behind():
    asked = once(lambda: asks.append(1))
    asks = []

    def fails(request):
        asked()
        raise ValueError

    with pytest.raises(ValueError):
        OnceAPageMiddleware(fails)(None)
    asked()
    assert len(asks) == 2


@pytest.mark.django_db
def test_the_switches_in_a_page_that_changes_them():
    def page():
        site = SiteSettings.load()
        assert SiteSettings.load() is site
        SiteSettings(banner_text="New").save()
        return SiteSettings.load().banner_text

    assert a_page(page) == "New"


@pytest.mark.django_db
def test_a_line_for_every_page_shows_only_once_it_is_saved(page_of, admin_user):
    page = page_of(admin_user, "admin_switches", send={"banner_text": "Closed today", "sender_name": "x" * 101})
    assert "Closed today" in page and "site-banner" not in page and not SiteSettings.load().banner_text


@pytest.mark.django_db
def test_the_teams_of_a_round_in_the_page_that_decides_who_goes_on(make_event, admin_user):
    event = make_event(kind="ideathon", teams=(1, 4))
    first, second, (owls, larks) = make_round(event, "First"), make_round(event, "Second"), make_teams(event, "Owls", "Larks")

    def page():
        before = rubric.eligible_team_ids(second)
        rubric.decide(first, [owls, larks], [owls], by=admin_user)
        assert (before, rubric.eligible_team_ids(second)) == (None, {owls.pk})
        settings = copy(rubric.settings_for(event))
        settings.eliminate_teams = False
        assert rubric.eliminating(event)  # only the copy says so yet
        save_settings(settings, {})
        return f"{rubric.eliminating(event)} {rubric.eligible_team_ids(second)}"

    assert a_page(page) == "False None"


@pytest.mark.django_db
def test_nobody_stays_an_admin_in_the_page_that_changes_it(make_person):
    person = make_person()
    for level, is_one in ((Level.ADMIN, True), (Level.JOBS, False), (Level.MAIN, True)):
        assert person.is_portal_admin != is_one
        give_level(person, level)
        assert person.is_portal_admin == Person.objects.get(pk=person.pk).is_portal_admin == is_one


@pytest.mark.django_db
def test_what_every_page_needs_is_asked_once(client, make_event, team_of, admin_user, organiser):
    hackathon = make_event(kind="hackathon", teams=(1, 4))
    student = team_of(hackathon, "Asha Rao", "The Owls")[1].person
    give_job(hackathon, organiser, "organiser")
    pages = [(student, "my_events"), (student, "event_detail"), (organiser, "event_home"), (admin_user, "admin_home"), (admin_user, "admin_running"),
             (admin_user, "admin_emails"), (admin_user, "event_home")]
    for person, name in pages:
        client.force_login(person)
        address = reverse(name, args=[hackathon.slug] if name in ("event_detail", "event_home") else [])
        client.get(address)
        with CaptureQueriesContext(connection) as asked:
            assert client.get(address).status_code == 200
        times = Counter(re.sub(r":\d\d\.\d+\+00:00'", "", ask["sql"]) for ask in asked.captured_queries)  # a moment later is the same
        again = [sql for sql, n in times.items() if n > 1 and re.search(r"""FROM "(auth_group|ops_)|"status" = 'sent'""", sql)]
        assert again == [], name
