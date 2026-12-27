from datetime import timedelta

from django.core import mail
from django.utils import timezone

from mailer.letters import send_letters
from mailer.models import OutboxEmail
from mailer.selectors import outlook, stuck, used_for
from mailer.services import enqueue_email, send_one, send_pending, take_back, try_again
from ops.models import SiteSettings


def test_codes_go_first(db, settings):
    settings.MAIL_SEND_INLINE = False
    enqueue_email(to="a@example.com", subject="Reminder", text="r", kind="reminder")
    enqueue_email(to="b@example.com", subject="Code", text="c", kind="code")
    send_pending(limit=1)
    assert mail.outbox[0].subject == "Code"


def test_cap_keeps_room_for_codes(db, settings):
    settings.MAIL_SEND_INLINE = False
    settings.MAIL_DAILY_CAP = 3
    settings.MAIL_CODE_RESERVE = 1
    for i in range(4):
        enqueue_email(to=f"p{i}@example.com", subject=f"Confirm {i}", text="x", kind="confirmation")
    enqueue_email(to="c@example.com", subject="Code", text="c", kind="code")
    send_pending(limit=10)
    sent = OutboxEmail.objects.filter(status="sent")
    assert sent.filter(kind="code").count() == 1
    # Other mail stops once the day's total reaches cap minus reserve (3 - 1 = 2),
    # so one slot is still free for the next code.
    assert sent.filter(kind="confirmation").count() == 1
    assert OutboxEmail.objects.filter(status="queued").count() == 3


def test_pause_holds_everything_but_codes(db, settings):
    settings.MAIL_SEND_INLINE = False
    site = SiteSettings.load()
    site.email_paused = True
    site.save()
    enqueue_email(to="a@example.com", subject="Confirm", text="x", kind="confirmation")
    enqueue_email(to="b@example.com", subject="Code", text="c", kind="code")
    send_pending()
    assert [m.subject for m in mail.outbox] == ["Code"]


def test_failures_are_retried_later(db, settings, monkeypatch):
    settings.MAIL_SEND_INLINE = False
    from django.core.mail import EmailMultiAlternatives

    def boom(self, fail_silently=False):
        raise ConnectionError("provider down")

    monkeypatch.setattr(EmailMultiAlternatives, "send", boom)
    email = enqueue_email(to="a@example.com", subject="Confirm", text="x", kind="confirmation")
    send_pending()
    email.refresh_from_db()
    assert email.status == "queued" and email.attempts == 1 and "provider down" in email.last_error
    assert email.next_attempt_at > email.created_at


def _code_for(name, minutes_ago):
    email = enqueue_email(to=f"{name}@example.com", subject=name, text="123", kind="code", send_now=False)
    OutboxEmail.objects.filter(pk=email.pk).update(created_at=timezone.now() - timedelta(minutes=minutes_ago))
    return email


def test_whoever_asked_first_gets_their_code_first(db, settings):
    settings.MAIL_CODES_PER_MINUTE = settings.MAIL_RATE_PER_MINUTE = 1
    _code_for("second", 1), _code_for("first", 3)
    newest = _code_for("newest", 0)
    enqueue_email(to="a@example.com", subject="Confirm", text="x", kind="confirmation", send_now=False)
    send_one(newest.pk)  # one more email fits into this minute, and it goes to the person who has waited longest
    assert [m.subject for m in mail.outbox] == ["first"]
    settings.MAIL_CODES_PER_MINUTE = 20
    send_one(newest.pk)
    assert [m.subject for m in mail.outbox] == ["first", "second", "newest"]  # and other mail is left to the worker


def test_an_expired_code_is_not_sent(db):
    late, in_time = _code_for("late", 16), _code_for("in time", 14)
    send_pending()
    assert [m.subject for m in mail.outbox] == ["in time"]
    late.refresh_from_db()
    in_time.refresh_from_db()
    assert late.status == "failed" and "expired" in late.last_error and "123" not in late.text_body  # admins see it failed
    assert in_time.status == "sent"


def test_letters_to_many_people_leave_room_for_one_person(db, settings):
    """Changes, then messages, and reminders at last. Codes and login details still go out when there is no more room for them."""
    settings.MAIL_SEND_INLINE = False
    settings.MAIL_DAILY_CAP, settings.MAIL_CODE_RESERVE, settings.MAIL_SINGLE_RESERVE = 8, 2, 3  # 3 to many people, 6 without codes
    for kind in ("reminder", "message", "change", "login", "code"):
        for n in range(2):
            enqueue_email(to="a@example.com", subject=f"{kind} {n}", text="x", kind=kind)
    send_pending()
    assert [m.subject for m in mail.outbox] == ["code 0", "code 1", "change 0", "login 0", "login 1"]
    assert outlook(5).today == 0
    OutboxEmail.objects.filter(status="sent").update(sent_at=timezone.now() - timedelta(hours=25))  # the next day
    assert outlook(5).today == 0  # the five that wait go first
    send_pending()
    assert [m.subject for m in mail.outbox[5:]] == ["change 1", "message 0", "message 1"]


def test_how_long_letters_to_many_people_take(db, settings):
    settings.MAIL_RATE_PER_MINUTE = 20
    in_words = {n: outlook(n).says for n in (300, 301, 738)}
    assert in_words[300] == "The emails go out one after another, for about 15 minutes."
    assert in_words[301] == "The website can only send so many a day: 300 of them go out today, the rest tomorrow."
    assert in_words[738].endswith("300 of them go out today, the rest in the next 2 days.")
    enqueue_email(to="a@example.com", subject="x", text="x", kind="message", send_now=False)
    assert outlook(300).today == 299 and outlook(10).says == "The emails go out in the next minutes."
    OutboxEmail.objects.bulk_create(OutboxEmail(to_email="a@example.com", subject="x", text_body="x", kind="message") for _ in range(299))
    assert outlook(10).says == "The website has sent as many emails as it can today, so they go out tomorrow."
    SiteSettings.objects.update_or_create(defaults={"email_paused": True})
    assert outlook(10).says == "An admin has paused emails. They go out once that is over."


def test_a_letter_that_comes_too_late_is_not_sent(db):
    now = timezone.now()
    late, in_time = (enqueue_email(to=f"{name}@example.com", subject=name, text="It starts soon", kind="reminder", send_now=False,
                                   no_use_after=now + timedelta(minutes=minutes)) for name, minutes in (("late", -1), ("in time", 5)))
    send_pending()
    assert [m.subject for m in mail.outbox] == ["in time"]
    late.refresh_from_db()
    assert (late.status, late.last_error, late.text_body) == ("failed", "Not sent in time", "It starts soon")
    assert try_again(OutboxEmail.objects.all()) == 0  # it is still too late


def test_many_letters_at_once(db, make_person):
    """None goes out twice, also when two people press the button at the same moment."""
    people = [make_person(email=email) for email in ("a@example.com", "b@example.com", None)]
    letters = [(person, "Bring your laptop", ["And its charger."], {"kind": "message", "dedupe_key": f"message-1-{person.pk}"}) for person in people]
    assert send_letters(letters) == 2 and send_letters(letters[:1]) == 1
    assert list(OutboxEmail.objects.order_by("to_email").values_list("to_email", "status", "priority")) == [
        ("a@example.com", "queued", 3), ("b@example.com", "queued", 3)]
    assert not mail.outbox  # the worker sends them, so that no page waits for it


def test_taking_letters_back_and_trying_them_again(db):
    """What went out stays as it is. Nothing with a code or a password in it is sent twice."""
    of = {status: enqueue_email(to="a@example.com", subject=status, text="x", kind="message", dedupe_key=status, send_now=False)
          for status in ("sent", "queued", "failed")}
    of["login"] = enqueue_email(to="a@example.com", subject="login", text="x", kind="login", send_now=False)
    for status, email in of.items():
        OutboxEmail.objects.filter(pk=email.pk).update(status="failed" if status == "login" else status, attempts=6)
    emails = OutboxEmail.objects.all()
    assert try_again(emails) == 1 and take_back(emails) == 2 and take_back(emails) == 0
    assert dict(emails.values_list("subject", "status")) == {"sent": "sent", "queued": "cancelled", "failed": "cancelled", "login": "failed"}
    assert enqueue_email(to="a@example.com", subject="queued", text="x", dedupe_key="queued", send_now=False).pk != of["queued"].pk
    assert enqueue_email(to="a@example.com", subject="sent", text="x", dedupe_key="sent", send_now=False).pk == of["sent"].pk


def test_what_admins_are_warned_about(db, settings):
    """Emails that wait longer than they should. Letters to many people take their time, unless nothing goes out at all."""
    for kind in ("confirmation", "message"):
        enqueue_email(to="a@example.com", subject=kind, text="x", kind=kind, send_now=False)
    waiting = lambda: sorted(stuck().values_list("subject", flat=True))  # noqa: E731
    assert waiting() == []
    OutboxEmail.objects.update(created_at=timezone.now() - timedelta(minutes=16))
    assert waiting() == ["confirmation", "message"]
    OutboxEmail.objects.create(to_email="a@example.com", subject="x", text_body="x", status="sent", sent_at=timezone.now())
    assert waiting() == ["confirmation"]
    OutboxEmail.objects.filter(status="sent").update(sent_at=timezone.now() - timedelta(hours=1))
    settings.MAIL_DAILY_CAP = settings.MAIL_CODE_RESERVE + settings.MAIL_SINGLE_RESERVE + 1  # used up: they wait for tomorrow
    assert waiting() == ["confirmation"]


def test_what_the_emails_of_a_day_were_for(client, event, admin_user):
    now = timezone.now()
    for kind, about, days in (("code", None, 0), ("message", event, 0), ("change", event, 0), ("other", None, 0), ("message", event, 2)):
        OutboxEmail.objects.create(to_email="a@example.com", subject="x", text_body="x", kind=kind, event=about, status="sent",
                                   sent_at=now - timedelta(days=days))
    assert used_for() == [(event.title, 2), ("Everything else", 1), ("Sign-in codes", 1)]
    client.force_login(admin_user)
    assert event.title in client.get("/ops/status/").content.decode()


def test_tick_endpoint_needs_token(client, db, settings):
    settings.OPS_TICK_TOKEN = "secret-token"
    assert client.post("/ops/tick/").status_code == 403
    response = client.post("/ops/tick/", HTTP_X_TICK_TOKEN="secret-token")
    assert response.status_code == 200 and "emails_tried" in response.json()
