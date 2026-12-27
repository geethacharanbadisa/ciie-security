"""The letters on a certificate: which ones there are, how wide words get, and making them fit."""

from functools import cache
from pathlib import Path

from reportlab.pdfbase.pdfmetrics import getFont, registerFont, stringWidth
from reportlab.pdfbase.ttfonts import TTFont

FONTS = Path(__file__).parent / "fonts"
REGULAR, BOLD = "Geist", "Geist-SemiBold"


@cache
def font(bold=False) -> str:
    """The name of a font that is ready to use."""
    name, file = (BOLD, "Geist-SemiBold.ttf") if bold else (REGULAR, "Geist-Regular.ttf")
    registerFont(TTFont(name, FONTS / file))
    return name


def _is_there(letter) -> bool:
    return letter == " " or ord(letter) in getFont(font(bold=True)).face.charToGlyph


def missing_letters(words) -> str:
    """The letters of these words that a certificate can't show, each once: those of another script, or an emoji."""
    return "".join(dict.fromkeys(letter for letter in " ".join(words.split()) if not _is_there(letter)))


def without_missing_letters(words) -> str:
    return " ".join("".join(letter if _is_there(letter) else " " for letter in " ".join(words.split())).split())


def width(words, size, bold=True) -> float:
    return stringWidth(words, font(bold), size)


def fitted(words, size, most, *, smallest=0, in_two=0, bold=True) -> tuple[list[str], float]:
    """These words in one line that is no wider than most, as big as they can be: (the lines, the size). Where that would be
    smaller than smallest they make two lines, which are in_two big at most."""
    wide = width(words, 1, bold) or 1
    if most / wide >= min(size, smallest or size) or not in_two:
        return [words], min(size, most / wide)
    lines = _in_two(words, bold)
    return lines, min(in_two, most / max(width(line, 1, bold) for line in lines))


def _in_two(words, bold) -> list[str]:
    """Two lines that are about as wide as each other. One very long word is cut."""
    parts = words.split()
    if len(parts) == 1:
        middle = len(words) // 2
        return [words[:middle], words[middle:]]
    ways = [(" ".join(parts[:n]), " ".join(parts[n:])) for n in range(1, len(parts))]
    return list(min(ways, key=lambda lines: max(width(line, 1, bold) for line in lines)))
