"""
Appointment events -> notifications.

Called by the appointment service functions (appointments/services.py) inside
the same database transaction as the action, after it has been saved. If the
action fails, the transaction is rolled back and no notification remains.

Each notification has an event key; repeating or retrying an event finds the
existing notification instead of creating a second one.
"""

from datetime import timedelta

from django.db import IntegrityError, transaction

from availability.models import kampala_now

from .channels import dispatch
from .models import Notification, NotificationType as Type


def _when(appointment):
    """e.g. 'Tue 15 Dec 2026, 09:00-10:00 (Kampala time)'."""
    return (
        f'{appointment.date:%a %d %b %Y}, {appointment.start_time:%H:%M}-'
        f'{appointment.end_time:%H:%M} (Kampala time)'
    )


def _names(appointment):
    return (
        appointment.patient.user.get_full_name(),
        appointment.professional.user.get_full_name(),
        appointment.service.name,
    )


def notify(recipient, notification_type, title, message, *, appointment=None, event_key):
    """
    Create one notification, or return the existing one for the same
    recipient and event. Returns (notification, created).
    """
    existing = Notification.objects.filter(recipient=recipient, event_key=event_key).first()
    if existing:
        return existing, False
    try:
        with transaction.atomic():  # savepoint: a lost race must not break the caller's transaction
            notification = Notification.objects.create(
                recipient=recipient, notification_type=notification_type, title=title,
                message=message, appointment=appointment, event_key=event_key,
            )
    except IntegrityError:
        return Notification.objects.get(recipient=recipient, event_key=event_key), False
    dispatch(notification)
    return notification, True


def _key(appointment, event):
    return f'appointment:{appointment.pk}:{event}'


# -- Appointment events ----------------------------------------------------------


def appointment_requested(appointment):
    patient, professional, service = _names(appointment)
    notify(
        appointment.patient.user, Type.APPOINTMENT_SUBMITTED,
        'Appointment request submitted',
        f'Your request for {service} with {professional} on {_when(appointment)} has been sent. '
        f'You will be notified when they respond.',
        appointment=appointment, event_key=_key(appointment, 'submitted'),
    )
    notify(
        appointment.professional.user, Type.NEW_APPOINTMENT_REQUEST,
        'New appointment request',
        f'{patient} has requested {service} on {_when(appointment)} in {appointment.district}. '
        f'Please accept or reject the request.',
        appointment=appointment, event_key=_key(appointment, 'new_request'),
    )


def appointment_accepted(appointment):
    _, professional, service = _names(appointment)
    notify(
        appointment.patient.user, Type.APPOINTMENT_ACCEPTED,
        'Appointment accepted',
        f'{professional} has accepted your appointment for {service} on {_when(appointment)}.',
        appointment=appointment, event_key=_key(appointment, 'accepted'),
    )


def appointment_rejected(appointment):
    _, professional, service = _names(appointment)
    notify(
        appointment.patient.user, Type.APPOINTMENT_REJECTED,
        'Appointment request not accepted',
        f'{professional} could not accept your request for {service} on {_when(appointment)}. '
        f'You can book another available time or professional.',
        appointment=appointment, event_key=_key(appointment, 'rejected'),
    )


def appointment_cancelled_by_patient(appointment):
    patient, _, service = _names(appointment)
    reason = f' Reason given: {appointment.cancellation_reason}' if appointment.cancellation_reason else ''
    notify(
        appointment.professional.user, Type.CANCELLED_BY_PATIENT,
        'Appointment cancelled by patient',
        f'{patient} has cancelled their appointment for {service} on {_when(appointment)}.{reason}',
        appointment=appointment, event_key=_key(appointment, 'cancelled'),
    )


def appointment_cancelled_by_professional(appointment):
    _, professional, service = _names(appointment)
    notify(
        appointment.patient.user, Type.CANCELLED_BY_PROFESSIONAL,
        'Appointment cancelled by professional',
        f'{professional} has cancelled your appointment for {service} on {_when(appointment)}. '
        f'Reason: {appointment.cancellation_reason} You can book another available time or professional.',
        appointment=appointment, event_key=_key(appointment, 'cancelled'),
    )


def appointment_cancelled_by_administrator(appointment):
    """Both parties are told, with the administrator's reason."""
    patient, professional, service = _names(appointment)
    when = _when(appointment)
    reason = appointment.cancellation_reason
    for recipient, message in (
        (appointment.patient.user,
         f'EasyDoctor has cancelled your appointment for {service} with {professional} on {when}. '
         f'Reason: {reason} You can book another available time or professional.'),
        (appointment.professional.user,
         f'EasyDoctor has cancelled the appointment for {service} with {patient} on {when}. '
         f'Reason: {reason}'),
    ):
        notify(
            recipient, Type.CANCELLED_BY_ADMINISTRATOR, 'Appointment cancelled by EasyDoctor', message,
            # Same key as the other cancellation events: an appointment can
            # only be cancelled once, so each person is told once.
            appointment=appointment, event_key=_key(appointment, 'cancelled'),
        )


def appointment_completed(appointment):
    _, professional, service = _names(appointment)
    notify(
        appointment.patient.user, Type.APPOINTMENT_COMPLETED,
        'Visit completed',
        f'{professional} has marked your {service} visit on {appointment.date:%a %d %b %Y} as completed.',
        appointment=appointment, event_key=_key(appointment, 'completed'),
    )


# -- Reminders -------------------------------------------------------------------

DEFAULT_REMINDER_LEAD = timedelta(hours=24)


def send_appointment_reminders(lead=DEFAULT_REMINDER_LEAD, now=None):
    """
    Remind the patient and the professional of each Accepted appointment
    starting within `lead` from now. Safe to run repeatedly (e.g. hourly by a
    scheduler): each person gets one reminder per appointment per lead time.
    Returns how many notifications were created.
    """
    from appointments.models import Appointment, AppointmentStatus

    now = now or kampala_now()
    end = now + lead
    hours = int(lead.total_seconds() // 3600)
    candidates = (
        Appointment.objects
        .filter(status=AppointmentStatus.ACCEPTED, date__gte=now.date(), date__lte=end.date())
        .select_related('patient__user', 'professional__user', 'service')
    )
    created = 0
    for appointment in candidates:
        if not (now < appointment.start_datetime <= end):
            continue
        patient, professional, service = _names(appointment)
        key = _key(appointment, f'reminder:{hours}h')
        with transaction.atomic():
            for recipient, message in (
                (appointment.patient.user,
                 f'Reminder: {professional} is visiting you for {service} on {_when(appointment)}.'),
                (appointment.professional.user,
                 f'Reminder: home visit to {patient} for {service} on {_when(appointment)} '
                 f'in {appointment.district}.'),
            ):
                _, was_created = notify(
                    recipient, Type.APPOINTMENT_REMINDER, 'Upcoming appointment', message,
                    appointment=appointment, event_key=key,
                )
                created += was_created
    return created
