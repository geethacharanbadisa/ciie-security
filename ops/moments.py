"""Times in words. The database keeps them by the clock of Greenwich: everything that writes one out goes through here, so that
it says what the clock in India says."""

from django.utils import timezone
from django.utils.formats import date_format

CLOCK = "g:i A"
DAY_AND_TIME = f"D j M, {CLOCK}"
WITH_THE_YEAR = f"D j M Y, {CLOCK}"


def in_words(moment, form=DAY_AND_TIME) -> str:
    """"Sat 2 Jan, 5:00 PM", or in another form of Django's date filter."""
    return date_format(timezone.localtime(moment), form)
