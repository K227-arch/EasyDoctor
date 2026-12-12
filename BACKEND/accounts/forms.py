import re

from django import forms
from django.contrib.auth.forms import (
    AdminUserCreationForm,
    AuthenticationForm,
    BaseUserCreationForm,
    PasswordChangeForm,
    PasswordResetForm,
    SetPasswordForm,
    UserChangeForm,
)
from django.core.exceptions import ValidationError

from patients.models import PatientProfile
from professionals.models import ProfessionalProfile

from .models import User

# Django's built-in user forms point at its default User model (which has a
# username). These subclasses reuse all their password handling but target
# the EasyDoctor User model.


class UserCreationAdminForm(AdminUserCreationForm):
    class Meta(AdminUserCreationForm.Meta):
        model = User
        fields = ('email', 'first_name', 'last_name', 'phone_number', 'role')


class UserChangeAdminForm(UserChangeForm):
    class Meta(UserChangeForm.Meta):
        model = User
        fields = '__all__'


# -- Public site forms ------------------------------------------------------
#
# Forms for the public registration, login and password reset pages. They
# only style and combine existing behaviour: passwords are validated and
# hashed by Django, and every model's own validation still runs on save.


class StyledFormMixin:
    """
    Add Bootstrap classes to every widget, and mark fields with errors as
    invalid (with aria-describedby pointing at the error text) after validation.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                css_class = 'form-check-input'
            elif isinstance(widget, forms.Select):
                css_class = 'form-select'
            else:
                css_class = 'form-control'
            widget.attrs['class'] = f"{widget.attrs.get('class', '')} {css_class}".strip()

    def full_clean(self):
        super().full_clean()
        for name in self.errors:
            if name not in self.fields:
                continue  # non-field errors
            bound_field = self[name]
            attrs = self.fields[name].widget.attrs
            attrs['class'] = f"{attrs.get('class', '')} is-invalid".strip()
            described_by = [f'{bound_field.auto_id}_error']
            if self.fields[name].help_text:
                described_by.append(f'{bound_field.auto_id}_helptext')
            attrs['aria-describedby'] = ' '.join(described_by)


def _with_placeholder_choice(field, placeholder):
    """Replace the "---------" blank choice of a choice field with a clear prompt."""
    field.choices = [('', placeholder)] + [choice for choice in field.choices if choice[0] != '']


def normalize_phone_number(value):
    """
    Accept common ways of writing a Ugandan number and return international
    format: '0712 345 678' and '256712345678' become '+256712345678'.
    Anything else is returned without spaces, dashes or brackets, for the
    User model's validator to accept or reject.
    """
    compact = re.sub(r'[\s\-().]', '', value or '')
    if re.fullmatch(r'0\d{9}', compact):
        return '+256' + compact[1:]
    if re.fullmatch(r'256\d{9}', compact):
        return '+' + compact
    return compact


class AccountRegistrationForm(StyledFormMixin, BaseUserCreationForm):
    """
    The account part of registration. The role is fixed by the subclass and
    never taken from submitted data; staff and superuser flags stay off.
    """

    role = None  # set by subclasses

    class Meta:
        model = User
        fields = ('first_name', 'last_name', 'email', 'phone_number')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['phone_number'].required = True
        self.fields['phone_number'].help_text = 'For example 0712 345 678 or +256712345678.'
        self.fields['password1'].label = 'Password'
        self.fields['password2'].label = 'Confirm password'
        self.fields['password2'].help_text = ''
        autocomplete = {
            'first_name': 'given-name',
            'last_name': 'family-name',
            'email': 'email',
            'phone_number': 'tel',
        }
        for name, value in autocomplete.items():
            self.fields[name].widget.attrs['autocomplete'] = value
        # Django focuses the login field (email); start at the top of the form instead.
        self.fields['email'].widget.attrs.pop('autofocus', None)
        self.fields['first_name'].widget.attrs['autofocus'] = True
        self.fields['phone_number'].widget.input_type = 'tel'

    def clean_email(self):
        email = User.objects.normalize_email(self.cleaned_data['email'])
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError(
                'An account with this email address already exists. '
                'Log in instead, or reset your password if you have forgotten it.',
                code='duplicate_email',
            )
        return email

    def clean_phone_number(self):
        return normalize_phone_number(self.cleaned_data['phone_number'])

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = self.role
        user.is_staff = False
        user.is_superuser = False
        if commit:
            user.save()
        return user


class PatientRegistrationForm(AccountRegistrationForm):
    role = User.Role.PATIENT


class ProfessionalRegistrationForm(AccountRegistrationForm):
    role = User.Role.HEALTHCARE_PROFESSIONAL


class PatientProfileRegistrationForm(StyledFormMixin, forms.ModelForm):
    """The PatientProfile fields required at registration."""

    class Meta:
        model = PatientProfile
        fields = ('district',)
        help_texts = {'district': 'The district where you would like to receive care.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['district'].widget.attrs['autocomplete'] = 'address-level2'


class ProfessionalProfileRegistrationForm(StyledFormMixin, forms.ModelForm):
    """
    The ProfessionalProfile fields required at registration, with the
    model's own choices. Saving the profile opens a Pending verification
    (verification.signals); it never verifies the professional.
    """

    class Meta:
        model = ProfessionalProfile
        fields = (
            'professional_title', 'professional_council', 'registration_number',
            'qualification', 'years_of_experience', 'district', 'practice_type',
        )
        labels = {
            'professional_title': 'Professional category',
            'registration_number': 'Professional registration number',
        }
        help_texts = {
            'district': 'The district where you offer home visits.',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _with_placeholder_choice(self.fields['professional_title'], 'Select your category')
        _with_placeholder_choice(self.fields['professional_council'], 'Select your council')
        _with_placeholder_choice(self.fields['practice_type'], 'Select your practice type')
        self.fields['years_of_experience'].widget.attrs.update({'min': 0, 'max': 70})


class EmailLoginForm(StyledFormMixin, AuthenticationForm):
    """Django's login form, labelled for the email address the User model logs in with."""

    error_messages = {
        **AuthenticationForm.error_messages,
        'invalid_login': 'The email address or password is incorrect. Please try again.',
    }

    def __init__(self, request=None, *args, **kwargs):
        super().__init__(request, *args, **kwargs)
        username = self.fields['username']
        username.label = 'Email address'
        username.widget = forms.EmailInput(attrs={
            **username.widget.attrs,
            'autocomplete': 'email',
            'autofocus': True,
        })
        self.fields['password'].widget.attrs['autocomplete'] = 'current-password'


class StyledPasswordResetForm(StyledFormMixin, PasswordResetForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['email'].label = 'Email address'
        self.fields['email'].widget.attrs['autofocus'] = True


class StyledSetPasswordForm(StyledFormMixin, SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['new_password1'].label = 'New password'
        self.fields['new_password2'].label = 'Confirm new password'
        self.fields['new_password2'].help_text = ''


class StyledPasswordChangeForm(StyledFormMixin, PasswordChangeForm):
    """Change password from a dashboard (the current password is required)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['new_password2'].label = 'Confirm new password'
        self.fields['new_password2'].help_text = ''


class LanguagePreferenceForm(StyledFormMixin, forms.ModelForm):
    """Standalone form for changing preferred_language only."""

    class Meta:
        model = User
        fields = ('preferred_language',)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['preferred_language'].label = 'Language preference'
        self.fields['preferred_language'].help_text = (
            'Dashboard text will be shown in this language where translations are available.'
        )
