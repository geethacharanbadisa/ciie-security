"""What a certificate looks like. It is drawn in one place, with a pen that somebody gives: certificates/pens.py has one that makes
the PDF and one that makes the picture on the website, so the two never differ."""

from dataclasses import dataclass, field

from .letters import fitted

WIDTH, HEIGHT = 842, 595  # A4 on its side, in points. (0, 0) is at the top left.
MIDDLE = WIDTH / 2

NAVY, CRIMSON, MAROON, SKY = "#003049", "#c1121f", "#780000", "#669bbc"
INK, GREY, PALE = "#1d2429", "#56636b", "#c9d3d9"

# The coloured corner at the top left. The one at the bottom right is the same, turned around.
CORNER = [
    (CRIMSON, [(0, 0), (210, 0), (96, 52)]),
    (MAROON, [(0, 0), (96, 52), (0, 120)]),
    (NAVY, [(210, 0), (300, 0), (96, 52)]),
    (SKY, [(0, 120), (96, 52), (44, 150)]),
    (NAVY, [(0, 120), (44, 150), (0, 205)]),
]

SMALL, BIG = 13.5, 26
NAME_WIDTH, LINE_WIDTH = 640, 620  # as wide as a name, and everything below it, can be
WORDS_FROM, WORDS_TO = 304, 456  # what somebody did stands in the middle between these two
SIGNER_WIDTH = 190
LEFT, RIGHT = 207, WIDTH - 207  # the middle of what stands at the bottom, besides MIDDLE
QR_SIZE = 60


@dataclass(frozen=True)
class Signature:
    name: str
    role: str = ""
    picture: bytes = b""  # a PNG of how they sign


@dataclass(frozen=True)
class Sheet:
    """The words on one certificate."""

    title: str  # "Certificate of Participation"
    name: str
    number: str  # what tells two people with the same name apart: "KL ID 2300012345"
    did: str  # "took part in", over the name of the event
    event: str
    when: str
    address: str  # the page that says whether it is real
    prize: str = ""
    at: str = ""  # between the prize and the event: "with the team Jal Mitra at"
    signatures: list[Signature] = field(default_factory=list)


def draw(pen, sheet: Sheet) -> None:
    pen.frame(20, 20, WIDTH - 40, HEIGHT - 40, NAVY)
    for colour, points in CORNER:
        pen.shape(points, colour)
        pen.shape([(WIDTH - x, HEIGHT - y) for x, y in points], colour)
    pen.logo(MIDDLE - 128, 62, 256)
    pen.words(MIDDLE, 172, sheet.title, 30, NAVY, bold=True)
    pen.words(MIDDLE, 207, "This is to certify that", SMALL, GREY)
    _name(pen, sheet.name)
    if sheet.number:
        pen.words(MIDDLE, 294, sheet.number, 12, GREY)
    _what_they_did(pen, sheet)
    how_to_check_at, *signers_at = {0: [MIDDLE], 1: [LEFT, RIGHT]}.get(len(sheet.signatures), [MIDDLE, LEFT, RIGHT])
    _how_to_check(pen, how_to_check_at, sheet.address)
    for x, signature in zip(signers_at, sheet.signatures):
        _signature(pen, x, signature)


def _name(pen, name) -> None:
    lines, size = fitted(name, 42, NAME_WIDTH, smallest=26, in_two=23)
    for number, line in enumerate(lines, start=1 - len(lines)):  # a second line pushes the first one up
        pen.words(MIDDLE, 258 + number * size * 1.1, line, size, CRIMSON, bold=True)
    pen.line(MIDDLE - 190, 274, MIDDLE + 190, 274, PALE)


def _what_they_did(pen, sheet) -> None:
    """The lines about the event, one below the other, with as much room over them as under them."""
    lines = [(sheet.did, SMALL, GREY, False)]
    if sheet.prize:
        lines += _big(sheet.prize) + [(sheet.at, SMALL, GREY, False)]
    lines += _big(sheet.event, smaller=bool(sheet.prize)) + [(sheet.when, SMALL, GREY, False)]
    heights = [size * 1.42 for _, size, _, _ in lines]
    y = WORDS_FROM + max(WORDS_TO - WORDS_FROM - sum(heights), 0) / 2
    for (words, size, colour, bold), height in zip(lines, heights):
        y += height
        pen.words(MIDDLE, y - size * 0.32, words, size, colour, bold=bold)


def _big(words, smaller=False) -> list[tuple]:
    lines, size = fitted(words, BIG - 4 if smaller else BIG, LINE_WIDTH, smallest=17, in_two=BIG - 6)
    return [(line, size, NAVY, True) for line in lines]


def _signature(pen, x, signature) -> None:
    if signature.picture:
        pen.picture(x, 501, signature.picture, SIGNER_WIDTH - 40, 46)
    pen.line(x - SIGNER_WIDTH / 2, 505, x + SIGNER_WIDTH / 2, 505, NAVY)
    for y, words, size, colour, bold in ((521, signature.name, 12, INK, True), (536, signature.role, 10.5, GREY, False)):
        [line], size = fitted(words, size, SIGNER_WIDTH, bold=bold)
        pen.words(x, y, line, size, colour, bold=bold)


def _how_to_check(pen, x, address) -> None:
    pen.qr(x - QR_SIZE / 2, 466, QR_SIZE, address, NAVY)
    pen.words(x, 540, "Scan it to check, or open", 8, GREY)
    pen.words(x, 551, address.split("://", 1)[-1].rstrip("/"), 8, NAVY, bold=True)
