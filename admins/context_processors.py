from functools import cache

from .running import checks
from .waiting import waiting_for


def to_do(request):
    """{{ admin_to_do }}: how many things need an admin, for the menus. Looked up only when a page asks, so ask only for an admin."""
    return {"admin_to_do": cache(lambda: number_of(waiting_for(request.user), checks()))}


def number_of(lines, found) -> int:
    return len(lines) + sum(check.is_wrong for check in found)
