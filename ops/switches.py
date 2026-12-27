"""The switches of the website: what each one is called, what happens while it is off, and which ones aren't as usual now."""

from dataclasses import dataclass

from django.conf import settings

from .models import SiteSettings


@dataclass(frozen=True)
class Switch:
    field: str  # of SiteSettings
    name: str  # what is so while it is on
    line: str  # what happens while it is off
    off: str = ""  # the same in a few words, for the switches that are on as a rule
    turned_round: bool = False  # the field says the opposite: it is True while the switch is off

    def is_on(self, site) -> bool:
        return getattr(site, self.field) != self.turned_round

    def turn(self, site, *, on: bool) -> None:
        """Doesn't save it yet."""
        setattr(site, self.field, on != self.turned_round)


SWITCHES = [
    Switch("registration_open", "People can sign up for events", "Off: nobody can sign up, at any event. Organisers can still add people.",
           "nobody can sign up for events"),
    Switch("signin_email_code_enabled", "New people can make an account",
           "Off: nobody new gets in. Everyone who has an account signs in as before.", "nobody new can make an account"),
    Switch("email_paused", "Emails go out", "Off: emails wait here until you switch this on again. Codes for signing in still go out.",
           "emails are paused", turned_round=True),
]
GOOGLE = Switch("signin_google_enabled", "Sign in with Google", "Off: the button is gone from the sign-in page.")
MICROSOFT = Switch("signin_microsoft_enabled", "Sign in with a KL Microsoft account", "Off: the button is gone from the sign-in page.")


def switches() -> list[Switch]:
    """All that do something here: Google and Microsoft need a key on the server."""
    has_microsoft = settings.MICROSOFT_CLIENT_ID and settings.KL_MICROSOFT_TENANT_ID
    return [*SWITCHES, *([GOOGLE] if settings.GOOGLE_CLIENT_ID else []), *([MICROSOFT] if has_microsoft else [])]


def not_as_usual() -> list[str]:
    """What is switched off, in a few words each: "emails are paused"."""
    site = SiteSettings.load()
    return [switch.off for switch in SWITCHES if not switch.is_on(site)]
