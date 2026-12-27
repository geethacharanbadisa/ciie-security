"""The two pens that draw a certificate (certificates/sheet.py): one makes a PDF with a page for each, the other a picture for a
page of the website."""

from base64 import b64encode
from functools import cache
from io import BytesIO

import segno
from django.conf import settings
from django.templatetags.static import static
from django.utils.html import format_html, format_html_join
from PIL import Image
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from .letters import font
from .sheet import HEIGHT, WIDTH, draw

LOGO, LOGO_SHAPE = "img/logo-full-light.webp", 193 / 900  # how high it is for its width


def _dark_squares(address):
    """The dark parts of a QR code, those next to each other in one piece: (x, y, width) of each, with the whole code 1 wide and
    1 high, and how high they are."""
    rows = segno.make_qr(address, error="m").matrix
    side = 1 / len(rows)
    for y, row in enumerate(rows):
        x = 0
        while x < len(row):
            end = x
            while end < len(row) and row[end]:
                end += 1
            if end > x:
                yield x * side, y * side, (end - x) * side, side
            x = max(end, x + 1)


def _fits_in(picture, wide, high) -> tuple[float, float]:
    """As wide and as high as this picture can be there."""
    w, h = Image.open(BytesIO(picture)).size
    scale = min(wide / w, high / h)
    return w * scale, h * scale


# --- The PDF ----------------------------------------------------------------------------------------


@cache
def _logo_on_white() -> ImageReader:
    logo = Image.open(settings.BASE_DIR / "static" / LOGO).convert("RGBA")
    white = Image.new("RGB", logo.size, "white")
    white.paste(logo, mask=logo.getchannel("A"))
    return ImageReader(white)


class PdfPen:
    """In a PDF, y is counted from the bottom."""

    def __init__(self, canvas):
        self.canvas = canvas

    def frame(self, x, y, wide, high, colour):
        self.canvas.setStrokeColor(HexColor(colour))
        self.canvas.setLineWidth(1)
        self.canvas.rect(x, HEIGHT - y - high, wide, high)

    def shape(self, points, colour):
        path = self.canvas.beginPath()
        path.moveTo(points[0][0], HEIGHT - points[0][1])
        for x, y in points[1:]:
            path.lineTo(x, HEIGHT - y)
        path.close()
        self._fill(path, colour)

    def line(self, x1, y1, x2, y2, colour):
        self.canvas.setStrokeColor(HexColor(colour))
        self.canvas.setLineWidth(1)
        self.canvas.line(x1, HEIGHT - y1, x2, HEIGHT - y2)

    def words(self, x, y, words, size, colour, bold=False):
        self.canvas.setFillColor(HexColor(colour))
        self.canvas.setFont(font(bold), size)
        self.canvas.drawCentredString(x, HEIGHT - y, words)

    def logo(self, x, y, wide):
        high = wide * LOGO_SHAPE
        self.canvas.drawImage(_logo_on_white(), x, HEIGHT - y - high, wide, high)

    def picture(self, x, y, picture, wide, high):
        w, h = _fits_in(picture, wide, high)
        self.canvas.drawImage(ImageReader(BytesIO(picture)), x - w / 2, HEIGHT - y, w, h, mask="auto")

    def qr(self, x, y, size, address, colour):
        path = self.canvas.beginPath()
        for left, top, wide, high in _dark_squares(address):
            path.rect(x + left * size, HEIGHT - y - (top + high) * size, wide * size, high * size)
        self._fill(path, colour)

    def _fill(self, path, colour):
        self.canvas.setFillColor(HexColor(colour))
        self.canvas.drawPath(path, stroke=0, fill=1)


def pdf_of(sheets, title) -> bytes:
    """A PDF with a page for each of these certificates."""
    file = BytesIO()
    canvas = Canvas(file, pagesize=(WIDTH, HEIGHT), pageCompression=1, initialFontName=font())
    canvas.setTitle(title)
    canvas.setAuthor(settings.CLUB_NAME)
    for sheet in sheets:
        draw(PdfPen(canvas), sheet)
        canvas.showPage()
    canvas.save()
    return file.getvalue()


# --- The picture on the website ---------------------------------------------------------------------


class SvgPen:
    def __init__(self):
        self.parts = []

    def _add(self, tag, *values, **named):
        self.parts.append(format_html(tag, *values, **named))

    def frame(self, x, y, wide, high, colour):
        self._add('<rect x="{}" y="{}" width="{}" height="{}" fill="none" stroke="{}"/>', x, y, wide, high, colour)

    def shape(self, points, colour):
        self._add('<polygon points="{}" fill="{}"/>', format_html_join(" ", "{},{}", points), colour)

    def line(self, x1, y1, x2, y2, colour):
        self._add('<path d="M{} {}L{} {}" stroke="{}"/>', x1, y1, x2, y2, colour)

    def words(self, x, y, words, size, colour, bold=False):
        self._add('<text x="{}" y="{}" font-size="{}" fill="{}" font-weight="{}">{}</text>',
                  x, round(y, 1), round(size, 2), colour, 600 if bold else 400, words)

    def logo(self, x, y, wide):
        self._add('<image href="{}" x="{}" y="{}" width="{}" height="{}"/>', static(LOGO), x, y, wide, round(wide * LOGO_SHAPE, 1))

    def picture(self, x, y, picture, wide, high):
        w, h = _fits_in(picture, wide, high)
        self._add('<image href="data:image/png;base64,{}" x="{}" y="{}" width="{}" height="{}"/>',
                  b64encode(picture).decode(), round(x - w / 2, 1), round(y - h, 1), round(w, 1), round(h, 1))

    def qr(self, x, y, size, address, colour):
        squares = ((round(x + left * size, 2), round(y + top * size, 2), round(wide * size, 2), round(high * size, 2))
                   for left, top, wide, high in _dark_squares(address))
        self._add('<path d="{}" fill="{}"/>', "".join(f"M{x} {y}h{wide}v{high}h-{wide}z" for x, y, wide, high in squares), colour)


def picture_of(sheet) -> str:
    """The certificate as an SVG, to put into a page."""
    pen = SvgPen()
    draw(pen, sheet)
    return format_html(
        '<svg class="certificate" viewBox="0 0 {} {}" role="img" aria-label="{}"><rect width="100%" height="100%" fill="#fff"/>{}</svg>',
        WIDTH, HEIGHT, f"{sheet.title}: {sheet.name}, {sheet.event}", format_html_join("", "{}", ((part,) for part in pen.parts)))
