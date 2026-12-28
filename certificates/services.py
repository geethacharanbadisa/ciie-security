"""Giving the certificates of an event out, and what its organisers choose about them. Only this file writes to the tables of this
module. Nobody gets an email: people find theirs on My events."""

from django.db import transaction
from django.utils import timezone

from .models import Certificate, CertificateRules, Signer


@transaction.atomic
def set_rules(event, **values) -> CertificateRules:
    """Change any of the values of CertificateRules."""
    rules, _ = CertificateRules.objects.select_for_update().get_or_create(event=event)
    for name, value in values.items():
        setattr(rules, name, value)
    rules.save()
    event.certificate_rules = rules
    return rules


def set_up_like(event, old, how_far) -> None:
    """At a new event the same people sign as at another one, and whoever helps gets a certificate too if that was so there."""
    if chosen := CertificateRules.objects.filter(event=old).first():
        set_rules(event, helpers_too=chosen.helpers_too)
    signers_from(old, event)


def give_out(event, by) -> None:
    """From now on people can open theirs, once the event is over."""
    set_rules(event, given_at=timezone.now(), given_by=by)


def take_back(event) -> None:
    """Nobody can open theirs any more. One that is on paper already stays real."""
    set_rules(event, given_at=None, given_by=None)


@transaction.atomic
def set_signers(event, signers) -> None:
    """Who signs, from left to right: [{"name", "role", "signature"}], with the signature as a PNG, or None."""
    event.signers.all().delete()
    Signer.objects.bulk_create([Signer(event=event, position=n, **signer) for n, signer in enumerate(signers, start=1)])


def signers_from(other, event) -> None:
    """The same people sign as at another event."""
    set_signers(event, list(other.signers.values("name", "role", "signature")))


def forget(event, people) -> None:
    """These people don't take part in the event any more, and nothing of it is kept. What someone got for helping stays."""
    event.certificates.filter(person__in=people).exclude(reason=Certificate.Reason.HELPED).delete()


def with_certificates(event, awards) -> list[tuple[Certificate, object]]:
    """[(the certificate, what it is for)] for each of these awards (selectors.awards). It is made at the first look."""
    ours = event.certificates.filter(person__in={award.person for award in awards})
    while True:
        there = {(one.person_id, one.reason, one.prize): one for one in ours.all()}
        new = [award for award in awards if award.key not in there]
        if not new:
            break
        # Two people can look at the same moment, so one that is there by now is no fault.
        Certificate.objects.bulk_create([Certificate(event=event, person=award.person, reason=award.reason, prize=award.prize) for award in new],
                                        ignore_conflicts=True)
    found = [(there[award.key], award) for award in awards]
    for certificate, award in found:
        certificate.event, certificate.person = event, award.person  # they are known already
    return found
