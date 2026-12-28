"""Days and times in words, for the pages that show what is on now and what comes next."""

from datetime import timedelta

from django.utils import timezone

from ops.moments import CLOCK, in_words


def moment(at) -> str:
    """"today, 5:30 PM", or with the date when it is another day."""
    today = timezone.localdate()
    day = {today: "today", today + timedelta(days=1): "tomorrow"}.get(timezone.localdate(at)) or in_words(at, "D j M")
    return f"{day}, {in_words(at, CLOCK)}"
