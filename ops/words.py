"""Words that many pages need: some that go with a number, and some that go to WhatsApp."""

from urllib.parse import urlencode


def counted(number, one, many="") -> str:
    """"1 team" or "5 teams". many: for a word that gets more than an s, such as counted(2, "jury", "juries")."""
    return f"{number} {one if number == 1 else many or f'{one}s'}"


def in_whatsapp(text) -> str:
    """The address that opens WhatsApp with this text in it. Whoever opens it chooses who gets it."""
    return f"https://wa.me/?{urlencode({'text': text})}"
