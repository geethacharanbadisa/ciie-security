"""Words that go with a number."""


def counted(number, one, many="") -> str:
    """"1 team" or "5 teams". many: for a word that gets more than an s, such as counted(2, "jury", "juries")."""
    return f"{number} {one if number == 1 else many or f'{one}s'}"
