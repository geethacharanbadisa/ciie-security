"""The report of an event for the college: what the website fills in, what its organisers write, the Word file, and handing it in."""

from datetime import datetime, timedelta
from io import BytesIO

import pytest
from django.urls import reverse
from django.utils import timezone
from docx import Document

from access.models import EventJob
from access.services import change_job, give_job, remove_job
from attendance.services import list_to_tick, untick
from events.models import Event
from feedback.services import say
from people.models import Person
from registrations.models import Registration
from registrations.services import add_person
from reports.models import Report
from reports.selectors import academic_year, facts, missing, numbers_of, report_of
from reports.services import change
from results.services import choose, show
from tests.old_portal import OldPortal, old_portal
from tests.reading import main_words
from tests.ticking import tick_here

Job = EventJob.Job
FACULTY = {"full_name": "Prof. Rao", "employee_id": "1234", "kind": Person.Kind.FACULTY}


@pytest.fixture
def session(make_event, organiser):
    """A session of yesterday, from 4 to 6 PM."""
    starts = timezone.localtime().replace(hour=16, minute=0, second=0, microsecond=0) - timedelta(days=1)
    event = make_event(kind="session", title="Python for Beginners", slug="python", summary="Your first program.", venue="L501",
                       starts_at=starts, ends_at=starts + timedelta(hours=2))
    give_job(event, organiser, Job.ORGANISER)
    return event


@pytest.fixture
def came(make_person, organiser):
    """Somebody new who was there: came(event, full_name="Asha Rao", student_id="2300012345")."""

    def come(event, **person):
        place = add_person(event, make_person(**person), source=Registration.Source.IMPORT, by=None).registration
        tick_here(place, by=organiser)
        return place

    return come


def look(client, event, person, page="event_report"):
    client.force_login(person)
    return client.get(reverse(page, args=[event.slug]))


def send(client, event, person, page, **boxes):
    client.force_login(person)
    return client.post(reverse(page, args=[event.slug]), boxes, follow=True)


def table_of(event) -> dict:
    event = Event.objects.get(pk=event.pk)
    return dict(facts(event, report_of(event), numbers_of(event)))


def what_is_missing(event) -> list[str]:
    event = Event.objects.get(pk=event.pk)
    return [what for what, _ in missing(event, report_of(event))]


def word_of(client, event, person):
    """The Word file that this person downloads: (its words in their order, its tables)."""
    file = Document(BytesIO(look(client, event, person, "event_report_word").content))
    return [line.text for line in file.paragraphs if line.text], [[[cell.text for cell in row.cells] for row in table.rows] for table in file.tables]


# --- What the website fills in ----------------------------------------------------------------------


def test_the_website_fills_in_what_it_knows(client, session, organiser, make_person, came):
    Person.objects.filter(pk=organiser.pk).update(student_id="2300012345")
    give_job(session, make_person(**FACULTY), Job.ORGANISER)
    came(session, full_name="Asha Rao", student_id="2300012346")
    page = main_words(look(client, session, organiser))
    assert "Organised by KL-CIIE" in page and "Time 4:00 PM to 6:00 PM Place L501" in page and "Registered 1 person Who came 1 KL student" in page
    assert "Faculty in charge Prof. Rao (1234) Student lead Organiser One (2300012345)" in page
    assert "Objective Change Your first program." in page and "What happened Write it Still missing" in page
    assert "2 things are missing What happened What people took away" in page
    assert not Report.objects.exists()  # looking at it writes nothing


@pytest.mark.parametrize("day, year", [((2027, 5, 31), "2026-27"), ((2027, 6, 1), "2027-28"), ((2099, 12, 24), "2099-00")])
def test_an_academic_year_starts_in_june(make_event, day, year):
    starts = timezone.make_aware(datetime(*day, 21))
    assert academic_year(make_event(starts_at=starts, ends_at=starts + timedelta(hours=2))) == year


def test_an_event_of_more_days_says_so(make_event):
    starts = timezone.make_aware(datetime(2027, 1, 30, 9, 30))
    said = table_of(make_event(starts_at=starts, ends_at=starts + timedelta(days=3, hours=7, minutes=30)))
    assert (said["Date"], said["Time"]) == ("30 January to 2 February 2027", "9:30 AM on the first day to 5:00 PM on the last")


def test_whoever_came_is_counted_by_who_they_are(session, organiser, came):
    came(session, student_id="2300012345")
    assert numbers_of(session).who_came == "1 KL student"
    for person in ({"student_id": "2300012346"}, FACULTY, {"institution": "Somewhere College"}):
        place = came(session, **person)
    assert numbers_of(session).who_came == "4 people: 2 KL students, 1 faculty member and 1 person from elsewhere"
    untick(list_to_tick(session), place, by=organiser)
    assert table_of(session)["Who came"] == "3 people: 2 KL students and 1 faculty member" and table_of(session)["Registered"] == "4 people"


def test_nobody_signed_up_where_everyone_could_just_come(session):
    Event.objects.filter(pk=session.pk).update(registration_enabled=False, walk_in=True)
    assert "Registered" not in table_of(session)


# --- What its organisers write ----------------------------------------------------------------------


def test_what_is_missing_leads_to_where_it_is_written(client, session, organiser, came):
    Event.objects.filter(pk=session.pk).update(summary="", venue="")
    assert what_is_missing(session) == ["The faculty member in charge", "The KL ID of the student lead", "The place", "What it was for",
                                        "What happened", "What people took away", "Who came: nobody is ticked as here"]
    page = look(client, session, organiser).content.decode()
    for name in ("event_report_names", "event_when", "event_report_words", "event_home"):
        assert f'<li><a href="{reverse(name, args=[session.slug])}">' in page
    came(session, full_name="Asha Rao")
    Event.objects.filter(pk=session.pk).update(venue="L501")
    said = send(client, session, organiser, "event_report_names", unit="KL-CIIE and CSE", faculty_name="Prof. Rao", faculty_id="",
                student_name="Asha Rao", student_id="2300012345")
    assert "Saved." in said.content.decode() and "KL-CIIE and CSE" in main_words(said)
    assert what_is_missing(session) == ["The employee ID of the faculty member in charge", "What it was for", "What happened", "What people took away"]
    change(session, faculty_id="1234")
    said = main_words(send(client, session, organiser, "event_report_words", objective="A first program.", guests="Rohit Varma, engineer",
                           happened="We began at zero.\n\nThen everyone wrote a game.", outcome="Everyone can go on alone."))
    assert "Everything is filled in" in said and "Speakers and guests Rohit Varma, engineer" in said
    assert "What happened Change We began at zero. Then everyone wrote a game." in said and what_is_missing(session) == []


def test_a_name_stays_open_until_somebody_writes_it(client, session, organiser, make_person):
    first = give_job(session, make_person(**FACULTY), Job.ORGANISER)[0]
    send(client, session, organiser, "event_report_words", happened="We began at zero.")
    remove_job(first)
    give_job(session, make_person(full_name="Prof. Verma", kind=Person.Kind.FACULTY), Job.ORGANISER)
    assert table_of(session)["Faculty in charge"] == "Prof. Verma"


def test_whoever_was_in_charge_the_last_time_stands_in_the_box(client, session, organiser, make_event):
    before = make_event(kind="session")
    give_job(before, organiser, Job.ORGANISER)
    change(before, faculty_name="Prof. Rao", faculty_id="1234")
    change(make_event(kind="session"), faculty_name="Somebody Else")  # at an event of others
    form = look(client, session, organiser, "event_report_names").context["form"]
    assert (form["faculty_name"].value(), form["faculty_id"].value(), form["student_name"].value()) == ("Prof. Rao", "1234", "Organiser One")
    assert table_of(session)["Faculty in charge"] == ""  # only a suggestion, until somebody saves it


def test_the_winners_stand_in_it_once_everyone_can_see_them(client, make_event, organiser, admin_user, team_of):
    ends = timezone.now() - timedelta(hours=1)
    event = make_event(kind="pitching", starts_at=ends - timedelta(hours=3), ends_at=ends)
    team, place = team_of(event, "Asha Rao", "Jal Mitra")
    tick_here(place, by=organiser)
    assert "The winners: nobody has chosen them yet" in what_is_missing(event)
    choose(event, [("1st place", [place])], by=organiser)
    assert "The winners: someone still has to look at them once more" in what_is_missing(event)
    assert "Jal Mitra" not in main_words(look(client, event, admin_user))
    show(event, by=admin_user)
    assert "Winners 1st place: Jal Mitra" in main_words(look(client, event, admin_user))
    assert not [what for what in what_is_missing(event) if "winners" in what]


def test_a_winner_whom_nobody_ticked_is_missing_on_the_list_of_who_came(make_event, organiser, admin_user, team_of):
    ends = timezone.now() - timedelta(hours=1)
    event = make_event(kind="pitching", starts_at=ends - timedelta(hours=3), ends_at=ends)
    (_, asha), (_, ravi) = team_of(event, "Asha Rao", "Jal Mitra"), team_of(event, "Ravi Teja", "Comet")
    tick_here(asha, by=organiser)
    choose(event, [("1st place", [ravi]), ("2nd place", [asha])], by=organiser)
    show(event, by=admin_user)
    about_the_list = lambda: [what for what in what_is_missing(event) if what.startswith("Who came")]  # noqa: E731
    assert about_the_list() == ["Who came: 1 of the winners is not ticked as here"]
    tick_here(ravi, by=organiser)
    assert about_the_list() == []


def test_what_people_said_stands_in_it_without_their_names(client, session, organiser, came):
    for n, name in enumerate(("Asha Rao", "Ravi Kumar", "Kiran Das", "Divya Nair", "Meena Iyer")):
        place = came(session, full_name=name)
        if n:
            say(place, stars=n + 1, liked=f"Part {n}", better="More time" if n == 1 else "")
    page = main_words(look(client, session, organiser))
    assert "Feedback 3.5 of 5 stars, from 4 of the 5 people who came. What people liked:" in page
    assert "What should be better next time: More time" in page and page.count("Part ") == 3  # only a few of them
    assert "Ravi Kumar" not in page


# --- The Word file ----------------------------------------------------------------------------------


def test_the_word_file_says_the_same_and_has_everyone_who_came(client, session, organiser, came):
    came(session, full_name="Ravi Kumar", student_id="2300012346", branch="ECE")
    came(session, full_name="asha Rao", institution="Somewhere College")
    change(session, happened="We began at zero.\n\nThen everyone wrote a game.", guests="Rohit Varma, engineer")
    lines, [top, names] = word_of(client, session, organiser)
    assert dict(top) == table_of(session)
    assert lines == ["Report: Python for Beginners", "Signature of the faculty in charge", "Objective", "Your first program.",
                     "What happened", "We began at zero.", "Then everyone wrote a game.", "Outcome", "[Write it here]",
                     "Pictures", "[Put the photos here, and the poster if there was one]", "Everyone who came"]
    assert names == [["", "Name", "KL ID or college", "Branch"], ["1", "asha Rao", "Somewhere College", ""], ["2", "Ravi Kumar", "2300012346", "ECE"]]


def test_the_word_file_of_an_event_with_teams_has_their_names(client, make_event, organiser, team_of):
    event = make_event(kind="pitching", kl_only=True)
    give_job(event, organiser, Job.ORGANISER)
    tick_here(team_of(event, "Asha Rao", "Jal Mitra")[1], by=organiser)
    assert word_of(client, event, organiser)[1][1][0][2:] == ["KL ID", "Team"] and word_of(client, event, organiser)[1][1][1][3] == "Jal Mitra"


def test_word_opens_a_file_with_any_text_in_it(client, session, organiser, came):
    """It refuses one with a character that XML doesn't know, or with the settings of a table in another order."""
    came(session, full_name="Asha\x0b Rao \U0001f600")
    change(session, happened="A \x02 page <b>&\uffff and తెలుగు")
    lines, [_, names] = word_of(client, session, organiser)
    assert "A  page <b>& and తెలుగు" in lines and names[1][1] == "Asha Rao \U0001f600"
    file = Document(BytesIO(look(client, session, organiser, "event_report_word").content))
    for table in file.tables:
        settings = [one.tag.split("}")[1] for one in table._tbl.tblPr]
        assert settings == sorted(settings, key=["tblStyle", "tblW", "jc", "tblBorders", "tblLayout", "tblCellMar", "tblLook"].index)


def test_names_are_only_for_organisers_who_may_download(client, session, organiser, came):
    came(session, full_name="Asha Rao")
    change_job(session.jobs.get(person=organiser), switches={"download": False})
    lines, tables = word_of(client, session, organiser)
    assert "Everyone who came" not in lines and len(tables) == 1
    assert "without their names" in main_words(look(client, session, organiser))


# --- Handing it in ----------------------------------------------------------------------------------


def test_handing_it_in_keeps_what_it_says(client, session, organiser, make_person):
    faculty = give_job(session, make_person(**FACULTY), Job.ORGANISER)[0]
    assert "It is handed in like this" in main_words(look(client, session, organiser))  # with some things still missing
    said = main_words(send(client, session, organiser, "event_report_hand_in", done="1"))
    assert "It is handed in Organiser One noted that on" in said and "missing" not in said.split("Report for the college")[1].split("Name of the event")[0]
    remove_job(faculty)
    Event.objects.filter(pk=session.pk).update(summary="Another text")
    assert table_of(session)["Faculty in charge"] == "Prof. Rao (1234)" and "Your first program." in main_words(look(client, session, organiser))
    said = main_words(send(client, session, organiser, "event_report_hand_in", done="0"))
    assert "It is handed in like this" in said and Report.objects.get().handed_in_by is None


def test_nobody_hands_in_a_report_before_the_event_is_over(client, make_event, organiser):
    event = make_event(kind="session")
    give_job(event, organiser, Job.ORGANISER)
    assert "missing so far" in main_words(look(client, event, organiser)) and "handed in like this" not in main_words(look(client, event, organiser))
    change(event, faculty_name="Prof. Rao", faculty_id="1234", student_id="2300012345", objective="A", happened="B", outcome="C")
    Event.objects.filter(pk=event.pk).update(venue="L501")
    page = main_words(look(client, event, organiser))
    assert "Everything is filled in so far" in page and "It is handed in" not in page


def test_only_whoever_may_edit_the_event_sees_its_report(client, session, organiser, make_person, admin_user):
    pages = ("event_report", "event_report_names", "event_report_words", "event_report_word")
    volunteer, stranger, helper = make_person(), make_person(), make_person()
    give_job(session, volunteer, Job.VOLUNTEER)
    give_job(session, helper, Job.ORGANISER, switches={"edit_event": False})
    for person in (volunteer, stranger, helper):
        assert {look(client, session, person, page).status_code for page in pages} == {403}
        assert send(client, session, person, "event_report_hand_in", done="1").status_code == 403
    assert {look(client, session, admin_user, page).status_code for page in pages} == {200}
    Event.objects.filter(pk=session.pk).update(blocks=["names"])  # an event without a report
    assert {look(client, session, organiser, page).status_code for page in pages} == {404}


# --- What was written before ------------------------------------------------------------------------


@pytest.fixture
def old(transactional_db):
    with old_portal(OldPortal, {"events": "0014_the_jury_stays_hidden", "reports": None}) as portal:
        yield portal


def test_what_was_written_before_moves_along(old):
    kind, now = old.table("events.EventKind").get(slug="session"), timezone.now()
    names = {"faculty_in_charge_name": "Prof. Rao", "faculty_in_charge_id": "1234", "student_lead_name": "Asha Rao", "student_lead_id": "2300012345"}
    as_it_was = {"empty": {}, "half": {"unit": "CSE", "report_status": "ready"}, "whole": {**names, "report_status": "published"}}
    for slug, values in as_it_was.items():
        old.table("events.Event").create(title=slug, slug=slug, kind=kind, starts_at=now, ends_at=now, **values)

    old.move()

    reports = {report.event.slug: report for report in Report.objects.all()}
    assert set(reports) == {"half", "whole"} and (reports["half"].unit, reports["half"].handed_in_at) == ("CSE", None)
    whole = reports["whole"]
    assert (whole.faculty_name, whole.faculty_id, whole.student_name, whole.student_id) == ("Prof. Rao", "1234", "Asha Rao", "2300012345")
    assert whole.handed_in_at == whole.event.updated_at
