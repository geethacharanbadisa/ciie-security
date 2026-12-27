"""The pages about certificates: for the organisers, for whoever gets one, and for everyone who wants to know whether one is real."""

from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from access.rules import Rights
from access.selectors import event_for, events_where
from events.blocks import BLOCKS
from events.models import Event
from feedback.selectors import still_to_say
from people.decorators import profile_required
from people.models import Person
from registrations.models import normalise_pass_code

from . import services
from .forms import Signers, WhoGetsOneForm
from .models import Certificate
from .pens import pdf_of, picture_of
from .selectors import BLOCK, Award, are_out, award_behind, awards, rules_of, sheet_of, signatures_of, why_no_name

Reason = Certificate.Reason


def _event(request, slug):
    return event_for(request.user, slug, "edit_event", BLOCK)


def _pdf(sheets, title, file_name) -> HttpResponse:
    response = HttpResponse(pdf_of(sheets, title), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{slugify(file_name) or "certificate"}.pdf"'
    response["X-Robots-Tag"] = "noindex"
    return response


# --- For the organisers -----------------------------------------------------------------------------


def _sample(event, certificates) -> dict:
    """What a certificate of this event looks like: the first one that is ready or, before there is any, one with a made-up name."""
    ready = [found for found in certificates if not why_no_name(found[1].person)]
    made_up = Certificate(event=event), Award(Person(full_name="Asha Rao", student_id="2300012345"), Reason.CAME)
    return {"sample": picture_of(sheet_of(*(ready[0] if ready else made_up))), "is_made_up": not ready}


@never_cache
@login_required
def certificates(request, slug):
    """Who gets one, what it looks like, and the button that gives them out."""
    event = _event(request, slug)
    all_awards = awards(event)
    people = {award.person: why_no_name(award.person) for award in all_awards}
    places = dict(event.registrations.filter(person__in=[person for person, why in people.items() if why]).values_list("person", "pk"))
    found = services.with_certificates(event, all_awards)
    return render(request, "certificates/certificates.html", {
        "event": event, "can": Rights(request.user, event), "rules": rules_of(event), "signers": event.signers.all(),
        "certificates": found, "people": len(people), "won": sum(award.reason == Reason.WON for award in all_awards),
        "nameless": [(person, why, places.get(person.pk)) for person, why in people.items() if why], **_sample(event, found),
    })


@never_cache
@login_required
def who_signs(request, slug):
    event = _event(request, slug)
    signers = {signer.name: signer for signer in event.signers.all()}
    form = WhoGetsOneForm(request.POST or None, initial={"helpers_too": rules_of(event).helpers_too})
    lines = Signers(request.POST or None, request.FILES or None, prefix="signer",
                    initial=[{"name": signer.name, "role": signer.role} for signer in signers.values()])
    if request.method == "POST" and form.is_valid() and lines.is_valid():
        chosen = [line.cleaned_data for line in lines if line.cleaned_data.get("name")]
        services.set_rules(event, **form.cleaned_data)
        services.set_signers(event, [
            {**signer, "signature": signer["signature"] or (signers[signer["name"]].signature if signer["name"] in signers else None)}
            for signer in chosen])
        messages.success(request, "Saved.")
        return redirect("event_certificates", slug)
    before = None if signers else _signed_before(request.user, event)
    return render(request, "certificates/who_signs.html", {
        "event": event, "form": form, "lines": lines, "with_signature": [name for name, signer in signers.items() if signer.signature],
        "before": before, "signed_before": before.signers.all() if before else []})


def _signed_before(person, event):
    """The last of this organiser's events where somebody signed: often the same people sign again."""
    return events_where(person, "edit_event").filter(signers__isnull=False).exclude(pk=event.pk).order_by("-starts_at").first()


@login_required
@require_POST
def same_signers(request, slug):
    event = _event(request, slug)
    if before := _signed_before(request.user, event):
        services.signers_from(before, event)
        messages.success(request, f"The same people sign as at {before.title}.")
    return redirect("event_certificates", slug)


@login_required
@require_POST
def give(request, slug):
    """Give them out, or take them back."""
    event = _event(request, slug)
    if request.POST.get("out") == "1":
        services.give_out(event, by=request.user)
        messages.success(request, "The certificates are out." if event.is_over else "Done. Everyone can open theirs once the event is over.")
    else:
        services.take_back(event)
        messages.success(request, "Nobody can open them any more.")
    return redirect("event_certificates", slug)


@login_required
def to_print(request, slug):
    """All of them in one file, a page for each, or only those of the winners."""
    event, only = _event(request, slug), request.GET.get("only")
    chosen = [award for award in awards(event) if not why_no_name(award.person) and only in (None, award.reason)]
    if not chosen:
        raise Http404
    signatures = signatures_of(event)
    sheets = [sheet_of(certificate, award, signatures) for certificate, award in services.with_certificates(event, chosen)]
    what = "winners" if only == Reason.WON else "certificates"
    return _pdf(sheets, f"{event}: {what}", f"{event.slug} {what}")


# --- For whoever gets one ---------------------------------------------------------------------------


@never_cache
@profile_required
def own(request, slug):
    """Someone's own certificate at an event, or why there is none."""
    event = get_object_or_404(Event.objects.exclude(status=Event.Status.DRAFT), slug=slug)
    if not event.has(BLOCK):
        raise Http404
    out = are_out(event)
    mine = awards(event, request.user) if out else []
    why = why_no_name(request.user) if mine else ""
    return render(request, "certificates/own.html", {
        "event": event, "out": out, "why_no_name": why, "asks": still_to_say(request.user).filter(event=event).exists(),
        "mine": [_to_show(*found) for found in services.with_certificates(event, [] if why else mine)],
    })


def _to_show(certificate, award) -> dict:
    sheet = sheet_of(certificate, award)
    return {"certificate": certificate, "sheet": sheet, "picture": picture_of(sheet), "linkedin": _linkedin(certificate, sheet)}


def _linkedin(certificate, sheet) -> str:
    """The page of LinkedIn that puts it into someone's profile."""
    day = timezone.localdate(certificate.event.ends_at)
    return "https://www.linkedin.com/profile/add?" + urlencode({
        "startTask": "CERTIFICATION_NAME", "name": f"{sheet.prize or sheet.title}, {sheet.event}", "organizationName": settings.CLUB_NAME,
        "issueYear": day.year, "issueMonth": day.month, "certUrl": sheet.address, "certId": certificate.code_in_words})


# --- For everyone -----------------------------------------------------------------------------------


def _find(code) -> tuple[Certificate | None, Award | None]:
    """(the certificate with this code, what it is for). Without the second it isn't real, or not any more."""
    certificate = Certificate.objects.select_related("event", "person").filter(code=normalise_pass_code(code)).first()
    award = award_behind(certificate) if certificate else None
    return certificate, award if award and not why_no_name(award.person) else None


def _must_be_ready() -> None:
    """Refuses the page until the website makes certificates."""
    if not BLOCKS[BLOCK].ready:
        raise Http404


@never_cache
def check(request, code=""):
    """Whether a certificate is real. The QR code on each one leads here, and the code under it can be typed too."""
    _must_be_ready()
    if typed := request.GET.get("code", "").strip():
        return redirect("certificate_check", normalise_pass_code(typed) or slugify(typed) or "none")
    certificate, award = _find(code) if code else (None, None)
    found = _to_show(certificate, award) if award else {}
    return render(request, "certificates/check.html", {"code": code, "is_known": certificate is not None, **found}, status=404 if code and not award else 200)


@never_cache
def pdf(request, code):
    _must_be_ready()
    certificate, award = _find(code)
    if not award:
        raise Http404
    sheet = sheet_of(certificate, award)
    return _pdf([sheet], f"{sheet.name}: {sheet.prize or sheet.title}, {sheet.event}",
                f"{certificate.event.slug} {award.prize or 'certificate'} {award.person.full_name}")
