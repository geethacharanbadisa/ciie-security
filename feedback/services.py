"""Saying how an event was. Only this file writes to the table of this module."""

from django.utils import timezone

from .models import Feedback


def say(registration, *, stars: int, liked: str = "", better: str = "") -> Feedback:
    """Somebody who was there says how it was, or changes what they said."""
    feedback, _ = Feedback.objects.update_or_create(registration=registration, defaults={
        "stars": stars, "liked": liked, "better": better, "at": timezone.now()})
    return feedback
