"""
Authentication and role checks for the JSON API.

The API uses Django's session login and CSRF protection (no tokens): the
React app is served from the same origin (Vite's dev proxy, or Django in
production), so the browser sends the session cookie with every request.
"""

from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import BasePermission


class SessionAuth(SessionAuthentication):
    """
    Django session login. Saying how to authenticate makes DRF answer
    401 Unauthorized (not 403) to visitors who are not signed in, so the
    React app can tell "please log in" apart from "not allowed".
    """

    def authenticate_header(self, request):
        return 'Session'


def enforce_csrf(request):
    """
    DRF only checks the CSRF token for signed-in users. Login and logout
    check it for everyone, like Django's LoginView and LogoutView do.
    """
    SessionAuth().enforce_csrf(request)


def role_required(role):
    """A permission class allowing only signed-in, active users with this role."""

    class HasRole(BasePermission):
        message = 'You do not have access to this page.'

        def has_permission(self, request, view):
            user = request.user
            return bool(user and user.is_authenticated and user.is_active and user.role == role)

    HasRole.__name__ = f'HasRole_{role}'
    return HasRole
