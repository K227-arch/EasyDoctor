"""
Booking payments: a patient pays a non-refundable booking fee by mobile money
(MakyPay) before their appointment request reaches the professional.

Flow:
  1. start_booking_payment() checks the booking exactly as a request would be
     checked, then sends a payment prompt to the patient's phone.
  2. The patient approves it on their phone. The waiting page calls
     refresh_payment() every few seconds, which asks MakyPay for the status.
     (MakyPay webhooks are not used: they need a public HTTPS address and
     cannot be verified yet, so the status would have to be re-checked anyway.)
  3. When MakyPay reports the payment as completed, confirm_payment() creates
     the appointment through appointments.services.request_appointment, so
     every booking rule and notification still applies.

The fee is never refunded, whatever happens to the appointment afterwards.
MakyPay has no refund API.
"""

import logging
import math
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import models, transaction
from django.utils import timezone

from appointments.models import Appointment
from appointments.services import request_appointment

from . import events, makypay
from .models import BookingPayment, PaymentStatus

logger = logging.getLogger(__name__)

# MakyPay's smallest and largest collection, in UGX.
MIN_FEE = 500
MAX_FEE = 10_000_000
# How long a started payment keeps its slot from other patients' payments.
SLOT_HOLD = timedelta(minutes=10)
# Ask MakyPay about one payment at most this often.
MIN_CHECK_INTERVAL = timedelta(seconds=3)
# MakyPay leaves an unanswered prompt "pending" indefinitely, so we stop
# waiting after this long: the payment becomes Expired, the slot is released
# and the patient can try again.
APPROVAL_TIMEOUT = timedelta(minutes=1)
# An Expired payment is still re-checked for this long, in case the patient
# approved it after we stopped waiting, but only this often.
LATE_APPROVAL_WINDOW = timedelta(hours=24)
EXPIRED_CHECK_INTERVAL = timedelta(minutes=5)


def payments_enabled():
    return settings.BOOKING_PAYMENTS_ENABLED


def booking_fee(service):
    """
    The booking fee for `service`, in whole UGX: BOOKING_FEE_PERCENT of its
    price, rounded up, and at least MakyPay's minimum. None if it has no price.
    """
    if not service.price:
        return None
    fee = math.ceil(service.price * settings.BOOKING_FEE_PERCENT / 100)
    return min(max(fee, MIN_FEE), MAX_FEE)


def _patient_profile(user):
    if user and user.is_authenticated and user.is_active and user.is_patient:
        return getattr(user, 'patient_profile', None)
    return None


def start_booking_payment(acting_user, *, professional, slot, service,
                          address, district, contact_number, notes='', accepted_fee_terms=False):
    """
    Check the booking, then send the booking-fee prompt to `contact_number`.
    `accepted_fee_terms` must be True: the patient has confirmed the fee is
    non-refundable (recorded on the payment). Returns the BookingPayment
    (Processing). Raises PermissionDenied, or ValidationError with a message
    for the patient.
    """
    patient = _patient_profile(acting_user)
    if patient is None:
        raise PermissionDenied('Only signed-in patients can book appointments.')
    if not accepted_fee_terms:
        raise ValidationError({'accept_fee': 'Please confirm that you understand the booking fee is non-refundable.'})

    fee = booking_fee(service)
    if fee is None:
        raise ValidationError({'service': 'This service has no price yet, so it cannot be booked. Please choose another service.'})
    if not contact_number.startswith('+256'):
        raise ValidationError({'contact_number': 'Mobile money payments need a Ugandan number, e.g. 0772 123 456.'})

    # The same checks a request gets (verified professional, service offered,
    # slot free and in the future, no clash for the patient), without saving.
    Appointment(
        patient=patient, professional=professional, slot=slot, service=service,
        address=address, district=district, contact_number=contact_number, notes=notes,
    ).full_clean()

    recent = timezone.now() - SLOT_HOLD
    pending = BookingPayment.objects.filter(
        slot=slot, status=PaymentStatus.PROCESSING, created_at__gte=recent,
    )
    mine = pending.filter(patient=patient).first()
    if mine:
        return mine  # already waiting for this patient to approve
    if pending.exists():
        raise ValidationError({'slot': (
            'Someone else is paying to book this time right now. '
            'Please choose another time, or try again in a few minutes.'
        )})

    payment = BookingPayment.objects.create(
        patient=patient, professional=professional, slot=slot, service=service,
        address=address, district=district, contact_number=contact_number, notes=notes,
        phone_number=contact_number, service_price=service.price,
        fee_percent=settings.BOOKING_FEE_PERCENT, amount=fee,
        fee_terms_accepted_at=timezone.now(),
    )
    try:
        data = makypay.collect(
            reference=str(payment.reference),
            phone_number=contact_number,
            amount=fee,
            description=f'EasyDoctor booking fee: {service.name}',
            callback_url=settings.MAKYPAY_WEBHOOK_URL,
        )
    except makypay.MakyPayError as error:
        payment.status = PaymentStatus.ERROR
        payment.failure_reason = (f'HTTP {error.status_code}: ' if error.status_code else '') + error.message[:230]
        payment.save(update_fields=['status', 'failure_reason', 'updated_at'])
        raise ValidationError(_start_error_message(error))

    transaction_data = data.get('transaction') or {}
    payment.provider_uuid = transaction_data.get('uuid') or ''
    payment.provider_status = transaction_data.get('status') or ''
    payment.save(update_fields=['provider_uuid', 'provider_status', 'updated_at'])
    return payment


def _start_error_message(error):
    """What to tell the patient when MakyPay refuses to start a payment (details stay in the logs)."""
    if error.is_rate_limited:
        return (
            'We sent a payment request to this number a moment ago. If it is still on your phone, '
            'please approve it there. Otherwise, wait a few minutes and try again.'
        )
    if error.status_code in (400, 422) and 'phone' in error.message.lower():
        return {'contact_number': (
            'This number cannot receive a mobile money payment request. Please check it is an '
            'MTN or Airtel number registered for mobile money.'
        )}
    if error.status_code in (401, 403):
        # Our keys or account (e.g. KYC) need attention: nothing the patient can fix.
        logger.error('MakyPay refused our account: HTTP %s %s', error.status_code, error.message)
    return 'We could not start the payment just now. Please try again in a few minutes.'


def get_patient_payment(acting_user, reference):
    """One of the acting patient's payments. Raises BookingPayment.DoesNotExist otherwise."""
    patient = _patient_profile(acting_user)
    if patient is None:
        raise BookingPayment.DoesNotExist
    return BookingPayment.objects.select_related(
        'professional__user', 'service', 'slot', 'appointment',
    ).get(reference=reference, patient=patient)


def refresh_payment(payment):
    """
    Ask MakyPay for the status of a Processing payment and act on it.
    Expired payments are re-checked too, for LATE_APPROVAL_WINDOW, in case the
    patient approved them late. Other finished payments, and payments checked
    a moment ago, are returned unchanged.
    """
    now = timezone.now()
    interval = MIN_CHECK_INTERVAL
    if payment.status == PaymentStatus.EXPIRED:
        if now - payment.created_at > LATE_APPROVAL_WINDOW:
            return payment
        interval = EXPIRED_CHECK_INTERVAL
    elif payment.is_final:
        return payment
    if payment.last_checked_at and now - payment.last_checked_at < interval:
        # Checked a moment ago, but still stop waiting once time is up.
        return _expire_if_overdue(payment, now)

    BookingPayment.objects.filter(pk=payment.pk).update(last_checked_at=now)
    payment.last_checked_at = now
    try:
        data = makypay.get_transaction(payment.reference)
    except makypay.MakyPayError as error:
        # Not found yet, or a temporary problem: keep waiting (up to the limit).
        logger.info('Payment %s: status check failed: %s', payment.reference, error.message)
        return _expire_if_overdue(payment, now)

    provider_status = ((data.get('transaction') or {}).get('status') or '').lower()
    if provider_status and provider_status != payment.provider_status:
        BookingPayment.objects.filter(pk=payment.pk).update(provider_status=provider_status[:30])
        payment.provider_status = provider_status[:30]

    if provider_status in (makypay.STATUS_COMPLETED, 'success', 'successful'):
        return confirm_payment(payment)
    if provider_status == makypay.STATUS_SANDBOX:
        # Sandbox keys: no money moves and MakyPay reports success at once.
        # Wait a few seconds first, so the waiting page behaves like a real
        # payment where the patient approves it on their phone.
        delay = timedelta(seconds=settings.MAKYPAY_SANDBOX_APPROVAL_SECONDS)
        if now - payment.created_at < delay:
            return payment
        return confirm_payment(payment)
    if provider_status in (makypay.STATUS_FAILED, makypay.STATUS_CANCELLED):
        return _close(payment, provider_status)
    return _expire_if_overdue(payment, now)


def approval_deadline(payment):
    return payment.created_at + APPROVAL_TIMEOUT


def _expire_if_overdue(payment, now):
    """Stop waiting for a Processing payment nobody approved in time."""
    if payment.status != PaymentStatus.PROCESSING or now < approval_deadline(payment):
        return payment
    updated = BookingPayment.objects.filter(pk=payment.pk, status=PaymentStatus.PROCESSING).update(
        status=PaymentStatus.EXPIRED,
        failure_reason=f'Not approved within {int(APPROVAL_TIMEOUT.total_seconds())} seconds.',
        updated_at=now,
    )
    if updated:
        payment.status = PaymentStatus.EXPIRED
    else:
        payment.refresh_from_db()
    return payment


def _close(payment, provider_status):
    status = PaymentStatus.CANCELLED if provider_status == makypay.STATUS_CANCELLED else PaymentStatus.FAILED
    updated = BookingPayment.objects.filter(
        pk=payment.pk, status__in=(PaymentStatus.PROCESSING, PaymentStatus.EXPIRED),
    ).update(status=status, updated_at=timezone.now())
    if updated:
        payment.status = status
    else:
        payment.refresh_from_db()
    return payment


def confirm_payment(payment):
    """
    Mark the payment as paid and create the appointment from its booking
    details. Safe to call more than once: the appointment is only made once.
    If the booking is no longer possible (e.g. the slot was taken), the payment
    stays paid and is flagged for an administrator in booking_error.
    """
    with transaction.atomic():
        current = BookingPayment.objects.select_for_update().get(pk=payment.pk)
        if current.status == PaymentStatus.COMPLETED:
            return current  # already confirmed by another check
        if current.status not in (PaymentStatus.PROCESSING, PaymentStatus.EXPIRED):
            return current  # an Expired payment can still be approved late
        current.status = PaymentStatus.COMPLETED
        current.paid_at = timezone.now()
        current.failure_reason = ''
        try:
            with transaction.atomic():
                current.appointment = request_appointment(
                    current.patient.user,
                    professional=current.professional,
                    slot=current.slot,
                    service=current.service,
                    address=current.address,
                    district=current.district,
                    contact_number=current.contact_number,
                    notes=current.notes,
                )
        except (ValidationError, PermissionDenied) as error:
            messages = getattr(error, 'messages', [str(error)])
            current.booking_error = ' '.join(messages)
            logger.warning('Payment %s was paid but the appointment failed: %s',
                           current.reference, current.booking_error)
        current.save()
        # Same transaction: notifications exist only if the confirmation is saved.
        if current.appointment_id:
            events.booking_fee_received(current)
        else:
            events.paid_but_not_booked(current)
    return current


def sync_open_payments():
    """
    Re-check every payment that may still change, so bookings are made even
    when the patient has closed the page: Processing payments (which also
    expire here once overdue) and recently Expired ones (late approvals).
    Run every minute (manage.py sync_booking_payments). Returns
    {status: count} for the payments it looked at.
    """
    since = timezone.now() - LATE_APPROVAL_WINDOW
    candidates = BookingPayment.objects.filter(
        models.Q(status=PaymentStatus.PROCESSING)
        | models.Q(status=PaymentStatus.EXPIRED, created_at__gte=since)
    ).order_by('created_at')
    results = {}
    for payment in candidates:
        try:
            payment = refresh_payment(payment)
        except Exception:  # one bad payment must not stop the others
            logger.exception('Payment %s: sync failed', payment.reference)
            continue
        results[payment.status] = results.get(payment.status, 0) + 1
    return results
