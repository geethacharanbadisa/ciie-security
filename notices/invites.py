"""The email that tells everyone who has a place how to sign in: who had it, who gets it now, and what is still missing at the
event before it goes out. The email itself is in registrations/notify.py."""

from math import ceil

from django.conf import settings

from judging.models import Assignment
from mailer.models import OutboxEmail
from registrations.notify import send_invite
from registrations.selectors import everyone_at

Status = OutboxEmail.Status


class Invites:
    """The invites of an event, as far as they are."""

    def __init__(self, event):
        self.event = event
        self.places = list(everyone_at(event).select_related("team_membership__team__room", "team_membership__team__mentor"))
        self.had = self._had()

    def _had(self) -> dict[int, tuple[int, str]]:
        """{the number of a place: (how many invites it had, what became of the last one)}"""
        had = {}
        invites = OutboxEmail.objects.filter(dedupe_key__startswith=f"invite-{self.event.pk}-").order_by("created_at")
        for key, status in invites.values_list("dedupe_key", "status"):
            place, attempt = map(int, key.split("-")[2:])
            had[place] = (max(attempt, had.get(place, (0, ""))[0]), status)
        return had

    def rows(self) -> list[tuple]:
        return [(place, self.had.get(place.pk)) for place in self.places]

    def progress(self) -> dict:
        latest = [self.had[place.pk][1] for place in self.places if place.pk in self.had]
        return {"queued": latest.count(Status.QUEUED) + latest.count(Status.SENDING), "sent": latest.count(Status.SENT),
                "failed": latest.count(Status.FAILED), "never": len(self.places) - len(latest)}

    def missing(self) -> dict:
        """What the people would look for on their page and not find yet."""
        members = [getattr(place, "team_membership", None) for place in self.places]
        teams = [member.team for member in members if member]
        return {
            "no_email": sum(not place.person.email for place in self.places),
            "no_team": members.count(None),
            "no_room": sum(team.room_id is None for team in teams),
            "no_mentor": sum(not (team.mentor_id or team.mentor_name) for team in teams),
            "no_judges": not Assignment.objects.filter(round__event=self.event).exists(),
            "no_times": not self.event.rounds.exclude(opens_at=None).exists(),
        }

    def minutes(self) -> int:
        """So long it takes until the emails to everyone who never had one are out."""
        return ceil(max(self.progress()["never"], 1) / settings.MAIL_RATE_PER_MINUTE)

    def for_whom(self, action, ticked=()) -> list | None:
        """The places that this button of the page is for. None: there is no such button."""
        if action == "send_new":
            return [place for place in self.places if place.pk not in self.had]
        if action == "resend_failed":
            return [place for place in self.places if self.had.get(place.pk, (0, ""))[1] == Status.FAILED]
        if action == "resend_chosen":
            return [place for place in self.places if str(place.pk) in ticked]
        return None

    def send(self, places) -> int:
        return sum(send_invite(place, self.had.get(place.pk, (0, ""))[0] + 1) for place in places)
