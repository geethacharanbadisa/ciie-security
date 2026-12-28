from django.conf import settings

from .models import SiteSettings


def portal(request):
    return {
        "site": SiteSettings.load(),
        "CLUB_NAME": settings.CLUB_NAME,
        "CLUB_CONTACT_EMAIL": settings.CLUB_CONTACT_EMAIL,
    }
