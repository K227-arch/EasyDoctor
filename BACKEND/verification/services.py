"""
Verification workflow helpers. Other apps should use these to ask "is this
professional verified?" rather than reading statuses themselves.
"""
from django.db import transaction

from professionals.models import ProfessionalProfile

from .models import ProfessionalVerification


def current_verifications():
    return ProfessionalVerification.objects.current()


def get_current_verification(professional):
    """The Verified, unexpired check of the professional's current details, or None."""
    return (
        current_verifications()
        .filter(professional=professional)
        .order_by('-checked_at')
        .first()
    )


def is_professional_verified(professional):
    return current_verifications().filter(professional=professional).exists()


def verified_professionals():
    """Professional profiles that are currently verified."""
    return ProfessionalProfile.objects.filter(
        pk__in=current_verifications().values('professional')
    )


def request_verification(professional):
    """
    Open a Pending check for the professional's current registration details,
    unless one is already open or they are already currently verified.
    Returns the new record, or None if nothing was needed.
    """
    records = ProfessionalVerification.objects.filter(
        professional=professional,
        registration_number=professional.registration_number,
        professional_council=professional.professional_council,
    )
    if records.open().exists() or records.current().exists():
        return None
    return ProfessionalVerification.objects.create(professional=professional)


def expire_lapsed_verifications():
    """
    Mark Verified records whose licence has expired as Expired, and open a new
    Pending check so the renewed licence gets verified. Returns how many expired.
    """
    count = 0
    for record in ProfessionalVerification.objects.expired_but_marked_verified().select_related('professional'):
        with transaction.atomic():
            record.mark_expired()
            if record.professional:
                request_verification(record.professional)
        count += 1
    return count
