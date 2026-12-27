"""Who gets a certificate at an event, what stands on it, and whether one is real."""

from collections import defaultdict
from dataclasses import dataclass

from django.conf import settings
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.text import get_text_list

from access.models import EventJob
from events.models import Event
from events.selectors import places
from people.models import Person
from registrations.models import Registration
from results.models import Result

from .letters import missing_letters, without_missing_letters
from .models import Certificate, CertificateRules
from .sheet import Sheet, Signature

Reason, SHOWN = Certificate.Reason, Result.Status.PUBLISHED
BLOCK = "certificates"
TITLES = {Reason.CAME: "Certificate of Participation", Reason.WON: "Certificate of Achievement", Reason.HELPED: "Certificate of Appreciation"}


def rules_of(event) -> CertificateRules:
    """What the event's organisers chose, or the defaults."""
    return getattr(event, "certificate_rules", None) or CertificateRules(event=event)


# --- Who gets one -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Award:
    """Something that somebody gets a certificate for."""

    person: Person
    reason: Reason
    prize: str = ""
    team: str = ""  # the name of the team they were in
    jobs: tuple[str, ...] = ()  # what they helped as: ("organiser", "judge")

    @property
    def key(self) -> tuple:
        return self.person.pk, self.reason, self.prize


def _team_name(registration) -> str:
    return registration.team.name if registration.is_in_a_team else ""


def _came(event, only) -> list[Award]:
    """Everyone who was there, by name."""
    came = places(event).who_came().select_related("person", "team_membership__team").order_by(Lower("person__full_name"), "pk")
    if only:
        came = came.filter(person=only)
    return [Award(place.person, Reason.CAME, team=_team_name(place)) for place in came]


def _won(event, only) -> list[Award]:
    """Everyone who won something, the first prize first. It counts once the winners are on the event's page."""
    won = event.results.filter(status=SHOWN).select_related("registration__person", "registration__team_membership__team")
    if only:
        won = won.filter(registration__person=only)
    return [Award(result.registration.person, Reason.WON, prize=result.position, team=_team_name(result.registration))
            for result in won.order_by("rank", "position", Lower("registration__person__full_name"), "pk")]


def _helped(event, only) -> list[Award]:
    """Everyone who has a job there, by name, where the organisers want to thank them too."""
    if not rules_of(event).helpers_too:
        return []
    jobs = event.jobs.active().select_related("person")
    if only:
        jobs = jobs.filter(person=only)
    names_of = defaultdict(list)
    for job in jobs.order_by(Lower("person__full_name"), "person", "pk"):
        names_of[job.person].append(job.get_job_display().lower())
    return [Award(person, Reason.HELPED, jobs=tuple(names)) for person, names in names_of.items()]


LOOK = {Reason.WON: _won, Reason.CAME: _came, Reason.HELPED: _helped}


def awards(event, person=None) -> list[Award]:
    """Who gets a certificate, or what this one person gets one for. Whoever won something gets the one that says so in place of
    the one for being there."""
    won, came, helped = (look(event, person) for look in LOOK.values())
    winners = {award.person for award in won}
    return won + [award for award in came if award.person not in winners] + helped


def award_behind(certificate) -> Award | None:
    """What a certificate is for, or None when it isn't real any more: they weren't there after all, or somebody else won."""
    found = LOOK[certificate.reason](certificate.event, certificate.person)
    return next((award for award in found if award.prize == certificate.prize), None)


def why_no_name(person) -> str:
    """Why somebody's certificate can't be made yet, or "" when it can."""
    if not person.full_name.strip():
        return "No name yet"
    return "Not in English letters" if missing_letters(person.full_name) else ""


# --- Who can open theirs ----------------------------------------------------------------------------


def are_out(event) -> bool:
    """People can open theirs now."""
    return rules_of(event).given_at is not None and event.is_over and event.status == Event.Status.PUBLISHED


def is_to_come(place) -> bool:
    """Whoever has this place was there, and gets a certificate once the website makes them."""
    return place.event.waits_for(BLOCK) and place.event.status == Event.Status.PUBLISHED and place.came


def events_with_one_for(person):
    """The events where a certificate waits for this person."""
    out = Event.objects.with_block(BLOCK).filter(status=Event.Status.PUBLISHED, ends_at__lt=timezone.now(), certificate_rules__given_at__isnull=False)
    came = Registration.objects.with_a_place().who_came().filter(person=person)
    won = Result.objects.filter(registration__person=person, status=SHOWN)
    helped = EventJob.objects.active().filter(person=person, event__certificate_rules__helpers_too=True)
    return out.filter(Q(pk__in=came.values("event")) | Q(pk__in=won.values("event")) | Q(pk__in=helped.values("event")))


# --- What stands on it ------------------------------------------------------------------------------


def _a(job) -> str:
    return f"{'an' if job[0] in 'aeiou' else 'a'} {job}"


def _what_they_did(award) -> dict[str, str]:
    team = without_missing_letters(award.team)
    with_team = f" with the team {team}" if team else ""
    if award.reason == Reason.WON:
        return {"did": "won the prize", "prize": without_missing_letters(award.prize), "at": f"{with_team} at".strip()}
    if award.reason == Reason.HELPED:
        return {"did": f"helped as {get_text_list([_a(job) for job in award.jobs], 'and')} at"}
    return {"did": f"took part{with_team} in"}


def _when(event) -> str:
    """"on 10 January 2027", or "from 30 January to 2 February 2027"."""
    is_one_day = timezone.localdate(event.starts_at) == timezone.localdate(event.ends_at)
    return f"{'on' if is_one_day else 'from'} {event.days}"


def _number_of(person) -> str:
    """What tells somebody apart from others with the same name."""
    if person.student_id:
        return f"KL ID {person.student_id}"
    return without_missing_letters(person.designation if person.is_faculty else person.institution)


def signatures_of(event) -> list[Signature]:
    """Who signs the certificates of an event, from left to right."""
    return [Signature(signer.name, signer.role, bytes(signer.signature or b"")) for signer in event.signers.all()]


def sheet_of(certificate, award, signatures=None) -> Sheet:
    """The words on a certificate. signatures: signatures_of its event, for whoever needs many certificates of one event."""
    event = certificate.event
    return Sheet(
        title=TITLES[award.reason], name=without_missing_letters(award.person.full_name), number=_number_of(award.person),
        event=without_missing_letters(str(event)) or f"an event of {settings.CLUB_NAME}", when=_when(event),
        address=f"{settings.SITE_URL}{certificate.get_absolute_url()}", signatures=signatures_of(event) if signatures is None else signatures,
        **_what_they_did(award))
