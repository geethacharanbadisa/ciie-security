"""Asking to be faculty: nothing changes before the yes, who may give it, and the account that somebody may have already."""

import pytest
from django.urls import reverse

from access.models import FacultyRequest
from access.selectors import accounts_like, requests_to_answer
from access.services import RequestError, approve_request, ask_to_be_faculty, change_job, give_job, reject_request
from mailer.models import OutboxEmail
from people.models import Person
from tests.mailbag import read_by
from tests.reading import words

pytestmark = pytest.mark.django_db
Status = FacultyRequest.Status
DETAILS = {"full_name": "Dr. New", "employee_id": "KLF500", "department": "CSE", "designation": "Assistant Professor", "phone": "9000000500"}


@pytest.fixture
def pitching(make_event):
    return make_event(kind="pitching", title="Pitch Night")


@pytest.fixture
def new(make_person):
    """Has an account like a student's."""
    return make_person(full_name="Dr. New", email="new@kluniversity.in")


def test_from_asking_to_the_yes(page_of, client, pitching, new, admin_user):
    assert client.get(reverse("faculty_register"))["Location"].startswith(reverse("signin"))
    page = page_of(new, "faculty_register", send=DETAILS | {"event": pitching.pk})
    assert "Your request is on its way." in words(page) and "Waiting for an admin" in words(page) and "to judge Pitch Night" in words(page)
    page_of(new, "faculty_register", send=DETAILS)  # once more, from another tab
    asked = new.faculty_requests.get()
    assert (asked.status, asked.event) == (Status.PENDING, pitching) and not new.jobs.exists()
    assert not Person.objects.get(pk=new.pk).is_faculty and page_of(new, "event_judges", pitching.slug) == 403

    page = words(page_of(admin_user, "faculty_requests"))
    for said in ("Dr. New", "Assistant Professor, CSE", "KLF500", "new@kluniversity.in", "9000000500", "Pitch Night"):
        assert said in page, said
    page = words(page_of(admin_user, "faculty_request_answer", asked.pk, send={"answer": "yes", "note": "Welcome"}))
    assert "Dr. New is faculty now, and gets an email about it." in page and "Nobody waits for an answer." in page and "Admin Example" in page
    asked.refresh_from_db()
    new.refresh_from_db()
    assert asked.status == Status.APPROVED and asked.decided_by == admin_user and asked.decided_at
    assert new.is_faculty and (new.employee_id, new.designation) == ("KLF500", "Assistant Professor")
    assert [(job.job, job.event, job.given_by) for job in new.jobs.all()] == [("judge", pitching, admin_user)]
    email = read_by(new)
    assert "You're registered as faculty" in email and "You are a judge at Pitch Night." in email and "Welcome" in email
    assert client.get(reverse("faculty_register"), follow=True).status_code == 200 and "You are faculty already." in words(page_of(new, "faculty_register"))


def test_a_no_leaves_the_account_as_it_was(page_of, new, admin_user):
    asked = ask_to_be_faculty(new, **DETAILS)
    assert "Dr. New gets an email that it isn't approved." in words(
        page_of(admin_user, "faculty_request_answer", asked.pk, send={"answer": "no", "note": "Please ask the dean first"}))
    new.refresh_from_db()
    assert not new.is_faculty and new.employee_id == "" and "Please ask the dean first" in read_by(new)
    assert "Somebody has answered this request already." in words(page_of(admin_user, "faculty_request_answer", asked.pk, send={"answer": "yes"}))
    page = words(page_of(new, "faculty_register"))
    assert "Your last request was not approved: Please ask the dean first. You can ask again." in page
    assert ask_to_be_faculty(new, **DETAILS).is_waiting


def test_for_somebody_new_these_are_their_details_too(make_person):
    new = make_person(full_name="", phone="", profile_completed_at=None)
    ask_to_be_faculty(new, **DETAILS)
    new.refresh_from_db()
    assert (new.full_name, new.phone, new.branch, new.designation) == ("Dr. New", "9000000500", "CSE", "Assistant Professor") and new.profile_complete
    with pytest.raises(RequestError, match="waiting for an admin already"):
        ask_to_be_faculty(new, **DETAILS)


def test_an_account_that_somebody_may_have_already(page_of, make_person, admin_user):
    kavya = make_person(full_name="Dr. Kavya", kind="faculty", employee_id="KLF500")
    listed = make_person(full_name="Listed With It", contact_email="new@gmail.com")
    new = make_person(full_name="Dr. K", email="new@gmail.com")
    asked = ask_to_be_faculty(new, **DETAILS | {"employee_id": "klf500"})
    assert accounts_like(asked) == [kavya, listed]
    page = page_of(admin_user, "faculty_requests")
    assert "already have an account with this email or employee ID" in words(page) and reverse("admin_person", args=[kavya.pk]) in page
    page = words(page_of(admin_user, "faculty_request_answer", asked.pk, send={"answer": "yes"}))
    assert "Dr. Kavya and Listed With It already have an account with this email or employee ID." in page
    assert not Person.objects.get(pk=new.pk).is_faculty
    page_of(admin_user, "faculty_request_answer", asked.pk, send={"answer": "yes", "is_somebody_else": "1"})
    new.refresh_from_db()
    assert new.is_faculty and new.employee_id == "" and Person.objects.get(employee_id="KLF500") == kavya


def test_organisers_answer_for_their_own_event_and_only_with_the_switch(page_of, make_event, make_person, pitching, organiser):
    other, lead = make_event(kind="ideathon", title="Idea Sprint"), make_person(full_name="Lead")
    mine, theirs, nowhere = [ask_to_be_faculty(make_person(full_name=name), **DETAILS | {"full_name": name, "employee_id": name, "event": event})
                             for name, event in (("Mine", pitching), ("Theirs", other), ("Nowhere", None))]
    job, _ = give_job(pitching, lead, "organiser")
    for person in (organiser, lead, mine.person):
        assert page_of(person, "faculty_requests") == page_of(person, "faculty_request_answer", mine.pk, send={"answer": "yes"}) == 403
    change_job(job, switches={"approve_requests": True})
    page = page_of(lead, "faculty_requests")
    assert "Mine" in page and "Theirs" not in page and "Nowhere" not in page and list(requests_to_answer(lead)) == [mine]
    assert page_of(lead, "faculty_request_answer", theirs.pk, send={"answer": "yes"}) == 404
    assert "Mine is faculty now" in words(page_of(lead, "faculty_request_answer", mine.pk, send={"answer": "yes"}))
    assert set(FacultyRequest.objects.waiting()) == {theirs, nowhere}


def test_the_overview_of_a_hackathon_says_how_many_wait(page_of, make_event, organiser, admin_user, new):
    hackathon = make_event(kind="hackathon")
    job, _ = give_job(hackathon, organiser, "organiser")
    ask_to_be_faculty(new, **DETAILS | {"event": hackathon})
    assert "1 faculty request waiting." in words(page_of(admin_user, "hackathon_dashboard", hackathon.slug))
    assert "faculty request" not in words(page_of(organiser, "hackathon_dashboard", hackathon.slug))
    change_job(job, switches={"approve_requests": True})
    assert "1 faculty request waiting." in words(page_of(organiser, "hackathon_dashboard", hackathon.slug))


def test_only_events_with_judges_that_are_still_to_come_can_be_picked(page_of, make_event, make_person, pitching):
    make_event(kind="session", title="Git Talk")
    make_event(kind="ideathon", title="Still a draft", status="draft")
    page = page_of(make_person(), "faculty_register")
    assert "Pitch Night" in page and "Git Talk" not in page and "Still a draft" not in page


def test_nothing_is_sent_when_the_answer_makes_no_sense(page_of, new, admin_user):
    asked = ask_to_be_faculty(new, **DETAILS)
    for sent in ({}, {"answer": "maybe"}, {"answer": "yes", "note": "x" * 501}):
        page_of(admin_user, "faculty_request_answer", asked.pk, send=sent)
    assert page_of(admin_user, "faculty_request_answer", asked.pk) == 405
    asked.refresh_from_db()
    assert asked.is_waiting and not OutboxEmail.objects.exists()
    reject_request(asked, by=admin_user)
    with pytest.raises(RequestError):
        approve_request(asked, by=admin_user)
