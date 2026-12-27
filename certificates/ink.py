"""From a picture of a signature to the signature alone."""

from io import BytesIO

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps, ImageStat

LARGEST = (600, 240)  # more than a certificate needs on paper
WORKING_SIZE = (1600, 1600)  # a phone's photo is far bigger than this needs
FAINT, DARK = 24, 110  # how much darker than the paper around it: less than FAINT is paper, DARK and more is ink


class NoSignature(ValueError):
    """There is no signature in this file. The message says why."""


def ink_only(file) -> bytes:
    """The signature as a small PNG without the paper around it. It can come from a photo of white paper, shadows and all, or
    from a picture that is see-through already."""
    try:
        picture = Image.open(file)
        picture.draft("RGB", WORKING_SIZE)
        picture = ImageOps.exif_transpose(picture).convert("RGBA")
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise NoSignature("This is not a picture. Take a photo, or choose a PNG or JPG file.") from error
    picture.thumbnail(WORKING_SIZE)
    ink = picture.getchannel("A")
    if ink.getextrema()[0] > 250:  # no part of it is see-through
        ink = _without_what_touches_the_edge(_darker_than_the_paper(picture.convert("L")))
    box = _clear_part(ink).getbbox()
    if box is None:
        raise NoSignature("There is no signature to see in this picture. Sign with a dark pen on white paper.")
    signature = Image.new("RGBA", ink.size, tuple(ImageStat.Stat(picture.convert("RGB"), ink.point(lambda value: 255 * (value > 200))).median))
    signature.putalpha(ink)
    signature = signature.crop(box)
    signature.thumbnail(LARGEST)
    png = BytesIO()
    signature.save(png, "PNG", optimize=True)
    return png.getvalue()


def _darker_than_the_paper(grey) -> Image.Image:
    """How much each spot is ink. The paper is what is brightest close by, so a shadow on it is still paper."""
    small = grey.resize((max(grey.width // 8, 1), max(grey.height // 8, 1)))
    paper = small.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(6)).resize(grey.size)
    return ImageChops.subtract(paper, grey).point(lambda value: min(max(value - FAINT, 0) * 255 // (DARK - FAINT), 255))


def _clear_part(ink) -> Image.Image:
    """Where there is ink for sure, and not only a speck of dust."""
    return ink.filter(ImageFilter.MedianFilter(5)).point(lambda value: 255 * (value > 128))


def _without_what_touches_the_edge(ink) -> Image.Image:
    """The table beside the paper is dark too. It reaches the edge of the photo, and a signature doesn't."""
    small = ink.resize((max(ink.width // 4, 1), max(ink.height // 4, 1)), Image.Resampling.BOX).point(lambda value: 255 * (value > 0))
    right, bottom = small.width - 1, small.height - 1
    edge = [(x, y) for x in range(small.width) for y in (0, bottom)] + [(x, y) for y in range(small.height) for x in (0, right)]
    for spot in edge:
        if small.getpixel(spot):
            ImageDraw.floodfill(small, spot, 0)
    return ImageChops.multiply(ink, small.filter(ImageFilter.MaxFilter(3)).resize(ink.size, Image.Resampling.NEAREST))
