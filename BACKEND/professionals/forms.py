"""
Forms for the healthcare professional dashboard. They collect and validate
input only; the rules stay in the owning apps and models:

- services.selection: which services may be offered;
- availability.services and AvailabilitySlot: slot ownership, overlaps,
  past dates, booked slots;
- appointments.services: accepting, rejecting, cancelling and completing;
- hospitals.services: affiliation requests (always Pending, own profile only).

Registration details (name, professional title, council, registration
number) are not editable here: they are what an administrator verifies,
so changing them goes through EasyDoctor (see the profile page).
"""

from django import forms

from accounts.forms import StyledFormMixin, normalize_phone_number
from accounts.models import User
from availability.models import kampala_now
from hospitals.models import Hospital
from services.selection import selectable_services

from .models import ProfessionalProfile


# -- Profile ------------------------------------------------------------------


class ProfessionalContactForm(StyledFormMixin, forms.ModelForm):
    """The account detail a professional may change: their phone number."""

    class Meta:
        model = User
        fields = ('phone_number',)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields['phone_number']
        field.required = True
        field.help_text = (
            'For example 0712 345 678 or +256712345678. Not shown to patients; '
            'EasyDoctor uses it to contact you.'
        )
        field.widget.input_type = 'tel'

    def clean_phone_number(self):
        return normalize_phone_number(self.cleaned_data['phone_number'])


class ProfessionalProfileForm(StyledFormMixin, forms.ModelForm):
    """
    Practice details a professional may keep up to date themselves. The
    registration number and council are deliberately left out: changing them
    must go through verification again.
    """

    remove_profile_picture = forms.BooleanField(
        label='Remove my current photo', required=False,
    )

    class Meta:
        model = ProfessionalProfile
        fields = ('bio', 'qualification', 'years_of_experience', 'profile_picture',
                  'district', 'address')
        labels = {
            'bio': 'Biography',
            'years_of_experience': 'Years of experience',
            'profile_picture': 'Profile photo',
            'address': 'Practice address',
        }
        help_texts = {
            'bio': 'Shown on your public profile. Up to 1000 characters.',
            'address': 'Optional. Not shown to patients.',
            'district': 'Patients search by district.',
        }
        widgets = {
            'bio': forms.Textarea(attrs={'rows': 5, 'maxlength': 1000}),
            'profile_picture': forms.FileInput(attrs={'accept': 'image/jpeg,image/png,image/webp'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['years_of_experience'].widget.attrs.update({'min': 0, 'max': 70})
        if not (self.instance and self.instance.profile_picture):
            del self.fields['remove_profile_picture']

    def save(self, commit=True):
        profile = super().save(commit=False)
        new_upload = 'profile_picture' in self.changed_data
        if self.cleaned_data.get('remove_profile_picture') and not new_upload:
            # The file stays in storage; only the link from the profile is cleared.
            profile.profile_picture = ''
        if commit:
            profile.save()
        return profile


# -- Hospital affiliations ------------------------------------------------------


class HospitalChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f'{obj.name} ({obj.district})'


class AffiliationRequestForm(StyledFormMixin, forms.Form):
    """
    A request to be affiliated with an approved hospital. Deliberately not a
    ModelForm: the professional and the status are never taken from input
    (hospitals.services.request_affiliation sets them).
    """

    hospital = HospitalChoiceField(
        queryset=None, empty_label='Select an approved hospital',
        error_messages={'invalid_choice': 'Choose a hospital from the list of approved hospitals.'},
    )
    position = forms.CharField(
        max_length=100, help_text='e.g. Consultant Physician, Ward Nurse.',
    )
    department = forms.CharField(max_length=100, required=False, help_text='Optional.')
    start_date = forms.DateField(
        label='Start date',
        widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
        help_text='When you started working at this hospital.',
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['hospital'].queryset = Hospital.objects.approved().order_by('name', 'district')
        self.fields['start_date'].widget.attrs['max'] = kampala_now().date().isoformat()

    def clean_start_date(self):
        start = self.cleaned_data['start_date']
        if start > kampala_now().date():
            raise forms.ValidationError('The start date cannot be in the future.')
        return start


# -- Services -----------------------------------------------------------------


class ServiceSelectionForm(forms.Form):
    """
    The full set of services the professional offers. Only active services
    in active categories are valid choices; set_professional_services()
    applies the change (and checks again).
    """

    services = forms.ModelMultipleChoiceField(
        queryset=None, required=False, widget=forms.CheckboxSelectMultiple,
        error_messages={'invalid_choice': 'One of the selected services is not available any more.'},
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['services'].queryset = selectable_services()


# -- Availability ---------------------------------------------------------------


class AvailabilitySlotForm(StyledFormMixin, forms.Form):
    """
    Date and times of a slot, in Kampala time. The model makes the final
    checks: end after start, no past dates, no overlaps, booked slots keep
    their time.
    """

    date = forms.DateField(widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'))
    start_time = forms.TimeField(label='Start time', widget=forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'))
    end_time = forms.TimeField(label='End time', widget=forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'))
    is_available = forms.BooleanField(
        label='Offer this slot to patients', required=False, initial=True,
        help_text='Untick to keep the slot but stop patients from requesting it.',
    )

    def __init__(self, *args, editing=False, lock_times=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['date'].widget.attrs['min'] = kampala_now().date().isoformat()
        if not editing:
            # New slots are always offered; they can be switched off afterwards.
            del self.fields['is_available']
        if lock_times:
            # A booked slot keeps its time (the model refuses the change too).
            for name in ('date', 'start_time', 'end_time'):
                self.fields[name].disabled = True
                self.fields[name].help_text = ''
            self.fields['date'].help_text = 'This slot has been booked, so its date and time cannot change.'

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get('start_time'), cleaned.get('end_time')
        if start and end and end <= start:
            self.add_error('end_time', 'The end time must be later than the start time.')
        return cleaned

    def slot_values(self):
        data = self.cleaned_data
        values = {name: data[name] for name in ('date', 'start_time', 'end_time')}
        if 'is_available' in self.fields:
            values['is_available'] = data['is_available']
        return values


# -- Appointments ----------------------------------------------------------------


class ProfessionalCancelForm(forms.Form):
    """A professional must say why they are cancelling (appointments.services checks too)."""

    reason = forms.CharField(
        max_length=1000, widget=forms.Textarea(attrs={'rows': 3}),
        error_messages={'required': 'Give a reason for cancelling this appointment.'},
    )
