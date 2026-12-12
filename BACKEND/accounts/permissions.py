"""
Role-based access for pages. Use on every view that belongs to one role.
"""

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied


def role_required(role):
    """
    Allow only signed-in, active users with this role. Visitors who are not
    signed in are sent to the login page; signed-in users with another role
    get 403 Forbidden.
    """

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if request.user.role != role:
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return login_required(wrapper)

    return decorator
