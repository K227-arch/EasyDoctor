"""
Forms for the administrator dashboard: search/filter forms (GET) and the few
action forms (POST). The action forms only collect input; the rules are
applied by the models and services they call.
"""

from django import forms

from accounts.forms import StyledFormMixin, normalize_phone_number
from accounts.models import User
from appointments.models import AppointmentStatus
from hospitals.models import ApprovalStatus, Hospital
from notifications.models import NotificationType
from payments.models import PaymentStatus
from professionals.models import ProfessionalProfile
from verification.models import OFFICIAL_PORTAL_URL, VerificationStatus

DATE_INPUT = forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')


def _any(label, choices):
    return [('', label)] + list(choices)


class FilterForm(forms.Form):
    """GET filter form: invalid values are ignored rather than shown as errors."""

    def __init__(self, data=None, *args, **kwargs):
        super().__init__(data or None, *args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.Select):
                widget.attrs.setdefault('class', 'form-select')
            else:
                widget.attrs.setdefault('class', 'form-control')

    def value(self, name):
        """The cleaned value of a filter, or None if it is empty or invalid."""
        if not self.is_bound:
            return None
        self.is_valid()  # cleaned_data keeps only the fields that are valid
        return self.cleaned_data.get(name) or None

    @property
    def has_filters(self):
        return any(self.value(name) for name in self.fields)


class UserFilterForm(FilterForm):
    q = forms.CharField(label='Search', required=False, max_length=100,
                        widget=forms.TextInput(attrs={'placeholder': 'Name, email or phone'}))
    role = forms.ChoiceField(label='Role', required=False, choices=_any('All roles', User.Role.choices))
    status = forms.ChoiceField(label='Account status', required=False, choices=[
        ('', 'Active and inactive'), ('active', 'Active'), ('inactive', 'Inactive'),
    ])


class VerificationFilterForm(FilterForm):
    q = forms.CharField(label='Search', required=False, max_length=100,
                        widget=forms.TextInput(attrs={'placeholder': 'Name, email or registration number'}))
    council = forms.ChoiceField(label='Council', required=False,
                                choices=_any('All councils', ProfessionalProfile.ProfessionalCouncil.choices))


class HospitalFilterForm(FilterForm):
    q = forms.CharField(label='Search', required=False, max_length=100,
                        widget=forms.TextInput(attrs={'placeholder': 'Name, registration number or district'}))
    district = forms.CharField(label='District', required=False, max_length=100,
                               widget=forms.TextInput(attrs={'placeholder': 'e.g. Kampala'}))
    status = forms.ChoiceField(label='Status', required=False, choices=_any('All statuses', ApprovalStatus.choices))
    facility_type = forms.ChoiceField(label='Facility type', required=False,
                                      choices=_any('All facility types', Hospital.FacilityType.choices))


class HospitalForm(StyledFormMixin, forms.ModelForm):
    """
    Add or edit a hospital. The status is deliberately not a field: a new
    hospital is always Pending, and approval is a separate review action
    (hospitals.review_hospital). The model validates everything on save.
    """

    class Meta:
        model = Hospital
        fields = (
            'name', 'facility_type', 'registration_number', 'district', 'address',
            'phone_number', 'email', 'website', 'latitude', 'longitude', 'description',
        )
        labels = {
            'name': 'Hospital name',
            'registration_number': 'Official registration number',
            'address': 'Physical address',
            'email': 'Email address',
        }
        help_texts = {
            'registration_number': (
                'As issued by the licensing authority, if the facility has one. '
                'Leave it blank rather than guessing.'
            ),
            'latitude': 'Optional. Decimal degrees, e.g. 0.347596.',
            'longitude': 'Optional. Decimal degrees, e.g. 32.582520.',
            'phone_number': 'For example 0414 123 456 or +256414123456.',
        }
        widgets = {'description': forms.Textarea(attrs={'rows': 3, 'maxlength': 2000})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['facility_type'].choices = [('', 'Select a facility type')] + [
            c for c in self.fields['facility_type'].choices if c[0] != ''
        ]
        self.fields['phone_number'].widget.input_type = 'tel'

    def clean_phone_number(self):
        return normalize_phone_number(self.cleaned_data['phone_number'])

    def save(self, commit=True):
        hospital = super().save(commit=False)
        if hospital._state.adding:
            hospital.status = ApprovalStatus.PENDING
        if commit:
            hospital.save()
        return hospital


class AffiliationFilterForm(FilterForm):
    q = forms.CharField(label='Search', required=False, max_length=100,
                        widget=forms.TextInput(attrs={'placeholder': 'Professional or hospital'}))
    status = forms.ChoiceField(label='Status', required=False, choices=_any('All statuses', ApprovalStatus.choices))


class AppointmentFilterForm(FilterForm):
    q = forms.CharField(label='Search', required=False, max_length=100,
                        widget=forms.TextInput(attrs={'placeholder': 'Service, district or reference no.'}))
    status = forms.ChoiceField(label='Status', required=False,
                               choices=_any('All statuses', AppointmentStatus.choices))
    patient = forms.CharField(label='Patient', required=False, max_length=100,
                              widget=forms.TextInput(attrs={'placeholder': 'Patient name or email'}))
    professional = forms.CharField(label='Professional', required=False, max_length=100,
                                   widget=forms.TextInput(attrs={'placeholder': 'Professional name or email'}))
    date_from = forms.DateField(label='Visit date from', required=False, widget=DATE_INPUT)
    date_to = forms.DateField(label='Visit date to', required=False, widget=DATE_INPUT)


class PaymentFilterForm(FilterForm):
    q = forms.CharField(label='Search', required=False, max_length=100,
                        widget=forms.TextInput(attrs={'placeholder': 'Patient, phone or reference (EDP-...)'}))
    status = forms.ChoiceField(label='Status', required=False,
                               choices=_any('All statuses', PaymentStatus.choices))
    attention = forms.ChoiceField(label='Show', required=False, choices=[
        ('', 'All payments'), ('yes', 'Needs attention only'),
    ])
    date_from = forms.DateField(label='Started from', required=False, widget=DATE_INPUT)
    date_to = forms.DateField(label='Started to', required=False, widget=DATE_INPUT)


class NotificationFilterForm(FilterForm):
    recipient = forms.CharField(label='Recipient', required=False, max_length=100,
                                widget=forms.TextInput(attrs={'placeholder': 'Name or email'}))
    notification_type = forms.ChoiceField(label='Type', required=False,
                                          choices=_any('All types', NotificationType.choices))
    read = forms.ChoiceField(label='Read status', required=False, choices=[
        ('', 'Read and unread'), ('unread', 'Unread'), ('read', 'Read'),
    ])
    date_from = forms.DateField(label='Sent from', required=False, widget=DATE_INPUT)
    date_to = forms.DateField(label='Sent to', required=False, widget=DATE_INPUT)


# -- Actions -----------------------------------------------------------------------


class VerificationDecisionForm(StyledFormMixin, forms.Form):
    """
    The result of a manual check on the official portal. The model applies
    every rule (source required, reason required for rejection, licence not
    already expired, who may decide); this form only collects the values.
    """

    status = forms.ChoiceField(
        label='Result',
        choices=[
            (VerificationStatus.UNDER_REVIEW, 'Under review (check started, no result yet)'),
            (VerificationStatus.VERIFIED, 'Verified (found and valid on the portal)'),
            (VerificationStatus.REJECTED, 'Rejected (not found, or details do not match)'),
        ],
        widget=forms.RadioSelect,
    )
    source_reference = forms.CharField(
        label='Source checked', required=False, max_length=255,
        help_text='What you checked, e.g. the portal page and the search you made. '
                  'Required for Verified and Rejected.',
        widget=forms.TextInput(attrs={
            'placeholder': f'{OFFICIAL_PORTAL_URL} - searched by registration number',
        }),
    )
    licence_expiry_date = forms.DateField(
        label='Licence expiry date', required=False,
        help_text='As shown on the portal. Leave empty if none is shown.',
        widget=DATE_INPUT,
    )
    notes = forms.CharField(
        label='Verification notes', required=False, max_length=2000,
        help_text='Explain the outcome. Required when rejecting.',
        widget=forms.Textarea(attrs={'rows': 4}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['status'].widget.attrs['class'] = 'form-check-input'


class CancelAppointmentForm(StyledFormMixin, forms.Form):
    reason = forms.CharField(
        label='Reason for cancelling', max_length=1000,
        help_text='Shown to the patient and the professional.',
        widget=forms.Textarea(attrs={'rows': 3}),
    )

