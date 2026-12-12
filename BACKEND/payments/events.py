"""
Booking payment events -> notifications, through notifications.events.notify,
so each person is told once per event (event keys) even if a payment is
confirmed by several checks at the same moment.
"""

from accounts.models import User
from notifications.events import notify
from notifications.models import NotificationType as Type


def _key(payment, event):
    return f'payment:{payment.pk}:{event}'


def booking_fee_received(payment):
    """Receipt for the patient once the fee is paid and the request has been sent."""
    appointment = payment.appointment
    notify(
        payment.patient.user, Type.BOOKING_FEE_RECEIVED,
        'Booking fee received',
        f'We received your non-refundable booking fee of UGX {payment.amount:,} for '
        f'{payment.service.name} with {payment.professional.user.get_full_name()}. '
        f'Your request has been sent. Payment reference: {payment.display_reference}.',
        appointment=appointment, event_key=_key(payment, 'received'),
    )


def paid_but_not_booked(payment):
    """The fee was paid but the appointment could not be made: tell the patient and the administrators."""
    notify(
        payment.patient.user, Type.PAYMENT_NEEDS_ATTENTION,
        'Payment received, booking not made',
        f'We received your booking fee of UGX {payment.amount:,}, but the appointment could not be '
        f'made: {payment.booking_error} Our team has been alerted and will contact you. '
        f'Payment reference: {payment.display_reference}.',
        event_key=_key(payment, 'unbooked'),
    )
    administrators = User.objects.filter(
        is_active=True, is_staff=True, role=User.Role.ADMINISTRATOR,
    )
    for administrator in administrators:
        notify(
            administrator, Type.PAYMENT_NEEDS_ATTENTION,
            'Paid booking needs attention',
            f'{payment.patient.user.get_full_name()} ({payment.phone_number}) paid a booking fee of '
            f'UGX {payment.amount:,} ({payment.display_reference}) but the appointment could not be made: '
            f'{payment.booking_error} Please contact the patient.',
            event_key=_key(payment, 'unbooked'),
        )
