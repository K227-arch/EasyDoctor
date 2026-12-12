import uuid

from django.core.validators import MaxLengthValidator
from django.db import models

from accounts.models import phone_number_validator
from appointments.models import Appointment
from availability.models import AvailabilitySlot
from patients.models import PatientProfile
from professionals.models import ProfessionalProfile
from services.models import HomeCareService


class PaymentStatus(models.TextChoices):
    PROCESSING = 'processing', 'Waiting for the patient to approve'
    COMPLETED = 'completed', 'Paid'
    FAILED = 'failed', 'Failed'
    CANCELLED = 'cancelled', 'Cancelled by the patient'
    EXPIRED = 'expired', 'Not approved in time'
    ERROR = 'error', 'Could not be started'


# Payments that have finished, one way or another. An Expired payment is
# still re-checked for a while, in case the patient approved it late
# (see payments.services.refresh_payment).
FINAL_STATUSES = (
    PaymentStatus.COMPLETED, PaymentStatus.FAILED, PaymentStatus.CANCELLED,
    PaymentStatus.EXPIRED, PaymentStatus.ERROR,
)


class BookingPayment(models.Model):
    """
    A non-refundable booking fee, paid by mobile money through MakyPay,
    that confirms an appointment request.

    The booking details are kept here while the patient approves the payment
    on their phone. Once MakyPay reports the payment as completed, the
    appointment is created from them (payments.services.confirm_payment) and
    linked. Payments are history and are never deleted.
    """

    Status = PaymentStatus

    # Our reference for MakyPay: a UUID v4, unique per payment.
    reference = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    # The booking this payment is for.
    patient = models.ForeignKey(PatientProfile, on_delete=models.PROTECT, related_name='booking_payments')
    professional = models.ForeignKey(ProfessionalProfile, on_delete=models.PROTECT, related_name='booking_payments')
    service = models.ForeignKey(HomeCareService, on_delete=models.PROTECT, related_name='booking_payments')
    slot = models.ForeignKey(AvailabilitySlot, on_delete=models.PROTECT, related_name='booking_payments')
    address = models.CharField('home visit address', max_length=255)
    district = models.CharField(max_length=100)
    contact_number = models.CharField(max_length=16, validators=[phone_number_validator])
    notes = models.TextField(max_length=1000, blank=True, validators=[MaxLengthValidator(1000)])

    # The fee. Price and percentage are copied so the record stays accurate
    # if the service's price or the fee percentage changes later.
    phone_number = models.CharField(
        'paying number', max_length=16, validators=[phone_number_validator],
        help_text='The mobile money number the payment prompt was sent to.',
    )
    service_price = models.PositiveIntegerField('service price (UGX)')
    fee_percent = models.PositiveSmallIntegerField('fee percentage')
    amount = models.PositiveIntegerField('booking fee (UGX)')
    fee_terms_accepted_at = models.DateTimeField(
        'non-refundable terms accepted at', null=True, blank=True,
        help_text='When the patient ticked "I understand that the booking fee is non-refundable".',
    )

    # Progress, as reported by MakyPay.
    status = models.CharField(
        max_length=20, choices=PaymentStatus.choices, default=PaymentStatus.PROCESSING, db_index=True,
    )
    provider_uuid = models.CharField('MakyPay transaction id', max_length=64, blank=True)
    provider_status = models.CharField('last MakyPay status', max_length=30, blank=True)
    failure_reason = models.CharField(max_length=255, blank=True)
    paid_at = models.DateTimeField('paid at', null=True, blank=True)
    last_checked_at = models.DateTimeField('last checked with MakyPay', null=True, blank=True)

    # Filled in once the appointment has been created from a completed payment.
    appointment = models.OneToOneField(
        Appointment, on_delete=models.PROTECT, null=True, blank=True, related_name='booking_payment',
    )
    # Set if the payment completed but the appointment could not be made
    # (e.g. someone else booked the slot first). Needs an administrator.
    booking_error = models.TextField(blank=True)

    created_at = models.DateTimeField('created at', auto_now_add=True)
    updated_at = models.DateTimeField('updated at', auto_now=True)

    class Meta:
        verbose_name = 'booking payment'
        verbose_name_plural = 'booking payments'
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=PaymentStatus.values),
                name='payments_status_valid',
            ),
            models.CheckConstraint(
                condition=models.Q(appointment__isnull=True) | models.Q(status=PaymentStatus.COMPLETED),
                name='payments_appointment_only_when_paid',
            ),
        ]

    def __str__(self):
        return f'UGX {self.amount:,} booking fee ({self.get_status_display()})'

    @property
    def display_reference(self):
        """Short reference for patients and support, e.g. 'EDP-3F2A9C1B'."""
        return f'EDP-{self.reference.hex[:8].upper()}'

    @property
    def is_test(self):
        """Made with MakyPay sandbox keys: no money moved."""
        return self.provider_status == 'sandbox'

    @property
    def is_final(self):
        return self.status in FINAL_STATUSES

    @property
    def needs_attention(self):
        """Paid, but no appointment could be made from it."""
        return self.status == PaymentStatus.COMPLETED and self.appointment_id is None

    def delete(self, *args, **kwargs):
        from django.core.exceptions import ValidationError

        raise ValidationError('Payments are kept as history and cannot be deleted.')
