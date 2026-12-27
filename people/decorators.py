"""Who a whole page is for."""

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect

from .navigation import with_next


def profile_required(view):
    """Signed in, with their details given; otherwise they give them now, once, and come back."""

    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.profile_complete:
            return redirect(with_next("profile", request.get_full_path()))
        return view(request, *args, **kwargs)

    return wrapper


def admins_only(view):
    """For admins. Someone else who is signed in is refused."""

    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.is_portal_admin:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapper
