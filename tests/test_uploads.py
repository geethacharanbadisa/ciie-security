"""Uploading a sheet, whatever it holds: who may, which file, what the rows are called, and that it happens once."""

from io import BytesIO

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from openpyxl import load_workbook

from access.models import EventJob
from access.services import change_job, give_job
from attendance.services import delete_room
from judging.models import Assignment
from people.models import Person
from registrations.models import Registration
from spreadsheets.reading import read_table
from teams.models import Room, Team
from tests.excel import bring_in, rows_of, xlsx
from tests.mailbag import told
from tests.marking import make_round
from tests.reading import main_words, words
from uploads import services
from uploads.checks import sheet_checks
from uploads.columns import Target, guess
from uploads.kinds import kind_of, kinds_for
from uploads.models import ImportMapping, ImportUpload
from uploads.sheet import Sheet

pytestmark = pytest.mark.django_db
Job = EventJob.Job
PEOPLE = [["Name", "KL ID"], ["Asha Rao", "2300000001"], ["Ravi Kumar", "2300000002"]]


@pytest.fixture
def ideathon(make_event):
    return make_event(kind="ideathon", teams=(1, 3))


@pytest.fixture
def upload(client, admin_user):
    """Upload a sheet as an admin: the address of its next page."""
    client.force_login(admin_user)
    return lambda event, kind, rows: client.post(reverse("upload_file", args=[event.slug, kind]), {"file": xlsx(rows)})["Location"]


# --- Who, and which file -----------------------------------------------------------------------------


def test_who_may_upload_which_sheet(client, ideathon, make_event, make_person, organiser, upload):
    slug, start, volunteer = ideathon.slug, reverse("upload_start", args=[ideathon.slug]), make_person()
    give_job(ideathon, volunteer, Job.VOLUNTEER)
    steps = upload(ideathon, "people", [["Name", "Role", "KL ID"], ["Asha Rao", "Volunteer", "2300000001"]])
    send = lambda kind: client.post(reverse("upload_file", args=[slug, kind]), {"file": xlsx(PEOPLE)}).status_code  # noqa: E731
    may = lambda person: client.force_login(person) or (client.get(start).status_code, client.get(steps).status_code, send("students"), send("people"))  # noqa: E731
    assert may(volunteer) == (403, 403, 403, 403)
    job, _ = give_job(ideathon, organiser, Job.ORGANISER)
    change_job(job, switches={"import": False})
    assert may(organiser) == (403, 403, 403, 403)
    change_job(job, switches={"import": True})
    assert may(organiser) == (200, 403, 302, 403) and send("rooms") == send("nothing") == 404  # who does what is for admins
    assert "Who does what" not in words(client.get(start).content.decode()) and 'value="people"' not in client.get(start).content.decode()
    other = make_event(kind="ideathon", title="Another one")
    mine = ImportUpload.objects.get(user=organiser)
    assert client.get(reverse("upload_steps", args=[other.slug, mine.pk])).status_code == 404  # not under the address of another event
    assert client.get(reverse("upload_skipped", args=[slug, mine.pk])).status_code == 404  # nothing is brought in yet


def test_a_file_that_is_no_sheet_leads_back_to_the_upload(client, ideathon, admin_user):
    client.force_login(admin_user)
    send = lambda file: client.post(reverse("upload_file", args=[ideathon.slug, "teams"]), {"file": file} if file else {}, follow=True)  # noqa: E731
    for name, content, why in (("list.csv", b"name\n", "Upload an .xlsx file"), ("list.xlsx", b"no sheet", "could not be read as Excel"),
                               ("list.xlsx", b"x" * (5 * 1024 * 1024 + 1), "over 5 MB")):
        file = BytesIO(content)
        file.name = name
        page = send(file)
        assert why in page.content.decode() and page.request["PATH_INFO"] == reverse("upload_start", args=[ideathon.slug])
        assert 'value="teams" checked' in page.content.decode()
    assert "Choose a file." in send(None).content.decode() and not ImportUpload.objects.exists()


def test_the_addresses_from_before_lead_to_the_new_ones(client, ideathon, upload):
    pk = upload(ideathon, "students", PEOPLE).rstrip("/").split("/")[-1]
    old, new = f"/manage/{ideathon.slug}/hackathon", f"/manage/{ideathon.slug}/excel"
    for before, after in ((f"{old}/import/?kind=teams", f"{new}/?kind=teams"), (f"{old}/import/{pk}/", f"{new}/{pk}/"),
                          (f"{old}/import/{pk}/skipped/", f"{new}/{pk}/skipped/"), (f"{old}/template/students/", f"{new}/students/sample/")):
        assert client.get(before)["Location"] == after


# --- The columns -------------------------------------------------------------------------------------------


def test_which_column_is_what():
    wanted = [Target("name", "Name", spellings=["student name", "participant"]), Target("team", "Team name", spellings=["team"]), Target("mentor", "Mentor")]
    assert guess(["Participant", "Name", "TEAM", "Food"], wanted) == {"name": 1, "team": 2}  # what the page calls it comes first
    assert guess(["Participant", "Team", "Team name"], wanted) == {"name": 0, "team": 2}
    assert guess(["Guide", "Name", "Team"], wanted, {"mentor": "guide", "team": "Crew"}) == {"name": 1, "team": 2, "mentor": 0}
    # Something had this column the last time, but another field comes before it: a column is never used twice.
    assert guess(["Name"], wanted, {"mentor": "Name"}) == {"name": 0} and guess([], wanted) == {}


def test_a_choice_is_kept_and_a_column_is_used_once(client, ideathon, upload):
    steps = upload(ideathon, "students", [["Who", "Number", "Also"], ["Asha Rao", "2300000001", "2300000009"]])
    assert client.get(steps).context["errors"] == ['"Name" is required, but no column is matched to it.']
    twice = client.post(steps, {"action": "import", "col_0": "name", "col_1": "student_id", "col_2": "student_id"})
    assert twice.context["errors"] == ['Columns B and C are both used as "KL ID (one of the two)". Use each field once.'] and not Registration.objects.exists()
    checked = client.post(steps, {"action": "check", "col_0": "name", "col_1": "student_id", "col_2": "", "const_key_0": "branch", "const_val_0": " CSE ",
                                  "const_key_1": "name", "const_val_1": "Everyone", "const_key_2": "nothing", "const_val_2": "x"})
    assert checked.context["step"] == 3 and checked.context["right"] == checked.context["new_people"] == 1
    assert checked.context["sheet"].same == {"branch": "CSE"}  # a column says the name, and there is no field called nothing
    # The next page is asked for without the choices, and still knows them.
    done = client.post(steps, {"action": "import"}, follow=True)
    assert "1 person added." in words(done.content.decode()) and Person.objects.get(student_id="2300000001").branch == "CSE"
    assert ImportMapping.objects.get(event=ideathon, kind="students").mapping == {"name": "Who", "student_id": "Number"}


def test_the_columns_that_nobody_asked_for_are_named(ideathon):
    table = read_table(xlsx([["Name", "KL ID", "Food", None, "Food"], ["Asha Rao", "2300000001", "Veg", "yes", ""]]))
    wrong, look_at = sheet_checks(Sheet.guessed(ideathon, "students", table))
    assert wrong == [] and look_at == [
        'Columns C, E have the same header "food". Check which one is matched.', "Column D (column 4) has data but no header.",
        "Not matched to any field, so ignored: C (column 3): Food; E (column 5): Food. Match them below to use them."]


@pytest.mark.parametrize("heading", ["S.No", "Sl. No.", "SNo", "Serial Number", "#"])
def test_a_column_that_only_counts_the_rows_needs_no_word(ideathon, heading):
    table = read_table(xlsx([[heading, "Name", "KL ID"], [1, "Asha Rao", "2300000001"], [2, "Kiran Das", "2300000002"]]))
    assert sheet_checks(Sheet.guessed(ideathon, "students", table)) == ([], [])


# --- The rows ----------------------------------------------------------------------------------------------


def test_a_row_is_called_what_excel_calls_it(client, ideathon, upload):
    rows = [["Everyone who comes"], [], ["Name", "KL ID"], ["Asha Rao", "2300000001"], [], ["", "2300000002"], ["Asha again", "2300000001"], ["Kiran Das", "2300000003"]]
    steps = upload(ideathon, "students", rows)
    steps = client.post(steps, {"action": "sheet", "sheet": "Sheet1", "header_row": "3"})["Location"]
    page = client.post(steps, {"action": "check"})
    assert page.context["skipped"] == [(4, ["Row 4: KL ID 2300000001 is also in row 7."]), (6, ["Row 6, column A (Name): required, but empty."]),
                                       (7, ["Row 7: KL ID 2300000001 is also in row 4."])]
    assert "3 of 4 rows have problems" in words(page.content.decode()) and "Import the 1 valid row and skip the rest" in page.content.decode()
    assert not Registration.objects.exists()
    done = client.post(steps, {"action": "import"}, follow=True).content.decode()
    assert "1 person added." in done and "3 rows skipped." in done and Registration.objects.get().person.full_name == "Kiran Das"
    skipped = client.get(reverse("upload_skipped", args=[ideathon.slug, ImportUpload.objects.get().pk])).content
    assert rows_of(skipped)[0] == ("Sheet row", "Why it was skipped", "Name", "KL ID") and [row[0] for row in rows_of(skipped)[1:]] == [4, 6, 7]
    # The corrected file can go in as it is: its two new columns are left out.
    book = load_workbook(BytesIO(skipped))
    book.active["C3"], book.active["D4"] = "Ravi Kumar", "2300000004"
    fixed = BytesIO()
    book.save(fixed)
    assert bring_in(ideathon, "students", BytesIO(fixed.getvalue())).created == 3


def test_a_check_says_what_the_upload_would_say(ideathon, make_person):
    """Even what is only found out while the rows are brought in, without leaving anything behind."""
    make_person(full_name="Clash", student_id="2300000008", email="clash@example.com")
    sheet = Sheet.guessed(ideathon, "teams", read_table(xlsx([
        ["Team", "Member 1 name", "Member 1 KL ID", "Member 1 email"], ["Rockets", "Asha Rao", "2300000001", ""],
        ["Comets", "Ravi Kumar", "2300000002", "clash@example.com"], ["Stars", "Kiran Das", "2300000001", ""]])))
    before = Person.objects.count()
    found = services.try_out(sheet)
    assert list(found.skipped) == [4, 3] and "is also in row 2" in found.skipped[4][0] and found.skipped[3][0].startswith("Row 3, member 1:")
    assert (found.created, len(found.added)) == (1, 1) and Person.objects.count() == before and not Team.objects.exists()
    assert services.bring_in(sheet).created == 1 and Team.objects.get().name == "Rockets"


def test_two_taps_bring_the_rows_in_once(client, ideathon, upload, admin_user):
    steps = upload(ideathon, "students", PEOPLE)
    item = ImportUpload.objects.get()
    late = ImportUpload.objects.get()  # what the second tap has read before the first one was done
    services.finish(item, services.open_sheet(item, services.table_of(item)), by=admin_user, tell=True)
    assert item.result["emailed"] == 2 and told() == {"2300000001@kluniversity.in", "2300000002@kluniversity.in"}
    Registration.objects.all().delete()
    services.finish(late, services.open_sheet(late, services.table_of(late)), by=admin_user, tell=True)
    assert not Registration.objects.exists() and late.imported_at is None and len(told()) == 2
    page = words(client.post(steps, {"action": "import"}).content.decode())  # and a page that was still open shows what became of it
    assert "2 people added." in page and "2 people get an email that says so." in page


def test_nobody_hears_of_a_draft(client, make_event, upload):
    draft = make_event(kind="session", status="draft")
    steps = upload(draft, "students", PEOPLE)
    checked = words(client.post(steps, {"action": "check"}).content.decode())
    assert "the 2 new people don't get an email now" in checked and 'name="email_new"' not in checked
    assert "emailed" not in words(client.post(steps, {"action": "import", "email_new": "1"}, follow=True).content.decode()) and not told()


def test_where_a_leader_can_tell_the_others_nobody_is_emailed_unless_somebody_asks_for_it(client, ideathon, upload, admin_user, organiser):
    steps = upload(ideathon, "students", PEOPLE)
    checked = client.post(steps, {"action": "check"}).content.decode()
    assert 'name="email_new" value="1" class' in checked and "write only to the leader of each team once everything is right." in words(checked)
    page = client.post(steps, {"action": "import"}, follow=True).content.decode()
    to_the_leaders = reverse("event_invites", args=[ideathon.slug])
    assert not told() and "Nobody has heard about it yet" in page and "They tell the others." in words(page) and to_the_leaders in page
    client.force_login(organiser)  # who may upload sheets there, and can't write emails
    assert "Nobody has heard" not in client.get(steps).content.decode()


def test_at_an_event_without_teams_everyone_new_is_emailed(client, make_event, upload, settings):
    session = make_event(kind="session")
    checked = client.post(upload(session, "students", PEOPLE), {"action": "check"}).content.decode()
    assert 'name="email_new" value="1" checked' in checked and "go out today" not in words(checked)
    settings.MAIL_DAILY_CAP = settings.MAIL_CODE_RESERVE + 1  # one email a day besides the codes
    steps = upload(session, "students", PEOPLE)
    checked = client.post(steps, {"action": "check"}).content.decode()
    assert 'name="email_new" value="1" class' in checked and "1 of them go out today, the rest tomorrow." in words(checked)
    page = words(client.post(steps, {"action": "import"}, follow=True).content.decode())
    assert not told() and "Nobody has heard about it yet Write to them how to sign in." in page


def test_a_row_that_stays_out_leaves_nothing_behind(ideathon, make_person):
    """Not even the team that it names: whoever gets in first leads that one."""
    asha, ravi = make_person(student_id="2300000001", email="asha@example.com"), make_person(student_id="2300000002", email="ravi@example.com")
    kept = Team.objects.create(event=ideathon, name="Rockets", number="2")
    report = bring_in(ideathon, "students", xlsx([
        ["Name", "KL ID", "Email", "Team No", "Team Name"], ["Not Asha", "2300000003", asha.email, 1, "Ghosts"], ["Not Ravi", "2300000004", ravi.email, 2, "Comets"],
        ["Kiran Das", "2300000005", "", 2, ""], ["Divya Nair", "2300000006", "", 2, ""]]), team_mode="number_named")
    assert list(report.skipped) == [2, 3] and "belongs to" in report.skipped[2][0] and report.created == 2
    assert report.warnings == ["Team number 2 is called \"Comets\" from now on, not \"Rockets\"."]
    team = Team.objects.get()
    assert (team, team.name) == (kept, "Comets") and team.members.get(is_leader=True).registration.person.full_name == "Kiran Das"


def test_a_judge_gets_the_teams_of_a_room_but_not_the_one_they_mentor(make_event, make_person):
    hackathon = make_event(kind="hackathon")
    judge, _ = give_job(hackathon, make_person(full_name="Dr. Rao", kind="faculty"), Job.JUDGE)
    room, own, empty = (Room.objects.create(event=hackathon, name=name) for name in ("L502", "L503", "L504"))
    for name, where, mentor in (("Rockets", room, None), ("Comets", room, judge.person), ("Stars", own, judge.person)):
        Team.objects.create(event=hackathon, name=name, room=where, mentor=mentor)
    make_round(hackathon, "Final")
    report = bring_in(hackathon, "allocations", xlsx([["Judge", "Room"], *([judge.person.email, name] for name in (room.name, own.name, empty.name))]))
    assert Assignment.objects.get().team.name == "Rockets" and report.created == 1
    assert report.warnings == ["Row 2: Dr. Rao does not get Comets: they mentor this team."]
    assert report.problems == ["Row 3: Dr. Rao does not get Stars: they mentor this team.", "Row 4: no team is in L504 yet."]


def test_a_long_sheet_does_not_take_for_ever(make_event, make_person):
    """What a row costs must stay small, because a hackathon brings 700 people in one sheet."""
    hackathon, mentor = make_event(kind="hackathon", teams=(1, 5)), make_person(kind="faculty")
    heading = ["Name", "KL ID", "Phone", "Team No", "Team Name", "Project title", "Room", "Mentor"]

    def asked(first, rows) -> int:
        people = [[f"Student {n}", 2300000000 + n, 9000000000 + n, n // 5, f"Team {n // 5}", f"Idea {n // 5}", f"L{500 + n // 25}", mentor.email] for n in range(first, first + rows)]
        with CaptureQueriesContext(connection) as questions:
            assert bring_in(hackathon, "students", xlsx([heading, *people]), team_mode="number_named").problems == []
        return len(questions)

    assert (asked(100, 40) - asked(200, 10)) / 30 < 30  # so many questions to the database for one more row
    assert (asked(100, 40) - asked(200, 10)) / 30 < 14  # and so many when nothing is new
    assert hackathon.registrations.count() == 50 and hackathon.teams.count() == 10


# --- The words, and the rooms --------------------------------------------------------------------------------------


def test_how_many_of_what(ideathon, make_event):
    hackathon = make_event(kind="hackathon")
    said = {(event.kind_id, kind): (kind_of(event, kind).count(1), kind_of(event, kind).count(2)) for event in (ideathon, hackathon) for kind in ("students", "faculty", "people", "allocations")}
    for event in ("ideathon", "hackathon"):
        assert said[event, "students"] == said[event, "people"] == ("1 person", "2 people")
        assert said[event, "faculty"] == ("1 judge", "2 judges") and said[event, "allocations"] == ("1 team to mark", "2 teams to mark")


def test_what_came_in_has_a_page_to_see_it_on(client, ideathon, make_event, admin_user):
    client.force_login(admin_user)
    for event in (ideathon, make_event(kind="pitching"), make_event(kind="hackathon")):
        for kind in kinds_for(event, admin=True):
            assert client.get(reverse(kind_of(event, kind).page, args=[event.slug])).status_code == 200, (event.kind_id, kind)


@pytest.mark.parametrize("kind", ["hackathon", "ideathon"])
def test_a_room_can_go_although_a_judge_marks_a_team_in_it(make_event, make_person, kind):
    event = make_event(kind=kind)
    room = Room.objects.create(event=event, name="L502")
    team = Team.objects.create(event=event, name="Rockets", room=room)
    judge, _ = give_job(event, make_person(kind="faculty"), Job.JUDGE)
    Assignment.objects.create(round=make_round(event, "Round 1"), faculty=judge, team=team)
    delete_room(room)
    team.refresh_from_db()
    assert team.room is None and judge.assignments.get().team == team and not event.rooms.exists()


def test_a_list_of_teams_may_have_a_row_per_person_or_a_row_per_team(client, ideathon, make_event, upload):
    per_person = [["Team", "KL ID", "Student name"], ["Kites", "2300000001", "Asha Rao"], ["Kites", "2300000002", "Ravi Kumar"], ["Owls", "2300000003", "Mira Das"]]
    per_team = [["Team name", "Leader name", "Leader KL ID", "Member 2 name", "Member 2 KL ID"], ["Larks", "Om Bose", "2300000004", "Ira Nair", "2300000005"]]
    page = client.get(steps := upload(ideathon, "teams", per_person))
    assert "Your file has one row per person" in main_words(page) and ImportUpload.objects.latest("pk").kind == "students"
    client.post(steps, {"action": "import"})
    page = client.get(steps := upload(ideathon, "students", per_team))
    assert "Your file has one row per team" in main_words(page) and ImportUpload.objects.latest("pk").kind == "teams"
    client.post(steps, {"action": "import"})
    assert {team.name: team.members.count() for team in Team.objects.all()} == {"Kites": 2, "Owls": 1, "Larks": 2}
    # Whatever says nothing about teams, or reads well the way it was chosen, stays what it was.
    session = make_event(kind="session")
    for event, kind, rows in ((ideathon, "students", PEOPLE), (ideathon, "teams", per_team), (ideathon, "students", per_person), (session, "students", per_person)):
        page = client.get(upload(event, kind, rows))
        assert ImportUpload.objects.latest("pk").kind == kind and "Your file has" not in main_words(page)


def test_the_headings_of_another_row_tell_what_the_list_is(client, ideathon, upload):
    steps = upload(ideathon, "teams", [["Teams of the CSE department"], ["Team", "KL ID", "Name"], ["Kites", "2300000001", "Asha Rao"]])
    assert ImportUpload.objects.get().kind == "teams"
    client.post(steps, {"action": "sheet", "sheet": "Sheet1", "header_row": "2"})
    assert ImportUpload.objects.get().kind == "students"
