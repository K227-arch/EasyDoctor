"""
Who is signed in, logging in and logging out, for the React app.

These reuse the accounts app: EmailLoginForm checks the email and password
(Django's AuthenticationForm), dashboard_url_for() decides where each role
belongs, and LOGIN_REDIRECT_URL / LOGOUT_REDIRECT_URL are the same as on the
old pages.
"""

from django.conf import settings
from django.contrib import auth, messages
from django.contrib.messages import get_messages
from django.shortcuts import resolve_url
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.debug import sensitive_post_parameters
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.forms import EmailLoginForm
from accounts.models import User
from accounts.views import dashboard_url_for
from notifications.services import unread_count

from .forms_schema import form_schema
from .permissions import enforce_csrf

MESSAGE_LEVELS = {'error': 'danger'}


def flash_messages(request):
    """
    Django messages waiting for this user (and mark them as shown), as the
    alert class and text partials/_messages.html would use.
    """
    return [
        {'level': MESSAGE_LEVELS.get(m.tags, m.tags or 'info'), 'text': str(m)}
        for m in get_messages(request)
    ]


def _shell(user):
    """What the dashboard sidebar and top bar need for this user's role."""
    shell = {'unread_notifications': unread_count(user)}
    if user.role == User.Role.HEALTHCARE_PROFESSIONAL:
        from appointments.models import AppointmentStatus
        from appointments.services import professional_appointments
        from professionals.models import ProfessionalProfile

        profile = ProfessionalProfile.objects.filter(user=user).first()
        shell['pending_requests'] = (
            professional_appointments(user, status=AppointmentStatus.PENDING).count() if profile else 0
        )
        shell['profile_picture_url'] = (
            profile.profile_picture.url if profile and profile.profile_picture else None
        )
    if user.is_staff and user.is_administrator:
        from administration.access import allowed_actions, allowed_sections
        from administration.views import pending_badges

        shell.update(sections=allowed_sections(user), can=allowed_actions(user), badges=pending_badges())
    return shell


def user_data(user):
    return {
        'id': user.pk,
        'email': user.email,
        'first_name': user.first_name,
        'last_name': user.last_name,
        'full_name': user.get_full_name(),
        'role': user.role,
        'is_staff': user.is_staff,
        'is_superuser': user.is_superuser,
        'dashboard_url': str(dashboard_url_for(user) or '') or None,
        'preferred_language': user.preferred_language,
    }


def _safe_next(request, url):
    if url and url_has_allowed_host_and_scheme(
        url, allowed_hosts={request.get_host()}, require_https=request.is_secure(),
    ):
        return url
    return None


@method_decorator([never_cache, ensure_csrf_cookie], name='dispatch')
class MeView(APIView):
    """
    GET: the signed-in user (or authenticated: false), the layout data for
    their role and any waiting messages. Also sets the CSRF cookie, which
    the React app sends back in the X-CSRFToken header.
    """

    permission_classes = [AllowAny]

    def get(self, request):
        user = request.user
        data = {'authenticated': user.is_authenticated, 'messages': flash_messages(request)}
        if user.is_authenticated:
            data.update(user=user_data(user), shell=_shell(user))
        return Response(data)


@method_decorator([never_cache, ensure_csrf_cookie, sensitive_post_parameters('password')], name='dispatch')
class LoginView(APIView):
    """
    GET: the login form (labels, attributes). A signed-in user gets
    `redirect` instead, as accounts.views.LoginView redirects them.
    POST: {username, password, next}. On success the session is started and
    `redirect` says where to go (a safe `next`, else LOGIN_REDIRECT_URL);
    otherwise 400 with the form and its errors.
    """

    permission_classes = [AllowAny]

    def get(self, request):
        if request.user.is_authenticated:
            return Response({'redirect': resolve_url(settings.LOGIN_REDIRECT_URL)})
        return Response({'form': form_schema(EmailLoginForm(request))})

    def post(self, request):
        enforce_csrf(request)
        form = EmailLoginForm(request, data={
            'username': request.data.get('username', ''),
            'password': request.data.get('password', ''),
        })
        if not form.is_valid():
            return Response({'form': form_schema(form)}, status=400)
        auth.login(request, form.get_user())
        redirect_to = _safe_next(request, request.data.get('next')) or resolve_url(settings.LOGIN_REDIRECT_URL)
        return Response({'redirect': redirect_to})


@method_decorator(never_cache, name='dispatch')
class LogoutView(APIView):
    """POST only, with the CSRF token, like accounts.views.LogoutView."""

    permission_classes = [AllowAny]

    def post(self, request):
        enforce_csrf(request)
        auth.logout(request)
        messages.success(request, 'You have been logged out.')
        return Response({'redirect': resolve_url(settings.LOGOUT_REDIRECT_URL)})
