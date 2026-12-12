"""
Choosing which catalogue services a professional offers.

These functions are the single entry point for the future professional
profile editor (and any API), so the rules live in one place:
- only active services in active categories can be selected;
- a professional can select and deselect freely; nothing is pre-selected;
- assignments to services that were deactivated later are left alone,
  because the editor never shows them.
"""

from django.core.exceptions import ValidationError
from django.db import transaction

from .models import HomeCareService, ProfessionalService


def selectable_services():
    """Active catalogue services, with their category, in catalogue order."""
    return HomeCareService.objects.selectable().select_related('category')


def selected_service_ids(professional):
    """IDs of the active services the professional currently offers."""
    return set(
        ProfessionalService.objects.active()
        .filter(professional=professional)
        .values_list('service_id', flat=True)
    )


@transaction.atomic
def set_professional_services(professional, services):
    """
    Make the professional's active services exactly `services` (service
    objects or IDs): add the new ones and remove the deselected ones.

    Raises ValidationError, changing nothing, if any service is missing or
    not selectable. Returns (added_count, removed_count).
    """
    wanted = {getattr(s, 'pk', s) for s in services}
    selectable = set(
        HomeCareService.objects.selectable().filter(pk__in=wanted).values_list('pk', flat=True)
    )
    invalid = wanted - selectable
    if invalid:
        names = HomeCareService.objects.filter(pk__in=invalid).values_list('name', flat=True)
        listed = ', '.join(sorted(names)) or ', '.join(str(i) for i in sorted(invalid))
        raise ValidationError(f'These services cannot be selected: {listed}.')

    current = selected_service_ids(professional)
    to_remove = current - wanted
    removed = 0
    if to_remove:
        removed, _ = ProfessionalService.objects.filter(
            professional=professional, service_id__in=to_remove,
        ).delete()

    # Inactive services already assigned are not in `current`, so check the
    # full set to avoid trying to add a duplicate.
    already = set(
        ProfessionalService.objects.filter(professional=professional)
        .values_list('service_id', flat=True)
    )
    to_add = wanted - already
    for service_id in sorted(to_add):
        ProfessionalService.objects.create(professional=professional, service_id=service_id)
    return len(to_add), removed
