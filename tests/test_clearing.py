"""An admin can take everyone who takes part out of an event, and every team; judges, rounds and mark sheets stay. After a try-out all
the marks can go by themselves. Before any of that the page asks for a phrase."""

from django.urls import reverse

from access.services import change_job, give_job, let_start_events
from judging.models import Assignment, Criterion, Round, RoundOutcome, Score
from judging.services import show_marks
from people.accounts import Level, give_level
from people.models import Person
from registrations.models import Registration
from registrations.services import register
from teams.models import Room, Team, TeamMember
from tests.reading import words
from tests.test_final_marks import marked  # noqa: F401


def url(event):
    return reverse("event_clear", args=[event.slug])


def test_needs_the_phrase(client, marked, admin_user):
    event = marked["event"]
    client.force_login(admin_user)
    assert b"REMOVE ALL" in client.get(url(event)).content
    client.post(url(event), {"confirm": "yes"})
    assert Team.objects.filter(event=event).count() == 2


def test_an_organiser_is_refused(client, marked, organiser):
    event = marked["event"]
    give_job(event, organiser, "organiser")
    client.force_login(organiser)
    assert client.get(url(event)).status_code == 403
    assert client.post(url(event), {"confirm": "REMOVE ALL"}).status_code == 403
    assert Team.objects.filter(event=event).count() == 2


def test_clears_only_this_hackathon(client, marked, admin_user, make_event):
    event = marked["event"]
    other = make_event(title="Other Hack", kind=event.kind_id)
    shared = Person.objects.get(student_id="2500010001")
    reg, _ = register(event=other, person=shared)
    team = Team.objects.create(event=other, name="Keep", number="1")
    TeamMember.objects.create(team=team, registration=reg, is_leader=True)
    faculty, rounds, criteria = (event.jobs.judges().count(), Round.objects.filter(event=event).count(),
                                 Criterion.objects.filter(round__event=event).count())
    client.force_login(admin_user)
    response = client.post(url(event), {"confirm": "remove all"})
    assert response.status_code == 302
    assert not Team.objects.filter(event=event).exists()
    assert not Registration.objects.filter(event=event).exists()
    assert not Assignment.objects.filter(round__event=event).exists()
    assert not Score.objects.filter(criterion__round__event=event).exists()
    assert (event.jobs.judges().count(), Round.objects.filter(event=event).count(),
            Criterion.objects.filter(round__event=event).count()) == (faculty, rounds, criteria)
    assert Room.objects.filter(event=event).count() == 1
    assert Person.objects.filter(pk=shared.pk).exists()
    assert not Person.objects.filter(student_id="2500010002").exists()
    assert Team.objects.filter(event=other).count() == 1
    assert Registration.objects.filter(event=other).count() == 1
    assert Person.objects.filter(employee_id="KLF0001").exists()


def test_whoever_is_needed_elsewhere_keeps_the_account(client, make_event, make_person, admin_user):
    """A student who is nowhere else on the website goes completely. Anything else that is theirs protects the account."""
    event, other = make_event(title="Open Day"), make_event(title="Other Day")
    nowhere_else, helps, starts, runs_it, teaches, noted = people = [make_person(full_name=name, **more) for name, more in (
        ("Nowhere else", {}), ("Helps elsewhere", {}), ("May start events", {}), ("Is an admin", {}), ("Teaches", {"kind": "faculty"}), ("Added somebody", {}))]
    for person in people:
        register(event=event, person=person)
    give_job(other, helps, "volunteer")
    let_start_events(starts, by=admin_user)
    give_level(runs_it, Level.ADMIN)
    register(event=other, person=make_person(), created_by=noted)
    client.force_login(admin_user)
    client.post(url(event), {"confirm": "REMOVE ALL"})
    assert not event.registrations.exists()
    assert {person.full_name for person in people} - set(Person.objects.values_list("full_name", flat=True)) == {nowhere_else.full_name}
    assert event.__class__.objects.get(pk=event.pk).seats_taken == 0


def test_the_way_to_it_is_for_admins(client, marked, admin_user, organiser):
    event = marked["event"]
    give_job(event, organiser, "organiser")
    for person, sees_it in ((admin_user, True), (organiser, False)):
        client.force_login(person)
        assert (url(event) in client.get(reverse("participants", args=[event.slug])).content.decode()) == sees_it


def test_after_a_try_out_the_marks_go_and_everything_else_stays(client, marked, admin_user, organiser):
    event, first = marked["event"], marked["rounds"][0]
    judges, over = reverse("event_judges", args=[event.slug]), reverse("event_judging_start_over", args=[event.slug])
    sheets = Assignment.objects.filter(round__event=event)
    show_marks(first)
    assert sheets.count() == 12
    client.force_login(admin_user)
    client.post(reverse("event_judges_clear", args=[event.slug]))  # there are marks on all of them, so they stay
    assert sheets.count() == 12 and over in client.get(judges).content.decode()
    page = words(client.get(over).content.decode())
    assert "which judge marks which team (12 mark sheets)" in page and "which teams went on to the next round" in page
    assert "Type REMOVE ALL exactly" in words(client.post(over, {"confirm": "nope"}, follow=True).content.decode()) and sheets.count() == 12
    page = client.post(over, {"confirm": "remove all"}, follow=True).content.decode()
    assert "12 mark sheets are gone, with the marks. The judges have no teams any more." in words(page) and over not in page
    first.refresh_from_db()
    assert not sheets.exists() and not RoundOutcome.objects.exists() and not first.marks_released()
    assert event.teams.count() == 2 and event.jobs.judges().count() == 2 and event.rounds.count() == 3 and first.criteria.count() == 2


def test_only_whoever_may_change_marks_starts_the_judging_again(client, marked, organiser):
    event, over = marked["event"], reverse("event_judging_start_over", args=[marked["event"].slug])
    job, _ = give_job(event, organiser, "organiser")
    client.force_login(organiser)
    for switches, answer in (({"change_marks": False}, 403), ({"change_marks": True, "edit_allocations": False}, 403), ({"edit_allocations": True}, 200)):
        change_job(job, switches=switches)
        assert client.get(over).status_code == answer
        assert (over in client.get(reverse("event_judges", args=[event.slug])).content.decode()) == (answer == 200)
