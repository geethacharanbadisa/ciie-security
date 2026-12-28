"""Before very much goes for good, whoever wants that types a phrase: a slip of the finger can't do it."""

from django.contrib import messages

PHRASE = "REMOVE ALL"


def typed_the_phrase(request) -> bool:
    """Whether they typed it into the box of templates/layouts/remove_all.html. If not, the next page says so."""
    if request.POST.get("confirm", "").strip().upper() == PHRASE:
        return True
    messages.error(request, f"Nothing was removed. Type {PHRASE} exactly to confirm.")
    return False
