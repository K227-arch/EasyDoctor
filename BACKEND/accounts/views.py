"""
Registration, login, logout, password reset and the after-login redirect.

Passwords are only ever checked and hashed by Django (AuthenticationForm,
set_password); the role of a new account is set here, never from the form.
"""

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from .forms import (
    EmailLoginForm,
    PatientProfileRegistrationForm,
    PatientRegistrationForm,
    ProfessionalProfileRegistrationForm,
    ProfessionalRegistrationForm,
    StyledPasswordResetForm,
    StyledSetPasswordForm,
)

ACCOUNT_CREATION_FAILED = (
    'We could not create your account. Please check your details and try again.'
)

ALLOWED_LANGUAGES = {'eng', 'ach', 'lgg', 'lug', 'nyn', 'teo'}


@login_required
@require_POST
def set_language(request):
    lang = request.POST.get('preferred_language', '')
    if lang in ALLOWED_LANGUAGES:
        request.user.preferred_language = lang
        request.user.save(update_fields=['preferred_language'])
        messages.success(request, 'Language preference updated.')
    next_url = request.POST.get('next', '')
    # Only allow relative URLs to prevent open redirect
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect('accounts:dashboard')


# -- After login ------------------------------------------------------------


def dashboard_url_for(user):
    """Where a signed-in user belongs. Returns None if there is no page for them."""
    if user.is_staff and user.is_administrator:
        # Administrators use the administrator dashboard (which links to the
        # Django admin for anything it does not cover).
        return reverse_lazy('administration:dashboard')
    if user.is_staff:
        # Other staff use the Django admin, which enforces its own staff and
        # model permissions.
        return reverse_lazy('admin:index')
    if user.is_patient:
        return reverse_lazy('patients:dashboard')
    if user.is_healthcare_professional:
        return reverse_lazy('professionals:dashboard')
    return None


@login_required
def dashboard(request):
    """The LOGIN_REDIRECT_URL: send each user to the dashboard for their role."""
    url = dashboard_url_for(request.user)
    if url is None:
        # e.g. an Administrator-role account that has not been given staff access.
        messages.info(
            request,
            'Your account does not have access to a dashboard yet. '
            'Please contact an EasyDoctor administrator.',
        )
        return redirect('home')
    return redirect(url)


# -- Registration -----------------------------------------------------------


def register(request):
    """Choose between patient and professional registration."""
    if request.user.is_authenticated:
        return redirect('accounts:dashboard')
    return render(request, 'accounts/register_choice.html')


def _register(request, *, account_form_class, profile_form_class, template_name, success_message):
    if request.user.is_authenticated:
        messages.info(request, 'You are already signed in.')
        return redirect('accounts:dashboard')

    if request.method == 'POST':
        account_form = account_form_class(request.POST)
        profile_form = profile_form_class(request.POST)
        # Validate both so every error is shown at once.
        forms_valid = [account_form.is_valid(), profile_form.is_valid()]
        if all(forms_valid):
            try:
                # The user and profile are created together or not at all.
                with transaction.atomic():
                    user = account_form.save()
                    profile = profile_form.save(commit=False)
                    profile.user = user
                    profile.save()
            except IntegrityError:
                # e.g. the same email registered at the same moment elsewhere.
                account_form.add_error(None, ACCOUNT_CREATION_FAILED)
            else:
                login(request, user)
                messages.success(request, success_message)
                return redirect('accounts:dashboard')
    else:
        account_form = account_form_class()
        profile_form = profile_form_class()

    return render(request, template_name, {
        'account_form': account_form,
        'profile_form': profile_form,
    })


@sensitive_post_parameters('password1', 'password2')
@never_cache
def register_patient(request):
    return _register(
        request,
        account_form_class=PatientRegistrationForm,
        profile_form_class=PatientProfileRegistrationForm,
        template_name='accounts/register_patient.html',
        success_message='Welcome to EasyDoctor! Your patient account has been created.',
    )


@sensitive_post_parameters('password1', 'password2')
@never_cache
def register_professional(request):
    return _register(
        request,
        account_form_class=ProfessionalRegistrationForm,
        profile_form_class=ProfessionalProfileRegistrationForm,
        template_name='accounts/register_professional.html',
        success_message=(
            'Your professional account has been created. We will verify your '
            'registration details before patients can find you.'
        ),
    )


# -- Login and logout ---------------------------------------------------------


class LoginView(auth_views.LoginView):
    template_name = 'accounts/login.html'
    authentication_form = EmailLoginForm
    redirect_authenticated_user = True


class LogoutView(auth_views.LogoutView):
    """POST only (Django's default), so logging out always needs a CSRF token."""

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        messages.success(request, 'You have been logged out.')
        return response


# -- Password reset (Django's built-in views and tokens) --------------------


class PasswordResetView(auth_views.PasswordResetView):
    template_name = 'accounts/password_reset_form.html'
    form_class = StyledPasswordResetForm
    email_template_name = 'accounts/emails/password_reset_email.txt'
    subject_template_name = 'accounts/emails/password_reset_subject.txt'
    success_url = reverse_lazy('accounts:password-reset-done')


class PasswordResetDoneView(auth_views.PasswordResetDoneView):
    template_name = 'accounts/password_reset_done.html'


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    template_name = 'accounts/password_reset_confirm.html'
    form_class = StyledSetPasswordForm
    success_url = reverse_lazy('accounts:password-reset-complete')


class PasswordResetCompleteView(auth_views.PasswordResetCompleteView):
    template_name = 'accounts/password_reset_complete.html'
