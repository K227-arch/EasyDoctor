"""
Appointment workflow. Future views and APIs should use these functions so
the access rules live in one place:

- patients request appointments, see only their own, and cancel their own
  Pending or Accepted appointments (a reason is optional);
- professionals see only appointments assigned to them, and accept, reject,
  complete or cancel them (cancelling needs a reason and is only for
  Accepted appointments; Pending requests are rejected instead);
- administrators (staff accounts with the Administrator role and the
  appointments change permission) may cancel Pending or Accepted
  appointments with a reason (administrator_cancel_appointment); they also
  work through the Django admin;
- everyone else is refused.

Every function takes the user making the request (`acting_user`).

Notifications (notifications/events.py) are created inside the same
transaction as each action, only once it has succeeded; a failed action
leaves no notification behind.
Appointments someone may not see are reported as not found, so their
existence is not revealed.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction

from availability.models import AvailabilitySlot, kampala_now
from notifications import events as notify

from .models import Appointment, AppointmentStatus, CancelledBy


def _active(user):
    return bool(user and user.is_authenticated and user.is_active)


def _patient_profile(user):
    if _active(user) and user.is_patient:
        return getattr(user, 'patient_profile', None)
    return None


def _professional_profile(user):
    if _active(user) and user.is_healthcare_professional:
        return getattr(user, 'professional_profile', None)
    return None


# -- Viewing ------------------------------------------------------------------


def visible_appointments(acting_user):
    """The appointments this user may see: their own as patient or professional."""
    base = Appointment.objects.select_related(
        'patient__user', 'professional__user', 'service__category', 'slot', 'booking_payment',
    )
    if patient := _patient_profile(acting_user):
        return base.filter(patient=patient)
    if professional := _professional_profile(acting_user):
        return base.filter(professional=professional)
    return base.none()


def patient_appointments(acting_user, status=None):
    if _patient_profile(acting_user) is None:
        raise PermissionDenied('Only patients have patient appointments.')
    qs = visible_appointments(acting_user)
    return qs.filter(status=status) if status else qs


def professional_appointments(acting_user, status=None):
    """A professional's appointments, e.g. status='pending' for new requests."""
    if _professional_profile(acting_user) is None:
        raise PermissionDenied('Only healthcare professionals have appointment requests.')
    qs = visible_appointments(acting_user)
    return qs.filter(status=status) if status else qs


def get_appointment(acting_user, pk):
    """One appointment the user may see. Raises Appointment.DoesNotExist otherwise."""
    return visible_appointments(acting_user).get(pk=pk)


# -- Patient actions ---------------------------------------------------------


def request_appointment(acting_user, *, professional, slot, service,
                        address='', district='', contact_number='', notes=''):
    """
    Create a Pending appointment for the acting patient. Address, district and
    contact number default to the patient's profile and account.
    Raises PermissionDenied or ValidationError.
    """
    patient = _patient_profile(acting_user)
    if patient is None:
        raise PermissionDenied('Only signed-in patients can request appointments.')
    appointment = Appointment(
        patient=patient,
        professional=professional,
        slot=slot,
        service=service,
        address=address or patient.address,
        district=district or patient.district,
        contact_number=contact_number or acting_user.phone_number,
        notes=notes,
    )
    try:
        with transaction.atomic():
            appointment.save()
            notify.appointment_requested(appointment)
    except IntegrityError:
        # The database constraint caught a booking the checks above missed
        # (e.g. two requests at the same instant).
        raise ValidationError({'slot': 'This time slot has already been booked.'})
    return appointment


def cancel_appointment(acting_user, appointment, reason=''):
    """
    The patient cancels their own Pending or Accepted appointment. The slot is
    released (see slot_reopened()). A reason is optional for patients.
    """
    patient = _patient_profile(acting_user)
    if patient is None or appointment.patient_id != patient.pk:
        raise Appointment.DoesNotExist
    return _change_status(
        appointment, AppointmentStatus.CANCELLED,
        allowed_from=(AppointmentStatus.PENDING, AppointmentStatus.ACCEPTED),
        on_success=notify.appointment_cancelled_by_patient,
        cancelled_by=CancelledBy.PATIENT, cancellation_reason=reason,
    )


# -- Professional actions ----------------------------------------------------


def _own_professional_appointment(acting_user, appointment):
    professional = _professional_profile(acting_user)
    if professional is None or appointment.professional_id != professional.pk:
        raise Appointment.DoesNotExist


def accept_appointment(acting_user, appointment):
    """
    Appointments requested under the hospital-affiliation rule need the
    professional to be eligible now (professionals.eligibility). Earlier
    (grandfathered) appointments keep the earlier rule: current verification.
    """
    _own_professional_appointment(acting_user, appointment)
    from professionals.eligibility import PROFESSIONAL_MESSAGES, check_eligibility
    from verification.services import is_professional_verified

    if not is_professional_verified(appointment.professional):
        raise ValidationError('Your verification is not current, so you cannot accept appointments.')
    if appointment.affiliation_required:
        missing = check_eligibility(appointment.professional).missing
        if missing:
            raise ValidationError(
                f'{PROFESSIONAL_MESSAGES[missing[0]]} You cannot accept this appointment until then.'
            )
    return _change_status(appointment, AppointmentStatus.ACCEPTED,
                          allowed_from=(AppointmentStatus.PENDING,),
                          on_success=notify.appointment_accepted)


def reject_appointment(acting_user, appointment):
    """Reject a Pending request; the slot is freed for other patients."""
    _own_professional_appointment(acting_user, appointment)
    return _change_status(appointment, AppointmentStatus.REJECTED,
                          allowed_from=(AppointmentStatus.PENDING,),
                          on_success=notify.appointment_rejected)


def professional_cancel_appointment(acting_user, appointment, reason):
    """
    The professional cancels one of their own Accepted appointments, giving a
    reason. The record and reason are kept; the slot is released and becomes
    bookable again if it is still in the future and otherwise eligible.
    """
    _own_professional_appointment(acting_user, appointment)
    reason = (reason or '').strip()
    if not reason:
        raise ValidationError({'cancellation_reason': 'Give a reason for cancelling this appointment.'})
    return _change_status(
        appointment, AppointmentStatus.CANCELLED,
        allowed_from=(AppointmentStatus.ACCEPTED,),
        on_success=notify.appointment_cancelled_by_professional,
        cancelled_by=CancelledBy.PROFESSIONAL, cancellation_reason=reason,
    )


def complete_appointment(acting_user, appointment):
    _own_professional_appointment(acting_user, appointment)
    return _change_status(appointment, AppointmentStatus.COMPLETED,
                          allowed_from=(AppointmentStatus.ACCEPTED,),
                          on_success=notify.appointment_completed)


# -- Administrator actions ---------------------------------------------------

ADMIN_CANCEL_PERMISSION = 'appointments.change_appointment'


def can_administer_appointments(user):
    return bool(
        _active(user) and user.is_staff and user.is_administrator
        and user.has_perm(ADMIN_CANCEL_PERMISSION)
    )


def administrator_cancel_appointment(acting_user, appointment, reason):
    """
    An EasyDoctor administrator cancels a Pending or Accepted appointment,
    giving a reason. Same rules as every other cancellation (_change_status
    and the model): closed appointments cannot be cancelled or reopened.
    Both parties are notified, and the administrator's account is recorded in
    the admin log (LogEntry) with the reason, in the same transaction.
    """
    if not can_administer_appointments(acting_user):
        raise PermissionDenied('Only administrators can cancel appointments on behalf of EasyDoctor.')
    reason = (reason or '').strip()
    if not reason:
        raise ValidationError({'cancellation_reason': 'Give a reason for cancelling this appointment.'})

    from django.contrib.admin.models import CHANGE, LogEntry

    def on_success(current):
        notify.appointment_cancelled_by_administrator(current)
        LogEntry.objects.log_actions(
            acting_user.pk, [current], CHANGE,
            f'{ADMIN_CANCELLATION_LOG_PREFIX} Reason: {reason}',
        )

    return _change_status(
        appointment, AppointmentStatus.CANCELLED,
        allowed_from=(AppointmentStatus.PENDING, AppointmentStatus.ACCEPTED),
        on_success=on_success,
        cancelled_by=CancelledBy.ADMINISTRATOR, cancellation_reason=reason,
    )


# Start of the admin-log message written by administrator_cancel_appointment;
# used to find which administrator cancelled an appointment.
ADMIN_CANCELLATION_LOG_PREFIX = 'Cancelled by administrator.'


# -- Shared ------------------------------------------------------------------


def slot_reopened(appointment):
    """
    After a rejection or cancellation: is the appointment's slot bookable by
    other patients again? Only if it is still in the future, still marked
    available by the professional, unbooked, and the professional is still
    verified. Nothing is changed on the slot itself; it was never closed.
    """
    slot = AvailabilitySlot.objects.get(pk=appointment.slot_id)
    # New bookings need a slot that has not started yet.
    return slot.start_datetime > kampala_now() and slot.is_bookable


@transaction.atomic
def _change_status(appointment, new_status, allowed_from, on_success=None, **fields):
    # Lock and re-read the row so two simultaneous actions (e.g. the patient
    # cancels while the professional accepts) cannot both succeed.
    current = Appointment.objects.select_for_update().get(pk=appointment.pk)
    if current.status not in allowed_from:
        raise ValidationError(
            f'A {current.get_status_display()} appointment cannot be '
            f'{AppointmentStatus(new_status).label.lower()}.'
        )
    current.status = new_status
    for name, value in fields.items():
        setattr(current, name, value)
    current.save()
    if on_success:
        # Same transaction: if this fails, the status change is undone too.
        on_success(current)
    for name in ('status', 'updated_at', *fields, *(('cancelled_at',) if fields else ())):
        setattr(appointment, name, getattr(current, name))
    return appointment
