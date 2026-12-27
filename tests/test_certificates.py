"""Certificates: who gets one, what stands on it, giving them out, and the page that says whether one is real."""

import re
from datetime import timedelta
from io import BytesIO

import pytest
from django.urls import reverse
from django.utils import timezone
from PIL import Image, ImageDraw

from access.models import EventJob
from access.services import change_job, give_job
from attendance.services import list_to_tick, untick
from certificates.ink import NoSignature, ink_only
from certificates.letters import fitted, missing_letters, width
from certificates.models import Certificate
from certificates.pens import pdf_of
from certificates.selectors import award_behind, awards, events_with_one_for, sheet_of
from certificates.services import give_out, set_rules, set_signers, signers_from, take_back, with_certificates
from hackathon.bulk import clear_students_and_teams
from people.models import Person
from results.services import choose, hide, show
from tests.reading import main_words, words
from tests.ticking import tick_here

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("certificates_are_ready")]
Job, Reason = EventJob.Job, Certificate.Reason


@pytest.fixture
def over(make_event, organiser):
    """An ideathon of yesterday."""
    ends = timezone.localtime().replace(hour=13, minute=0, second=0, microsecond=0) - timedelta(days=1)
    event = make_event(kind="ideathon", title="Idea Sprint", starts_at=ends - timedelta(hours=3), ends_at=ends)
    give_job(event, organiser, Job.ORGANISER)
    return event


@pytest.fixture
def came(team_of, over, organiser):
    """Asha and Ravi, in teams of their own, were there. Kiran has a place and wasn't."""
    places = {}
    for name, team in (("Asha Rao", "Rocket"), ("Ravi Teja", "Comet"), ("Kiran", "Lotus")):
        _, places[name.split()[0]] = team_of(over, name, team)
    for name in ("Asha", "Ravi"):
        tick_here(places[name], by=organiser)
    return places


def let_win(event, place, name="1st place", by=None) -> None:
    """This place gets a prize, and the winners are on the event's page."""
    choose(event, [(name, [place])], by=by)
    show(event, by=Person.objects.create_user(email=f"{Person.objects.count()}@example.com"))


def who_for(event, person=None) -> list[tuple]:
    return [(award.person.full_name, award.reason, award.prize or award.team or award.jobs) for award in awards(event, person)]


def sheet(event, person):
    [(certificate, award)] = with_certificates(event, awards(event, person))
    return sheet_of(certificate, award)


def own_page(client, event, person) -> str:
    client.force_login(person)
    return main_words(client.get(reverse("own_certificate", args=[event.slug])))


# --- Who gets one -------------------------------------------------------------------------------------


def test_everyone_who_was_there_gets_one(over, came):
    assert who_for(over) == [("Asha Rao", Reason.CAME, "Rocket"), ("Ravi Teja", Reason.CAME, "Comet")]
    assert who_for(over, came["Kiran"].person) == [] and len(who_for(over, came["Ravi"].person)) == 1


def test_a_winner_gets_the_one_for_the_prize(over, came, organiser):
    choose(over, [("1st place", [came["Ravi"]])], by=organiser)
    assert who_for(over)[0][1] == Reason.CAME  # nobody has looked at the winners a second time yet
    show(over, by=came["Kiran"].person)
    assert who_for(over) == [("Ravi Teja", Reason.WON, "1st place"), ("Asha Rao", Reason.CAME, "Rocket")]


def test_whoever_helps_gets_one_only_if_the_organisers_want_that(over, came, organiser, judge_at, make_person):
    judge = judge_at(over, "Dr. Nisha")
    give_job(over, organiser, Job.JUDGE)
    gone, _ = give_job(over, make_person(full_name="Went Away"), Job.VOLUNTEER)
    change_job(gone, is_active=False)
    assert len(who_for(over)) == 2
    set_rules(over, helpers_too=True)
    assert who_for(over)[2:] == [("Dr. Nisha", Reason.HELPED, ("judge",)), ("Organiser One", Reason.HELPED, ("organiser", "judge"))]
    assert who_for(over, judge.person) == [("Dr. Nisha", Reason.HELPED, ("judge",))]


# --- What stands on it --------------------------------------------------------------------------------


def test_the_words_on_a_certificate(over, came, organiser, judge_at):
    asha, ravi = came["Asha"].person, came["Ravi"].person
    asha.student_id = "2300012345"
    asha.save()
    let_win(over, came["Ravi"], "Best idea", by=organiser)
    set_rules(over, helpers_too=True)
    day = timezone.localdate(over.starts_at).strftime("%-d %B %Y")

    plain, prize, thanks = sheet(over, asha), sheet(over, ravi), sheet(over, organiser)
    assert (plain.title, plain.name, plain.number) == ("Certificate of Participation", "Asha Rao", "KL ID 2300012345")
    assert (plain.did, plain.event, plain.when) == ("took part with the team Rocket in", "Idea Sprint", f"on {day}")
    assert (prize.title, prize.did, prize.prize, prize.at) == ("Certificate of Achievement", "won the prize", "Best idea", "with the team Comet at")
    assert prize.number == "Somewhere College"  # who has no KL ID
    assert (thanks.title, thanks.did) == ("Certificate of Appreciation", "helped as an organiser at")
    assert re.fullmatch(r"http://\S+/c/[2-9A-Z]{4}-[2-9A-Z]{4}/", plain.address)


@pytest.mark.parametrize("first, last, says", [
    ((2027, 1, 10), (2027, 1, 10), "on 10 January 2027"),
    ((2027, 1, 10), (2027, 1, 12), "from 10 to 12 January 2027"),
    ((2027, 1, 30), (2027, 2, 2), "from 30 January to 2 February 2027"),
    ((2026, 12, 31), (2027, 1, 1), "from 31 December 2026 to 1 January 2027"),
])
def test_the_days_on_it(make_event, make_person, first, last, says):
    at = timezone.localtime().replace(hour=10, minute=0)
    event = make_event(starts_at=at.replace(year=first[0], month=first[1], day=first[2]), ends_at=at.replace(year=last[0], month=last[1], day=last[2]))
    set_rules(event, helpers_too=True)
    helper, _ = give_job(event, make_person(full_name="Helper"), Job.VOLUNTEER)
    assert sheet(event, helper.person).when == says


def test_long_words_still_fit():
    name = "Venkata Subrahmanyam Lakshmi Narasimha Mohammed Abdul Rahman Fakhruddin Ali Khan"
    for words_, lines in (("Asha Rao", 1), ("Venkata Sai Narasimha Rao Chowdary", 1), (name, 2), ("A" * 150, 2)):
        shown, size = fitted(words_, 42, 640, smallest=26, in_two=23)
        assert len(shown) == lines and "".join(shown).replace(" ", "") == words_.replace(" ", "")
        assert max(width(line, size) for line in shown) <= 640.01
    assert fitted("Asha Rao", 42, 640, smallest=26, in_two=23) == (["Asha Rao"], 42)


def test_letters_that_a_certificate_cannot_show():
    assert missing_letters("Asha Rao-D'Souza, José Müller Łukasz") == ""
    assert missing_letters("ఆశ రావు") != "" and missing_letters("Asha 🚀") == "🚀"


# --- Giving them out, and opening one's own -------------------------------------------------------------


def test_from_giving_out_to_the_download(client, over, came, organiser):
    page, asha = reverse("event_certificates", args=[over.slug]), came["Asha"].person
    assert "Not yet The organisers haven't given out the certificates." in own_page(client, over, asha)
    client.force_login(organiser)
    said = main_words(client.get(page))
    assert "2 people wait for theirs" in said and "The winners are not on the event's page yet." in said and "Who gets one (2)" in said
    client.post(reverse("event_certificates_give", args=[over.slug]), {"out": "1"})
    said = main_words(client.get(page))
    assert "They are out 2 people can open theirs. Organiser One did this on" in said

    said = own_page(client, over, asha)
    assert "Your certificate Is your name right? It is Asha Rao ." in said and "took part with the team Rocket in Idea Sprint" in said
    certificate = Certificate.objects.get(person=asha)
    file = client.get(reverse("certificate_pdf", args=[certificate.code_in_words]))
    assert file["Content-Type"] == "application/pdf" and file.content.startswith(b"%PDF")
    assert file["Content-Disposition"] == f'attachment; filename="{over.slug}-certificate-asha-rao.pdf"'
    own_page(client, over, asha)
    assert Certificate.objects.get(person=asha) == certificate  # the same one every time

    assert "There is none for you You are not on the list of who was there." in own_page(client, over, came["Kiran"].person)
    client.force_login(organiser)
    client.post(reverse("event_certificates_give", args=[over.slug]), {"out": "0"})
    assert "Not yet" in own_page(client, over, asha)


def test_the_example_for_the_organisers_has_a_code_that_works(client, over, came, organiser, make_event):
    def example(event):
        return client.get(reverse("event_certificates", args=[event.slug])).content.decode().split("<figure")[1].split("</figure>")[0]

    client.force_login(organiser)
    shown = example(over)
    assert "Asha Rao" in shown and Certificate.objects.get(person=came["Asha"].person).code_in_words in shown and "made up" not in shown
    coming = make_event(kind="session", slug="coming")
    give_job(coming, organiser, Job.ORGANISER)
    assert "The name and the code on this one are made up." in words(example(coming)) and not coming.certificates.exists()


def test_given_out_before_the_event_they_wait_until_it_is_over(client, make_event, place_of, organiser):
    event = make_event(kind="session", title="Git Session")
    give_job(event, organiser, Job.ORGANISER)
    place = place_of(event, "Asha")
    tick_here(place, by=organiser)
    give_out(event, by=organiser)
    assert "once the event is over" in own_page(client, event, place.person)
    assert not events_with_one_for(place.person).exists()
    client.force_login(organiser)
    assert "Ready to go out Everyone who comes can open theirs once the event is over." in main_words(client.get(reverse("event_certificates", args=[event.slug])))
    type(event).objects.update(starts_at=timezone.now() - timedelta(hours=3), ends_at=timezone.now() - timedelta(minutes=1))
    assert "took part in Git Session" in own_page(client, event, place.person)
    assert list(events_with_one_for(place.person)) == [event]


def test_where_a_certificate_waits_for_someone(over, came, organiser, make_event):
    give_out(over, by=organiser)
    make_event(kind="session", title="Another one")
    assert [list(events_with_one_for(came[name].person)) for name in ("Asha", "Kiran")] == [[over], []]
    assert not events_with_one_for(organiser).exists()
    set_rules(over, helpers_too=True)
    let_win(over, came["Kiran"], by=organiser)  # a prize for someone whom nobody ticked
    assert list(events_with_one_for(organiser)) == list(events_with_one_for(came["Kiran"].person)) == [over]
    take_back(over)
    assert not events_with_one_for(came["Asha"].person).exists()


def test_there_is_no_page_without_the_block_or_for_a_draft(client, make_event, make_person):
    person = make_person()
    client.force_login(person)
    normal, draft = make_event(), make_event(kind="session", status="draft")
    for event in (normal, draft):
        assert client.get(reverse("own_certificate", args=[event.slug])).status_code == 404
    cancelled = make_event(kind="session", status="cancelled")
    assert "This event was cancelled" in own_page(client, cancelled, person)


def test_everyone_gives_their_details_before_they_see_theirs(client, over, came, organiser):
    give_out(over, by=organiser)
    Person.objects.update(profile_completed_at=None)
    client.force_login(came["Asha"].person)
    page = reverse("own_certificate", args=[over.slug])
    assert client.get(page)["Location"] == f"{reverse('profile')}?next={page}"


def test_a_name_comes_first(client, over, came, organiser):
    give_out(over, by=organiser)
    Person.objects.filter(pk=came["Asha"].person_id).update(full_name="")
    Person.objects.filter(pk=came["Ravi"].person_id).update(full_name="రవి తేజ")
    asha, ravi = (Person.objects.get(pk=came[name].person_id) for name in ("Asha", "Ravi"))
    assert "First your name It stands on your certificate, and the website doesn't know it yet." in own_page(client, over, asha)
    assert "Write it in English letters." in own_page(client, over, ravi)
    client.force_login(organiser)
    said = main_words(client.get(reverse("event_certificates", args=[over.slug])))
    assert "2 names need a look" in said and "No name yet" in said and "Not in English letters" in said
    assert client.get(reverse("event_certificates_pdf", args=[over.slug])).status_code == 404  # there is nothing to print yet
    code = Certificate.objects.get(person=ravi).code
    assert client.get(reverse("certificate_pdf", args=[code])).status_code == 404


def test_all_of_them_to_print(client, over, came, organiser):
    let_win(over, came["Ravi"], by=organiser)
    client.force_login(organiser)
    page, pages = reverse("event_certificates_pdf", args=[over.slug]), lambda file: int(re.search(rb"/Count (\d+)", file.content)[1])
    assert pages(client.get(page)) == 2 and pages(client.get(page + "?only=won")) == 1
    assert client.get(page + "?only=nonsense").status_code == 404


def test_only_who_may_edit_the_event_sees_these_pages(client, over, came, make_person):
    volunteer, floor = make_person(full_name="Volunteer"), make_person(full_name="Floor")
    give_job(over, volunteer, Job.VOLUNTEER)
    row, _ = give_job(over, floor, Job.ORGANISER)
    change_job(row, switches={"edit_event": False})
    for person in (volunteer, floor, came["Asha"].person):
        client.force_login(person)
        for name in ("event_certificates", "event_certificates_who_signs", "event_certificates_pdf"):
            assert client.get(reverse(name, args=[over.slug])).status_code == 403
        assert client.post(reverse("event_certificates_give", args=[over.slug]), {"out": "1"}).status_code == 403


# --- Whether one is real --------------------------------------------------------------------------------


def test_anyone_can_check_one(client, over, came, organiser):
    asha = came["Asha"].person
    [(certificate, _)] = with_certificates(over, awards(over, asha))
    page = reverse("certificate_check", args=[certificate.code_in_words])
    said = main_words(client.get(page))  # nobody is signed in, and it doesn't matter whether they are given out
    assert "This certificate is real Asha Rao" in said and "Took part with the team Rocket in Idea Sprint on" in said
    assert client.get(reverse("certificate_look_up") + f"?code= {certificate.code.lower()} ")["Location"] == reverse("certificate_check", args=[certificate.code])

    unknown = client.get(reverse("certificate_look_up") + "?code=abcd efg", follow=True)
    assert unknown.status_code == 404 and "No certificate has this code" in main_words(unknown) and 'value="abcd-efg"' in unknown.content.decode()
    assert "Is this certificate real?" in main_words(client.get(reverse("certificate_look_up")))

    untick(list_to_tick(over), came["Asha"], by=organiser)
    answer = client.get(page)
    assert answer.status_code == 404 and "This certificate doesn't count" in main_words(answer) and "Asha" not in words(answer.content.decode())
    assert client.get(reverse("certificate_pdf", args=[certificate.code])).status_code == 404


def test_the_one_for_a_prize_counts_while_the_prize_does(over, came, organiser):
    ravi = came["Ravi"].person
    [(plain, _)] = with_certificates(over, awards(over, ravi))
    let_win(over, came["Ravi"], by=organiser)
    [(prize, _)] = with_certificates(over, awards(over, ravi))
    assert plain != prize and award_behind(plain) and award_behind(prize).prize == "1st place"  # whoever has the plain one was there too
    hide(over)
    assert award_behind(plain) and award_behind(prize) is None


def test_removing_everyone_takes_their_certificates_along(over, came, organiser):
    give_job(over, came["Ravi"].person, Job.VOLUNTEER)
    set_rules(over, helpers_too=True)
    with_certificates(over, awards(over))
    assert over.certificates.count() == 4  # Asha, Ravi twice, and the organiser
    clear_students_and_teams(over)
    assert {(one.person.full_name, one.reason) for one in over.certificates.all()} == {
        ("Ravi Teja", Reason.HELPED), (organiser.full_name, Reason.HELPED)}
    assert not Person.objects.filter(full_name="Asha Rao").exists()  # nothing else holds the account


# --- Who signs -----------------------------------------------------------------------------------------


def a_photo(kind="JPEG", paper=(205, 203, 198), ink=(25, 35, 90)) -> BytesIO:
    """A signature on paper, with some of the table beside it."""
    photo = Image.new("RGB", (900, 600), paper)
    draw = ImageDraw.Draw(photo)
    draw.rectangle((0, 0, 40, 600), fill=(60, 45, 30))
    draw.line([(200 + 5 * i, 300 + (80 if i % 9 < 4 else -60)) for i in range(100)], fill=ink, width=7)
    file = BytesIO()
    photo.save(file, kind)
    file.seek(0)
    file.name = f"signature.{kind.lower()}"
    return file


def save_signers(client, event, *signers, **more):
    data = {"signer-TOTAL_FORMS": 2, "signer-INITIAL_FORMS": 0, **more}
    for number, (name, role, file) in enumerate(signers):
        data |= {f"signer-{number}-name": name, f"signer-{number}-role": role} | ({f"signer-{number}-signature": file} if file else {})
    return client.post(reverse("event_certificates_who_signs", args=[event.slug]), data, follow=True)


def test_a_signature_comes_out_of_a_photo():
    signature = Image.open(BytesIO(ink_only(a_photo())))
    assert signature.width <= 600 and signature.height <= 240 and signature.width > 2.5 * signature.height  # the table is not on it
    colours = [pixel for pixel in signature.get_flattened_data() if pixel[3] > 200]
    red, green, blue, _ = colours[0]
    assert blue > red and blue > green and signature.getpixel((0, signature.height // 2))[3] < 255
    clear = Image.new("RGBA", (300, 100), (0, 0, 0, 0))
    ImageDraw.Draw(clear).line([(20, 80), (280, 20)], fill=(0, 0, 0, 255), width=8)
    file = BytesIO()
    clear.save(file, "PNG")
    assert Image.open(BytesIO(ink_only(file))).width > 200
    for bad, why in ((BytesIO(b"not a picture"), "not a picture"), (a_photo(ink=(205, 203, 198)), "no signature to see")):
        with pytest.raises(NoSignature, match=why):
            ink_only(bad)


def test_choosing_who_signs(client, over, came, organiser):
    client.force_login(organiser)
    said = main_words(save_signers(client, over, ("Dr. Meera Nair", "Director", a_photo()), ("Rohit Varma", "Student lead", None), helpers_too="on"))
    assert "Dr. Meera Nair and Rohit Varma sign. Whoever helps gets one too." in said
    meera, rohit = over.signers.all()
    assert bytes(meera.signature).startswith(b"\x89PNG") and rohit.signature is None
    assert [signature.name for signature in sheet(over, came["Asha"].person).signatures] == ["Dr. Meera Nair", "Rohit Varma"]
    assert pdf_of([sheet(over, came["Asha"].person)], "One").startswith(b"%PDF")

    # The other way round, and without choosing the file again: a signature stays with its name, and only with that one.
    save_signers(client, over, ("Rohit Varma", "", None), ("Dr. Meera Nair", "Director", None))
    assert [(signer.name, bool(signer.signature)) for signer in over.signers.all()] == [("Rohit Varma", False), ("Dr. Meera Nair", True)]
    save_signers(client, over, ("Someone Else", "Director", None))
    assert [(signer.name, bool(signer.signature)) for signer in over.signers.all()] == [("Someone Else", False)]


def test_what_is_wrong_with_who_signs(client, over, organiser):
    client.force_login(organiser)
    notes = BytesIO(b"some words")
    notes.name = "notes.txt"
    assert "Whose is it?" in main_words(save_signers(client, over, ("", "Director", None)))
    assert "This is not a picture." in main_words(save_signers(client, over, ("Meera", "", notes)))
    assert not over.signers.exists()


def test_the_same_people_sign_as_last_time(client, over, make_event, organiser):
    set_signers(over, [{"name": "Dr. Meera Nair", "role": "Director", "signature": ink_only(a_photo())}])
    event, theirs = make_event(kind="session", title="Next one"), make_event(kind="session", title="Not theirs")
    set_signers(theirs, [{"name": "A stranger", "role": "", "signature": None}])
    give_job(event, organiser, Job.ORGANISER)
    client.force_login(organiser)
    page = reverse("event_certificates_who_signs", args=[event.slug])
    assert "The same as last time? Dr. Meera Nair signed at Idea Sprint." in main_words(client.get(page))
    client.post(reverse("event_certificates_same_signers", args=[event.slug]))
    assert [(signer.name, bool(signer.signature)) for signer in event.signers.all()] == [("Dr. Meera Nair", True)]
    assert "The same as last time?" not in main_words(client.get(page))
    signers_from(theirs, event)
    assert [signer.name for signer in event.signers.all()] == ["A stranger"]
