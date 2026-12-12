"""
Forms for the patient dashboard pages. They collect and validate input only;
the rules for booking, cancelling and searching stay in the owning apps
(appointments.services, discovery.search) and in the models.
"""

from django import forms
from django.db.models import Q

from accounts.forms import StyledFormMixin, StyledPasswordChangeForm, normalize_phone_number  # noqa: F401 (StyledPasswordChangeForm is used by patients.views)
from accounts.models import User
from availability.models import kampala_now
from availability.services import bookable_slots
from discovery.forms import ProfessionalSearchForm
from services.models import HomeCareService, ServiceCategory

from .models import PatientProfile


# -- Profile ------------------------------------------------------------------


class PatientAccountForm(StyledFormMixin, forms.ModelForm):
    """The account details a patient may change. Email (the login) and role are not editable."""

    class Meta:
        model = User
        fields = ('first_name', 'last_name', 'phone_number')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['phone_number'].required = True
        self.fields['phone_number'].help_text = 'For example 0712 345 678 or +256712345678.'
        self.fields['phone_number'].widget.input_type = 'tel'

    def clean_phone_number(self):
        return normalize_phone_number(self.cleaned_data['phone_number'])


class PatientProfileForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = PatientProfile
        fields = ('district', 'address', 'date_of_birth', 'gender')
        widgets = {'date_of_birth': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')}
        labels = {'address': 'Home address'}
        help_texts = {
            'district': 'Used as the default district for home visits.',
            'address': 'Village, street or landmark. Used as the default home visit address.',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['gender'].choices = [('', 'Prefer not to answer')] + [
            c for c in self.fields['gender'].choices if c[0] != ''
        ]


# -- Finding professionals ----------------------------------------------------


def grouped_service_choices(empty_label):
    """Active services grouped by category, for a <select> with optgroups."""
    choices = [('', empty_label)]
    categories = ServiceCategory.objects.active().prefetch_related('services')
    for category in categories:
        services = [(s.pk, s.name) for s in category.services.all() if s.is_active]
        if services:
            choices.append((category.name, services))
    return choices


class PatientProfessionalSearchForm(StyledFormMixin, ProfessionalSearchForm):
    """
    The discovery search form (same fields, validation and filters) plus a
    name search, which is applied on top of discovery.search_professionals().
    """

    q = forms.CharField(label='Search by name', max_length=100, required=False)

    field_order = ['q', 'service', 'district', 'professional_title', 'practice_type',
                   'available', 'available_date']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        fields = self.fields
        fields['q'].widget.attrs['placeholder'] = 'e.g. Grace Akello'
        fields['service'].label = 'Home healthcare service'
        fields['service'].choices = grouped_service_choices('All services')
        fields['district'].widget.attrs['placeholder'] = 'e.g. Kampala'
        fields['professional_title'].label = 'Professional category'
        fields['professional_title'].choices = [('', 'All categories')] + [
            c for c in fields['professional_title'].choices if c[0] != ''
        ]
        fields['practice_type'].label = 'Practice'
        fields['practice_type'].choices = [('', 'Any practice type')] + [
            c for c in fields['practice_type'].choices if c[0] != ''
        ]
        fields['available'].label = 'Has open time slots'
        fields['available_date'].label = 'Available on'
        fields['available_date'].help_text = 'Only professionals with open time slots on this date.'
        fields['available_date'].widget = forms.DateInput(
            attrs={'type': 'date', 'class': 'form-control'}, format='%Y-%m-%d',
        )

    def name_terms(self):
        return (self.cleaned_data.get('q') or '').split()


def filter_by_name(queryset, terms):
    """Every word must match the professional's first or last name."""
    for term in terms:
        queryset = queryset.filter(
            Q(user__first_name__icontains=term) | Q(user__last_name__icontains=term)
        )
    return queryset


# -- Appointments --------------------------------------------------------------


class SlotChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, slot):
        return f'{slot.date:%a %d %b %Y}, {slot.start_time:%H:%M}–{slot.end_time:%H:%M}'


class AppointmentRequestForm(StyledFormMixin, forms.Form):
    """
    Choose a service and time slot from the professional's own offer.
    request_appointment() and the Appointment model make the final checks
    (verification, slot still free, no clash for the patient).
    """

    service = forms.ModelChoiceField(queryset=HomeCareService.objects.none(), label='Service')
    slot = SlotChoiceField(queryset=None, label='Time slot', empty_label='Choose a time')
    address = forms.CharField(label='Home visit address', max_length=255)
    district = forms.CharField(max_length=100)
    contact_number = forms.CharField(
        label='Contact number', max_length=20,
        help_text='The professional will use this number to reach you about the visit.',
    )
    notes = forms.CharField(
        label='Notes for the professional', max_length=1000, required=False,
        widget=forms.Textarea(attrs={'rows': 3}),
        help_text='Optional. Anything that helps the professional prepare, such as directions.',
    )

    accept_fee = forms.BooleanField(
        label='I understand that the booking fee is non-refundable.',
        required=False,  # required only when booking payments are on (see __init__)
    )

    def __init__(self, *args, professional, payments=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.payments = payments
        self.fields['service'].queryset = HomeCareService.objects.selectable().filter(
            professional_assignments__professional=professional,
        ).select_related('category').order_by('category__display_order', 'id')
        self.fields['service'].empty_label = 'Choose a service'
        if payments:
            from payments.services import booking_fee

            def label(service):
                fee = booking_fee(service)
                if fee is None:
                    return f'{service.name} (not available to book yet)'
                return f'{service.name}: UGX {service.price:,} (booking fee UGX {fee:,})'

            self.fields['service'].label_from_instance = label
            self.fields['accept_fee'].required = True
            self.fields['accept_fee'].error_messages['required'] = (
                'Please confirm that you understand the booking fee is non-refundable.'
            )
            self.fields['contact_number'].label = 'Mobile money number'
            self.fields['contact_number'].help_text = (
                'The booking fee is requested from this MTN or Airtel number, and the professional '
                'will use it to reach you about the visit.'
            )
        else:
            del self.fields['accept_fee']
        now = kampala_now()
        self.fields['slot'].queryset = (
            bookable_slots(professional)
            # Only slots that have not started can be requested.
            .filter(Q(date__gt=now.date()) | Q(date=now.date(), start_time__gt=now.time()))
            .order_by('date', 'start_time')
        )
        self.fields['contact_number'].widget.input_type = 'tel'

    def clean_contact_number(self):
        return normalize_phone_number(self.cleaned_data['contact_number'])


class CancelAppointmentForm(forms.Form):
    reason = forms.CharField(max_length=1000, required=False, widget=forms.Textarea(attrs={'rows': 3}))
