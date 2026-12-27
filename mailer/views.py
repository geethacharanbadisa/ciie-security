"""Every email that the website sends, for admins: whether it went out, what it says, and the button that sends it again."""

from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from ops.models import SiteSettings
from people.decorators import admins_only

from .models import OutboxEmail
from .selectors import failed_lately, look_up, used_for
from .services import SECRET_KINDS, current_budget, leave, send_once_more, take_back, try_again

ON_A_PAGE = 50
Status = OutboxEmail.Status
LISTS = {
    "": ("All", lambda emails: emails),
    "failed": ("Didn't go out", lambda emails: emails.filter(status=Status.FAILED)),
    "waiting": ("Waiting", lambda emails: emails.filter(status__in=[Status.QUEUED, Status.SENDING])),
}


@never_cache
@admins_only
def emails(request):
    query, show = " ".join(request.GET.get("q", "").split()), request.GET.get("show", "")
    found, show = look_up(query), show if show in LISTS else ""
    return render(request, "mailer/emails.html", {
        "query": query, "show": show, "lists": [(key, words, cut(found).count()) for key, (words, cut) in LISTS.items()],
        "page": Paginator(LISTS[show][1](found), ON_A_PAGE).get_page(request.GET.get("page")), "sent": current_budget().sent_last_day,
        "a_day": settings.MAIL_DAILY_CAP, "for_codes": settings.MAIL_CODE_RESERVE, "used_for": used_for(), "failed": failed_lately().count(),
        "is_paused": SiteSettings.load().email_paused,
    })


@admins_only
@require_POST
def failed_do(request):
    """What becomes of the emails of the last week that didn't go out: one more try, or nothing."""
    if request.POST.get("do") == "again":
        n = try_again(failed_lately())
        rest = failed_lately().count()
        words = [f"{n} go{'es' if n == 1 else ''} out again in the next minutes." if n else "None of them can go out again."]
        if rest:
            words.append(f"{rest} {'stays as it is: it' if rest == 1 else 'stay as they are: they'} had a code or a password inside, or came too late.")
        messages.success(request, " ".join(words)) if n else messages.warning(request, " ".join(words))
    else:
        leave(failed_lately())
        messages.success(request, "They stay as they are, and nobody is told about them any more.")
    return redirect("admin_emails")


@never_cache
@admins_only
def email(request, pk):
    email = get_object_or_404(OutboxEmail.objects.select_related("person", "event"), pk=pk)
    if request.method == "POST":
        return _do(request, email)
    is_secret = email.kind in SECRET_KINDS
    return render(request, "mailer/email.html", {
        "email": email, "is_hidden": is_secret and email.status != Status.SENT, "is_waiting": email.status == Status.QUEUED,
        "can_go_again": not is_secret and email.status not in (Status.QUEUED, Status.SENDING),
    })


def _do(request, email):
    if request.POST.get("do") == "stop":
        if take_back(OutboxEmail.objects.filter(pk=email.pk)):
            messages.success(request, "It doesn't go out.")
        else:
            messages.warning(request, "Too late, it went out already.")
        return redirect("admin_email", email.pk)
    if sent := send_once_more(email):
        messages.success(request, f"It is on its way to {email.to_email}.")
        return redirect("admin_email", sent.pk)
    messages.warning(request, "This one can't go out again.")
    return redirect("admin_email", email.pk)
