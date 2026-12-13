"""
Availability workflow helpers. Future views and APIs should go through these
functions, never edit AvailabilitySlot directly, so the ownership rule is
enforced in one place:

- a professional manages only their own slots;
- an administrator with the model permission may manage any slot;
- everyone else is refused.

Every function takes the user making the request (`acting_user`).
"""

from django.core.exceptions import PermissionDenied, ValidationError

from .models import AvailabilitySlot

EDITABLE_FIELDS = ('date', 'start_time', 'end_time', 'is_available')


def _own_profile(user):
    """The acting user's professional profile, or None."""
    if not (user and user.is_authenticated and user.is_active):
        return None
    if not user.is_healthcare_professional:
        return None
    return getattr(user, 'professional_profile', None)


def can_manage_slot(user, slot, action='change'):
    """True if `user` may change (or delete) `slot`."""
    if not (user and user.is_authenticated and user.is_active):
        return False
    if user.is_staff and user.has_perm(f'availability.{action}_availabilityslot'):
        return True
    profile = _own_profile(user)
    return profile is not None and slot.professional_id == profile.pk


def _check(user, slot, action):
    if not can_manage_slot(user, slot, action):
        raise PermissionDenied("You can only manage your own availability.")


def my_slots(acting_user):
    """The acting professional's own slots (all dates, oldest first)."""
    profile = _own_profile(acting_user)
    if profile is None:
        return AvailabilitySlot.objects.none()
    return AvailabilitySlot.objects.filter(professional=profile)


def create_slot(acting_user, *, date, start_time, end_time, is_available=True):
    """Add a slot for the acting professional. Raises PermissionDenied or ValidationError."""
    profile = _own_profile(acting_user)
    if profile is None:
        raise PermissionDenied('Only healthcare professionals with a profile can add availability.')
    return AvailabilitySlot.objects.create(
        professional=profile, date=date, start_time=start_time,
        end_time=end_time, is_available=is_available,
    )


def update_slot(acting_user, slot, **changes):
    """
    Change a slot's date, times or availability. The professional can never
    be changed. Nothing is saved if validation fails.
    """
    _check(acting_user, slot, 'change')
    unknown = set(changes) - set(EDITABLE_FIELDS)
    if unknown:
        raise ValidationError(f'These fields cannot be changed: {", ".join(sorted(unknown))}.')
    # Work on a fresh copy so a failed save leaves the caller's object untouched.
    fresh = AvailabilitySlot.objects.get(pk=slot.pk)
    for field, value in changes.items():
        setattr(fresh, field, value)
    fresh.save()
    for field in EDITABLE_FIELDS + ('updated_at',):
        setattr(slot, field, getattr(fresh, field))
    return slot


def set_slot_availability(acting_user, slot, is_available):
    return update_slot(acting_user, slot, is_available=is_available)


def delete_slot(acting_user, slot):
    _check(acting_user, slot, 'delete')
    if slot.appointments.exists():
        raise ValidationError(
            'This slot has appointments and is kept as part of their history. '
            'Mark it unavailable instead.'
        )
    slot.delete()


def bookable_slots(professional=None):
    """Slots patients may see: upcoming, available, and of a professional eligible for bookings."""
    slots = AvailabilitySlot.objects.bookable().select_related('professional__user')
    if professional is not None:
        slots = slots.filter(professional=professional)
    return slots
