"""Repairs: every table as it stands, for main admins only. And where the addresses of the admin that was here before lead now."""

from pathlib import Path

import pytest
from django.apps import apps
from django.conf import settings
from django.contrib import admin
from django.urls import reverse
from pghistory.models import Event as HistoryRow

from mailer.models import OutboxEmail
from ops.repairs import ONLY_TO_LOOK_AT
from people.models import Person
from people.services import save_password
from teams.models import Team

pytestmark = pytest.mark.django_db


def tables() -> dict[str, admin.ModelAdmin]:
    return {model._meta.label: table for model, table in admin.site._registry.items()}


def address(model, what, *args) -> str:
    return reverse(f"admin:{model._meta.app_label}_{model._meta.model_name}_{what}", args=args)


def test_only_main_admins_come_in(client, superuser, admin_user, organiser, event):
    home, teams = reverse("admin:index"), address(Team, "changelist")
    assert client.get(teams, follow=True).redirect_chain[-1][0] == f"{reverse('signin')}?next={teams}"
    for person in (admin_user, organiser):
        client.force_login(person)
        for page in (home, teams, reverse("admin:login")):
            assert client.get(page, follow=True).status_code == 403, (person, page)
    client.force_login(superuser)
    assert "What you change here changes at once" in client.get(home).content.decode()
    assert client.get(reverse("admin:login"))["Location"] == home and client.get(reverse("admin:password_change"))["Location"] == reverse("password_change")
    assert client.post(reverse("admin:logout"))["Location"] == reverse("home") and client.get(home).status_code == 302


def test_every_table_of_ours_is_there_and_opens(client, superuser, event, team_of):
    team_of(event, "Asha Rao", "Rocket")
    ours = {model._meta.label for model in apps.get_models()
            if Path(apps.get_app_config(model._meta.app_label).path).parent == settings.BASE_DIR and not issubclass(model, HistoryRow)}
    assert set(tables()) == ours | {"account.EmailAddress"} and ONLY_TO_LOOK_AT <= set(tables())
    client.force_login(superuser)
    for name, table in tables().items():
        assert client.get(address(table.model, "changelist"), {"q": "a"} if table.search_fields else {}).status_code == 200, name
        if row := table.model.objects.first():
            assert client.get(address(table.model, "change", row.pk)).status_code == 200, name


def test_nothing_is_added_or_deleted_there(client, superuser, event, team_of):
    team, _ = team_of(event, "Asha Rao", "Rocket")
    client.force_login(superuser)
    for page in (address(Team, "add"), address(Team, "delete", team.pk)):
        assert client.get(page).status_code == client.post(page, {"post": "yes"}).status_code == 403
    client.post(address(Team, "changelist"), {"action": "delete_selected", "_selected_action": [team.pk], "post": "yes"})
    assert Team.objects.filter(pk=team.pk).exists()


def test_a_value_is_put_right_and_the_history_says_by_whom(client, superuser, event, team_of):
    team, _ = team_of(event, "Asha Rao", "Rocket")
    client.force_login(superuser)
    page = address(Team, "change", team.pk)
    form = client.get(page).context["adminform"].form
    boxes = {name: value for name in form.fields if (value := form[name].value()) not in (None, "", False)}
    assert client.post(page, boxes | {"name": "Comet"})["Location"] == address(Team, "changelist")
    team.refresh_from_db()
    assert team.name == "Comet"
    change = Team.pgh_event_model.objects.filter(pgh_obj=team).latest("pgh_id")
    assert (change.name, change.pgh_context.metadata["user"]) == ("Comet", superuser.pk)


def test_nobody_sees_a_secret_there(client, superuser, make_person):
    asha = make_person(full_name="Asha Rao")
    save_password(asha, "Quiet-Harbour-Lamp-71")
    email = OutboxEmail.objects.create(to_email="asha@example.com", subject="Your code", text_body="Open sesame", html_body="Open sesame", kind="code")
    client.force_login(superuser)
    pages = [client.get(address(Person, "change", asha.pk)).content.decode(), client.get(address(OutboxEmail, "change", email.pk)).content.decode()]
    assert "Asha Rao" in pages[0] and "Your code" in pages[1]
    assert asha.password not in pages[0] and "pbkdf2" not in pages[0] and "Open sesame" not in pages[1]
    # People are put right on their own page, which looks after the addresses that open an account.
    assert client.post(address(Person, "change", asha.pk), {"full_name": "Somebody else"}).status_code == 403


def test_the_old_addresses_lead_to_the_new_pages(client, admin_user, event):
    client.force_login(admin_user)
    email = OutboxEmail.objects.create(to_email="asha@example.com", subject="Hello", text_body="x")
    for old, new in {
        "/admin/people/person/": reverse("admin_people"), f"/admin/people/person/{admin_user.pk}/change/": reverse("admin_person", args=[admin_user.pk]),
        "/admin/people/person/add/": reverse("admin_person_add"), "/admin/events/event/add/": reverse("event_new"),
        "/admin/mailer/outboxemail/": reverse("admin_emails"), f"/admin/mailer/outboxemail/{email.pk}/change/": reverse("admin_email", args=[email.pk]),
        "/admin/ops/sitesettings/": reverse("admin_switches"), "/admin/ops/sitesettings/1/change/": reverse("admin_switches"),
        "/admin/sqlconsole/sqlrun/": reverse("admin_sql"), "/admin/pghistory/events/": reverse("admin_changes"), "/ops/status/": reverse("admin_running"),
        "/admin/events/event/": reverse("manage"), "/admin/registrations/registration/": reverse("manage"),
    }.items():
        answer = client.get(old)
        assert answer["Location"] == new and client.get(new).status_code == 200, old
    assert client.get(f"/admin/events/event/{event.pk}/change/", follow=True).redirect_chain[-1][0] == reverse("event_home", args=[event.slug])
    assert client.get("/admin/events/event/0/change/")["Location"] == reverse("manage")
    for unknown in ("/admin/auth/group/", "/admin/people/nothing/"):
        assert client.get(unknown).status_code == 404, unknown
