"""
Who may use the administrator dashboard, and what they may do there.

Every page needs an *administrator*: a signed-in, active account with the
Administrator role AND staff access (the same rule the after-login redirect
uses). Patients, healthcare professionals and other staff get 403 Forbidden;
visitors are sent to the login page.

On top of that, each section needs the Django model permission that the
Django admin already uses for the same data, and each action needs the
permission that guards it there (e.g. hospitals.review_hospital to approve a
hospital). Superusers have every permission. All of this is checked on the
server for every request; hiding a button in a template is only a courtesy.
"""

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.views.decorators.cache import never_cache

from verification.models import REVIEW_PERMISSION

# Section -> permission needed to open it.
VIEW_PERMISSIONS = {
    'users': 'accounts.view_user',
    'verification': 'verification.view_professionalverification',
    'hospitals': 'hospitals.view_hospital',
    'affiliations': 'hospitals.view_hospitalaffiliation',
    'services': 'services.view_servicecategory',
    'appointments': 'appointments.view_appointment',
    'notifications': 'notifications.view_notification',
    'payments': 'payments.view_bookingpayment',
}

# Action -> permission needed to perform it.
ACTION_PERMISSIONS = {
    'change_user_status': 'accounts.change_user',
    'review_verification': REVIEW_PERMISSION,
    'add_hospital': 'hospitals.add_hospital',        # add by hand or import a CSV file
    'change_hospital': 'hospitals.change_hospital',  # edit a hospital's details
    'review_hospital': 'hospitals.review_hospital',
    'review_affiliation': 'hospitals.review_hospitalaffiliation',
    'change_category': 'services.change_servicecategory',
    'change_service': 'services.change_homecareservice',
    'cancel_appointment': 'appointments.change_appointment',
}


def is_administrator(user):
    return bool(
        user and user.is_authenticated and user.is_active
        and user.is_staff and user.is_administrator
    )


def check_action(user, action):
    """Raise PermissionDenied unless the administrator may perform `action`."""
    if not (is_administrator(user) and user.has_perm(ACTION_PERMISSIONS[action])):
        raise PermissionDenied


def administrator_required(section=None):
    """
    Decorator for dashboard views. `section` (a VIEW_PERMISSIONS key) adds
    that section's view permission. Responses are never cached, because the
    pages show personal details.
    """

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not is_administrator(request.user):
                raise PermissionDenied
            if section and not request.user.has_perm(VIEW_PERMISSIONS[section]):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return login_required(never_cache(wrapper))

    return decorator


def allowed_sections(user):
    """{section: True/False} for the sidebar and templates."""
    return {name: user.has_perm(perm) for name, perm in VIEW_PERMISSIONS.items()}


def allowed_actions(user):
    return {name: user.has_perm(perm) for name, perm in ACTION_PERMISSIONS.items()}
