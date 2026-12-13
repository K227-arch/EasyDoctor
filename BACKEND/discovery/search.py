"""
Patient-facing professional search.

Eligibility and every filter are built from the owning apps' own query
helpers, so the rules stay defined in one place:
- verification: current_verifications() (Verified, licence not expired,
  for the registration details on the profile today);
- services: ProfessionalService.objects.active();
- availability: AvailabilitySlot.objects.open();
- hospitals: HospitalAffiliation.objects.approved() (shown only; it never
  counts as verification).
"""

from django.db.models import BooleanField, Case, Exists, OuterRef, Prefetch, Value, When

from accounts.models import User
from availability.models import AvailabilitySlot
from hospitals.models import HospitalAffiliation
from professionals.models import ProfessionalProfile
from services.models import ProfessionalService
from verification.models import ProfessionalVerification
from verification.services import current_verifications

# Sample and demo accounts (seed_sample_data, seed_demo_professionals) use
# this reserved domain, which no real email can have. Real professionals are
# listed before them; on a database without sample data nothing changes.
SAMPLE_EMAIL_DOMAIN = '@easydoctor.test'

# How many upcoming open slots each result lists.
SLOTS_PER_PROFESSIONAL = 10

# Profile fields that must be filled in for a profile to count as complete.
# (The model requires them, but rows saved without validation are skipped too.)
_REQUIRED_TEXT_FIELDS = (
    'professional_title', 'registration_number', 'professional_council',
    'qualification', 'district', 'practice_type', 'user__first_name', 'user__last_name',
)


def _open_slots(professional_ref, on_date=None):
    slots = AvailabilitySlot.objects.open().filter(professional=professional_ref)
    if on_date is not None:
        slots = slots.filter(date=on_date)
    return slots


def eligible_professionals():
    """
    Professionals patients may discover:
    - active user account with the Healthcare Professional role;
    - complete profile;
    - a current Verified verification (unexpired licence where one is recorded);
    - offers at least one active home care service.
    """
    qs = ProfessionalProfile.objects.filter(
        user__is_active=True,
        user__role=User.Role.HEALTHCARE_PROFESSIONAL,
        years_of_experience__isnull=False,
        pk__in=current_verifications().values('professional'),
    ).filter(
        Exists(ProfessionalService.objects.active().filter(professional=OuterRef('pk'))),
    )
    for field in _REQUIRED_TEXT_FIELDS:
        qs = qs.exclude(**{field: ''})
    return qs


def search_professionals(*, service=None, district='', professional_title='',
                         practice_type='', available=False, available_date=None):
    """
    Eligible professionals matching every filter given (filters combine with AND).
    `available_date` implies `available`.
    """
    qs = eligible_professionals()
    if service is not None:
        qs = qs.filter(Exists(
            ProfessionalService.objects.active().filter(professional=OuterRef('pk'), service=service)
        ))
    if district:
        qs = qs.filter(district__iexact=' '.join(district.split()))
    if professional_title:
        qs = qs.filter(professional_title=professional_title)
    if practice_type:
        qs = qs.filter(practice_type=practice_type)
    if available or available_date:
        qs = qs.filter(Exists(_open_slots(OuterRef('pk'), available_date)))
    is_sample = Case(
        When(user__email__iendswith=SAMPLE_EMAIL_DOMAIN, then=Value(True)),
        default=Value(False), output_field=BooleanField(),
    )
    # Real professionals first, then by name.
    return qs.alias(is_sample=is_sample).order_by('is_sample', 'user__last_name', 'user__first_name', 'pk')


def with_discovery_details(queryset, available_date=None):
    """
    Load everything a search result shows, in a fixed number of queries
    however many professionals are on the page.
    """
    slots = _open_slots_for_prefetch(available_date)
    return queryset.select_related('user').prefetch_related(
        Prefetch(
            'service_assignments',
            queryset=ProfessionalService.objects.active()
            .select_related('service__category')
            .order_by('service__category__display_order', 'service__category__name', 'service__id'),
            to_attr='discovery_services',
        ),
        Prefetch(
            'hospital_affiliations',
            queryset=HospitalAffiliation.objects.approved()
            .select_related('hospital').order_by('hospital__name'),
            to_attr='discovery_affiliations',
        ),
        Prefetch(
            'verification_records',
            queryset=ProfessionalVerification.objects.current().order_by('-checked_at'),
            to_attr='discovery_verifications',
        ),
        Prefetch('availability_slots', queryset=slots, to_attr='discovery_slots'),
    )


def _open_slots_for_prefetch(available_date=None):
    slots = AvailabilitySlot.objects.open().order_by('date', 'start_time')
    if available_date is not None:
        slots = slots.filter(date=available_date)
    # A sliced prefetch keeps only the first N per professional.
    return slots[:SLOTS_PER_PROFESSIONAL]


def get_discoverable_professional(pk, available_date=None):
    """One eligible professional with result details, or None."""
    return with_discovery_details(eligible_professionals().filter(pk=pk), available_date).first()
