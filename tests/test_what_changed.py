"""What changed on the website, and who changed it: the list of everything, and all that ever happened to one thing."""

import re
from datetime import timedelta

import pghistory
import pytest
from django.apps import apps
from django.utils import timezone
from pghistory.models import Context
from pghistory.models import Event as HistoryRow

from access.services import change_job, give_job
from admins import changes
from admins.changes import BY_ITSELF, ON_A_PAGE, TEAM, Asked, entries, kinds
from attendance.services import list_to_tick
from people.services import save_password
from teams.services import new_team
from tests.reading import words
from tests.ticking import tick_here

pytestmark = pytest.mark.django_db


@pytest.fixture
def visit(event):
    """What somebody does on a page of the event, some time ago: with visit(asha, minutes=5): …"""

    class Visit:
        def __init__(self, person=None, minutes=0, page="", **metadata):
            self.minutes = minutes
            self.context = pghistory.context(**{"url": page or f"/manage/{event.slug}/", "user": person.pk if person else None, **metadata})

        def __enter__(self):
            self.known = set(Context.objects.values_list("pk", flat=True))
            self.context.__enter__()

        def __exit__(self, *error):
            self.context.__exit__(*error)
            Context.objects.exclude(pk__in=self.known).update(created_at=timezone.now() - timedelta(minutes=self.minutes))

    return Visit


def told(**asked) -> list[str]:
    """The entries in a few words: "Asha: Added team Rocket"."""
    return [f"{entry.by.display_name if entry.by else entry.note}: " + ", ".join(
        f"{line.action} {line.kind.one if line.pk else line.count} {line.name or line.kind.many}" for line in entry.lines) for entry in entries(Asked(**asked))[0]]


def test_every_table_with_a_history_has_a_name():
    tracked = {model.pgh_tracked_model for model in apps.get_models() if issubclass(model, HistoryRow) and getattr(model, "pgh_tracked_model", None)}
    assert tracked == {kind.model for kind in kinds().values()} and len(tracked) > 25


def test_a_change_on_a_page_says_who_what_before_and_after(page_of, admin_user, make_person):
    asha = make_person(full_name="Asha Roa", email="asha@example.com")
    save_password(asha, "Quiet-Harbour-Lamp-71")
    page_of(admin_user, "admin_person_details", asha.pk, send={"kind": "faculty", "full_name": "Asha Rao", "email": "asha@example.com", "employee_id": "KLF1"})
    entry = words(page_of(admin_user, "admin_changes"))
    assert "Admin Example" in entry and "Changed person Asha Rao" in entry
    for change in ("Name for certificates Asha Roa became Asha Rao", "Type Student became Faculty", "Employee ID nothing became KLF1"):
        assert change in entry, change
    page = page_of(admin_user, "admin_changes_of", "people.person", asha.pk)
    assert "Added" in words(page) and "Asha Roa became Asha Rao" in words(page)
    asha.refresh_from_db()
    assert asha.password not in page and "pbkdf2" not in page


def test_what_came_into_a_list_and_what_went(page_of, admin_user, event):
    """Such as the links that a team gives: each has a name and an address."""
    team = new_team(event, "Rockets")
    site, photos = ["Website", "https://example.com/one"], ["Photos", "https://example.com/two"]
    for links in ([site], [photos, site], [site, photos], [photos]):
        team.more_links = links
        team.save()
    page = words(page_of(admin_user, "admin_changes_of", "teams.team", team.pk))
    said = ["without Website: https://example.com/one", "another order", "with Photos: https://example.com/two", "with Website: https://example.com/one"]
    assert [page.index(one) for one in said] == sorted(page.index(one) for one in said)  # the newest first


def test_a_password_that_an_admin_makes_leaves_a_trace_but_never_shows(page_of, admin_user, make_person):
    asha = make_person(full_name="Asha Rao", email="asha@example.com", login_id="AB12CD")
    password = words(re.search(r'one-password">(.*?)<', page_of(admin_user, "admin_person_do", asha.pk, send={"do": "show"}))[1])
    entry = words(page_of(admin_user, "admin_changes"))
    assert "Admin Example" in entry and "Changed person Asha Rao Temporary password expires nothing became" in entry
    assert password not in entry and "must change" not in entry.lower()


def test_visits_of_the_same_sort_within_an_hour_are_one_entry(visit, organiser, admin_user, event, place_of):
    list_to_tick(event)
    places = [place_of(event, name) for name in ("Asha Rao", "Bala Iyer", "Chitra Sen", "Dev Shah", "Esha Paul")]
    for minutes, place in zip((200, 50, 30, 10, 5), places):
        with visit(organiser, minutes):
            tick_here(place, by=organiser)
    with visit(admin_user, 20):
        new_team(event, "Rocket")
    assert told() == ["Organiser One: Added 4 names on lists of who came", "Admin Example: Added team Rocket",
                      "Organiser One: Added name on a list of who came Asha Rao: here (The whole event)"]
    first = entries(Asked())[0][0]
    assert first.event == event and first.at - first.since > timedelta(minutes=40)


def test_looking_for_something(page_of, visit, organiser, admin_user, event, make_event, make_person):
    other, asha = make_event(title="Quiz"), make_person(full_name="Asha Rao")
    with visit(organiser, 1):
        new_team(event, "Rocket")
    with visit(asha, 2, page=f"/e/{other.slug}/"):
        new_team(other, "Comet")
    with visit(user=None, minutes=60 * 24 * 3, source="worker"):
        event.venue = "Hall"
        event.save()
    with visit(minutes=4, page="/signin/"):
        make_person(full_name="Bala")
    everyone = ["Organiser One: Added team Rocket", "Asha Rao: Added team Comet", "Somebody who wasn't signed in: Added person Bala", "By itself: Changed event Pitch Day"]
    assert told() == everyone
    assert told(kind="teams.team") == everyone[:2]
    assert told(event=other.slug) == [everyone[1]] and told(who=str(asha.pk)) == [everyone[1]]
    assert told(who=TEAM) == [everyone[0]] and told(who=BY_ITSELF) == [everyone[3]]
    day = timezone.localdate() - timedelta(days=3)
    assert told(day=day.isoformat()) == [everyone[3]] and told(day="yesterday") == everyone
    give_job(other, asha, "volunteer")
    assert told(who=TEAM) == everyone[:2]
    shown = lambda query="": page_of(admin_user, "admin_changes", query=query).count('data-testid="entry"')  # noqa: E731
    assert shown("?kind=teams.team") == 2 and shown(f"?event={other.slug}") == 1
    assert shown("?kind=nonsense&event=nowhere&who=0&day=yesterday&before=noon") == shown() >= 4


def test_older_ones_are_on_the_next_page(page_of, visit, admin_user, make_person, monkeypatch):
    monkeypatch.setattr(changes, "ON_A_PAGE", 2)
    for hours in range(5):
        with visit(admin_user, hours * 90):
            make_person(full_name=f"Person {hours} hours ago")
    seen, query = [], ""
    for _ in range(5):
        page = page_of(admin_user, "admin_changes", query=query)
        seen += re.findall(r">(Person \d hours ago)<", page)
        older = re.search(r'href="(\?[^"]*before=[^"]+)">Older ones', page)
        if not older:
            break
        query = older[1].replace("&amp;", "&")
    assert seen == [f"Person {hours} hours ago" for hours in range(5)] and "The newest" in page and ON_A_PAGE == 30


def test_all_that_ever_happened_to_one_thing(page_of, visit, admin_user, organiser, event, make_person):
    volunteer = make_person(full_name="Vikram")
    with visit(organiser):
        job, _ = give_job(event, volunteer, "volunteer")
    with visit(admin_user):
        change_job(job, switches={"take_attendance": False})
    pk = job.pk
    with visit(admin_user):
        job.delete()
    page = words(page_of(admin_user, "admin_changes_of", "access.eventjob", pk))
    assert "Removed" in page and "without" in page and "Added" in page and page.index("Removed") < page.index("without") < page.index("Added")
    assert "Organiser One" in page and "Admin Example" in page
    assert page_of(organiser, "admin_changes") == page_of(organiser, "admin_changes_of", "access.eventjob", pk) == 403
    for unknown in (("access.eventjob", 0), ("nonsense", pk)):
        assert page_of(admin_user, "admin_changes_of", *unknown) == 404
