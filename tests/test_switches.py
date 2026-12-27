"""The switches of the whole website, and what admins see while one of them is off."""

import pytest
from django.urls import reverse

from mailer.services import from_address
from ops.models import SiteSettings
from ops.switches import not_as_usual
from tests.reading import words

pytestmark = pytest.mark.django_db
ON = {"registration_open": "on", "signin_email_code_enabled": "on", "email_paused": "on"}  # every box is ticked while all is as usual


def test_switching_something_off_and_on_again(page_of, client, admin_user, event):
    def save(**changes):
        boxes = {name: value for name, value in (ON | {"banner_text": "", "sender_name": ""} | changes).items() if value is not None}
        return words(page_of(admin_user, "admin_switches", send=boxes))

    page = page_of(admin_user, "admin_switches")
    assert page.count("checked") == len(ON) and "sign in with Google" not in words(page).lower()
    said = save(email_paused=None, registration_open=None)
    assert "Saved. From now on nobody can sign up for events and emails are paused, until you switch it on again." in said
    site = SiteSettings.load()
    assert (site.registration_open, site.email_paused, site.signin_email_code_enabled) == (False, True, True)
    assert page_of(admin_user, "admin_switches").count("checked") == 1
    said = save(banner_text="Closed\r\non Friday ", sender_name="CIIE Team")
    assert "Saved." in said and "From now on" not in said and not_as_usual() == []
    client.logout()
    assert "Closed on Friday" in words(client.get(reverse("event_list")).content.decode())
    assert from_address().startswith("CIIE Team <")


def test_google_and_microsoft_have_a_switch_only_with_a_key(page_of, admin_user, settings):
    assert "Google" not in words(page_of(admin_user, "admin_switches"))
    settings.GOOGLE_CLIENT_ID = "123"
    page = words(page_of(admin_user, "admin_switches"))
    assert "Sign in with Google" in page and "Microsoft" not in page
    page_of(admin_user, "admin_switches", send=ON)
    assert not SiteSettings.load().signin_google_enabled and not_as_usual() == []  # without them the website is as usual
    settings.MICROSOFT_CLIENT_ID = settings.KL_MICROSOFT_TENANT_ID = "123"
    page_of(admin_user, "admin_switches", send={**ON, "signin_microsoft_enabled": "on"})
    assert SiteSettings.load().signin_microsoft_enabled
