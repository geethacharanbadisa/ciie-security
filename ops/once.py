"""What a page asks many times is looked up once. A page is made of many small parts, and a lot of them hang on the same answer: may
people sign up now, which teams are still in this round.

    @once
    def settings_for(event): ...    looked up when a part of the page asks first, and kept until the page is done
    settings_for.forget()           after a change, so that the next part looks it up again

Every part of the page gets the same answer: whoever wants to change it on the way takes a copy. Where no page is being made, in
the worker or in a command, nothing is kept."""

from contextvars import ContextVar
from functools import wraps

_kept = ContextVar("kept", default=None)


def once(look_up):
    @wraps(look_up)
    def answer(*args):
        kept, question = _kept.get(), (look_up, args)
        if kept is None:
            return look_up(*args)
        if question not in kept:
            kept[question] = look_up(*args)
        return kept[question]

    def forget():
        kept = _kept.get() or {}
        for question in [question for question in kept if question[0] is look_up]:
            del kept[question]

    answer.forget = forget
    return answer


class OnceAPageMiddleware:
    """Each page begins with nothing kept, and leaves nothing behind for the next one."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        before = _kept.set({})
        try:
            return self.get_response(request)
        finally:
            _kept.reset(before)
