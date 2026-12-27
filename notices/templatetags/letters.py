"""A line on the pages of the organisers that says who still waits for the ready-made letter that belongs there."""

from django import template

from access.rules import Rights
from notices.selectors import who_waits

register = template.Library()


@register.inclusion_tag("notices/_hint.html", takes_context=True)
def letter_hint(context, key):
    """key: the letter's, in notices/letters.py. Nothing shows for whoever may not write emails, or while nobody waits for it."""
    event = context["event"]
    can = context.get("can") or Rights(context["request"].user, event)
    return {"event": event, "waiting": who_waits(event, key) if can["email_people"] else None}
