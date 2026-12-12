"""
Patient-facing professional search.

Who may be found is decided by professionals.eligibility (active account,
complete profile, current verification, an approved affiliation with an
approved hospital, an active service). The filters and result details are
built from the owning apps' own query helpers:
- services: ProfessionalService.objects.active();
- availability: AvailabilitySlot.objects.open();
- hospitals: HospitalAffiliation.objects.approved() (the affiliations shown;
  an affiliation is required, but it never counts as licence verification).
"""

from django.db.models import Exists, OuterRef, Prefetch

from availability.models import AvailabilitySlot
from hospitals.models import HospitalAffiliation
from professionals.eligibility import eligible_professionals
from services.models import ProfessionalService
from verification.models import ProfessionalVerification

__all__ = [
    'eligible_professionals', 'get_discoverable_professional',
    'search_professionals', 'with_discovery_details',
]

# How many upcoming open slots each result lists.
SLOTS_PER_PROFESSIONAL = 10


def _open_slots(professional_ref, on_date=None):
    slots = AvailabilitySlot.objects.open().filter(professional=professional_ref)
    if on_date is not None:
        slots = slots.filter(date=on_date)
    return slots


def search_professionals(*, service=None, district='', professional_title='',
                         available=False, available_date=None):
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
    if available or available_date:
        qs = qs.filter(Exists(_open_slots(OuterRef('pk'), available_date)))
    return qs.order_by('user__last_name', 'user__first_name', 'pk')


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
