"""The club's logo for files such as a PDF or a Word file, where nothing may be see-through."""

from functools import cache

from django.conf import settings
from PIL import Image

LOGO, LOGO_SHAPE = "img/logo-full-light.webp", 193 / 900  # how high it is for its width


@cache
def logo_on_white() -> Image.Image:
    logo = Image.open(settings.BASE_DIR / "static" / LOGO).convert("RGBA")
    white = Image.new("RGB", logo.size, "white")
    white.paste(logo, mask=logo.getchannel("A"))
    return white
