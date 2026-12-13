"""
Affiliation requests made by professionals themselves.

A professional asks to be recorded as working at an approved hospital. The
request always starts as Pending and is reviewed by an administrator (the
administration dashboard or the Django admin), never by the professional.
Nothing here can approve or reject a request.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction

from accounts.models import User
from professionals.models import ProfessionalProfile

from .models import ApprovalStatus, Hospital, HospitalAffiliation

DUPLICATE_PENDING_MESSAGE = 'You already have a pending affiliation request with this hospital.'
ALREADY_APPROVED_MESSAGE = 'You already have an approved affiliation with this hospital.'
HOSPITAL_NOT_APPROVED_MESSAGE = 'Choose a hospital that has been approved by EasyDoctor.'


def _own_professional_profile(acting_user):
    """The acting user's own profile; requests are only ever made for oneself."""
    if not (acting_user.is_authenticated and acting_user.is_active
            and acting_user.role == User.Role.HEALTHCARE_PROFESSIONAL):
        raise PermissionDenied('Only active healthcare professionals can request affiliations.')
    profile = ProfessionalProfile.objects.filter(user=acting_user).first()
    if profile is None:
        raise PermissionDenied('Your professional profile has not been set up yet.')
    return profile


def request_affiliation(acting_user, *, hospital, position, start_date, department=''):
    """
    Create a Pending affiliation request for the acting professional.

    - the professional is always the acting user's own profile;
    - the hospital must be approved;
    - a pending or approved affiliation with the same hospital blocks a new
      request; a rejected one does not, so the professional may apply again.
    """
    professional = _own_professional_profile(acting_user)
    with transaction.atomic():
        # Read the hospital again, locked, so its status is current.
        hospital = Hospital.objects.select_for_update().filter(pk=getattr(hospital, 'pk', None)).first()
        if hospital is None or hospital.status != ApprovalStatus.APPROVED:
            raise ValidationError({'hospital': HOSPITAL_NOT_APPROVED_MESSAGE})

        existing = set(
            HospitalAffiliation.objects.active()
            .filter(hospital=hospital, professional=professional)
            .values_list('status', flat=True)
        )
        if ApprovalStatus.APPROVED in existing:
            raise ValidationError({'hospital': ALREADY_APPROVED_MESSAGE})
        if ApprovalStatus.PENDING in existing:
            raise ValidationError({'hospital': DUPLICATE_PENDING_MESSAGE})

        affiliation = HospitalAffiliation(
            hospital=hospital,
            professional=professional,
            position=position,
            department=department or '',
            start_date=start_date,
            status=ApprovalStatus.PENDING,  # never taken from the request
        )
        try:
            with transaction.atomic():
                affiliation.save()  # full_clean(), then the database constraint
        except IntegrityError:
            # A simultaneous request got there first.
            raise ValidationError({'hospital': DUPLICATE_PENDING_MESSAGE})
    return affiliation
