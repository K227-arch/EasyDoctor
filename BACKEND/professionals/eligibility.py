"""
Who patients may find and book: the one place the rule is defined.

A professional is eligible when ALL of these hold:
- active:           an active user account with the Healthcare Professional role;
- profile_complete: every required profile field is filled in;
- verified:         a current Verified licence check (verification app);
- affiliated:       at least one approved affiliation with an approved hospital
                    (hospitals app);
- has_service:      at least one active home care service (services app).

Licence verification and hospital affiliation are separate conditions:
neither one satisfies or changes the other. Search, profile pages, the
appointment request page, bookable slots, new appointments, acceptance of
new appointments and the professional dashboard all use this module.
Other modules should not define eligibility rules of their own.
"""

from typing import NamedTuple

from django.db.models import Exists, OuterRef, Q

from accounts.models import User

from .models import ProfessionalProfile

# Profile fields that must be filled in for a profile to count as complete.
# (The model requires them, but rows saved without validation are skipped too.)
# practice_type is legacy and never checked: approved hospital affiliation records replace it.
REQUIRED_TEXT_FIELDS = (
    'professional_title', 'registration_number', 'professional_council',
    'qualification', 'district', 'user__first_name', 'user__last_name',
)


def _conditions():
    """Each eligibility condition as a filter on ProfessionalProfile, in display order."""
    # Imported here: these apps import professionals.models themselves.
    from hospitals.models import HospitalAffiliation
    from services.models import ProfessionalService
    from verification.services import current_verifications

    profile_complete = Q(years_of_experience__isnull=False)
    for field in REQUIRED_TEXT_FIELDS:
        profile_complete &= ~Q(**{field: ''})
    return {
        'active': Q(user__is_active=True, user__role=User.Role.HEALTHCARE_PROFESSIONAL),
        'profile_complete': profile_complete,
        'verified': Q(pk__in=current_verifications().values('professional')),
        'affiliated': Q(Exists(
            HospitalAffiliation.objects.approved().filter(professional=OuterRef('pk'))
        )),
        'has_service': Q(Exists(
            ProfessionalService.objects.active().filter(professional=OuterRef('pk'))
        )),
    }


def eligible_professionals():
    """Professional profiles that patients may discover and send new booking requests to."""
    qs = ProfessionalProfile.objects.all()
    for condition in _conditions().values():
        qs = qs.filter(condition)
    return qs


def is_professional_eligible(professional):
    return eligible_professionals().filter(pk=professional.pk).exists()


class Eligibility(NamedTuple):
    """Which conditions one professional meets. Field order is display order."""

    active: bool
    profile_complete: bool
    verified: bool
    affiliated: bool
    has_service: bool

    @property
    def eligible(self):
        return all(self)

    @property
    def missing(self):
        """Names of the conditions not met, in order."""
        return [name for name, met in self._asdict().items() if not met]


def check_eligibility(professional):
    """
    Each condition checked on its own (one query each), so a page can say
    what is missing. Uses the same filters as eligible_professionals(), so
    `check_eligibility(p).eligible == is_professional_eligible(p)`.
    """
    own = ProfessionalProfile.objects.filter(pk=professional.pk)
    return Eligibility(**{
        name: own.filter(condition).exists() for name, condition in _conditions().items()
    })


# What a professional needs to do about each condition, for messages addressed to them.
PROFESSIONAL_MESSAGES = {
    'active': 'Your account is not active.',
    'profile_complete': 'Your professional profile is incomplete.',
    'verified': 'Your verification is not current.',
    'affiliated': 'You need an approved affiliation with an approved hospital.',
    'has_service': 'You need at least one active home care service.',
}

# Why a patient cannot book this professional, for messages addressed to patients.
PATIENT_MESSAGES = {
    'active': 'This professional is not currently available for bookings.',
    'profile_complete': 'This professional is not currently available for bookings.',
    'verified': 'This professional is not currently verified and cannot receive bookings.',
    'affiliated': (
        'This professional does not have an approved hospital affiliation '
        'and cannot receive bookings.'
    ),
    'has_service': 'This professional does not currently offer any services.',
}
