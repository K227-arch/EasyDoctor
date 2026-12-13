from datetime import datetime

from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone

from accounts.models import User, phone_number_validator
from availability.models import KAMPALA, AvailabilitySlot, kampala_now
from patients.models import PatientProfile
from professionals.models import ProfessionalProfile
from services.models import HomeCareService, ProfessionalService


class AppointmentStatus(models.TextChoices):
    PENDING = 'pending', 'Pending'
    ACCEPTED = 'accepted', 'Accepted'
    REJECTED = 'rejected', 'Rejected'
    CANCELLED = 'cancelled', 'Cancelled'
    COMPLETED = 'completed', 'Completed'


# Appointments still open (waiting for, or going ahead with, the visit).
ACTIVE_STATUSES = (AppointmentStatus.PENDING, AppointmentStatus.ACCEPTED)
# Appointments that hold their slot: open ones and completed visits.
# Rejected or cancelled ones release it.
SLOT_HOLDING_STATUSES = ACTIVE_STATUSES + (AppointmentStatus.COMPLETED,)

ALLOWED_TRANSITIONS = {
    AppointmentStatus.PENDING: {
        AppointmentStatus.PENDING, AppointmentStatus.ACCEPTED,
        AppointmentStatus.REJECTED, AppointmentStatus.CANCELLED,
    },
    AppointmentStatus.ACCEPTED: {
        AppointmentStatus.ACCEPTED, AppointmentStatus.COMPLETED, AppointmentStatus.CANCELLED,
    },
    AppointmentStatus.REJECTED: {AppointmentStatus.REJECTED},
    AppointmentStatus.CANCELLED: {AppointmentStatus.CANCELLED},
    AppointmentStatus.COMPLETED: {AppointmentStatus.COMPLETED},
}

class CancelledBy(models.TextChoices):
    PATIENT = 'patient', 'Patient'
    PROFESSIONAL = 'professional', 'Healthcare professional'
    ADMINISTRATOR = 'administrator', 'Administrator'


# Who must give a reason when cancelling (patients may, but need not).
REASON_REQUIRED_FROM = (CancelledBy.PROFESSIONAL, CancelledBy.ADMINISTRATOR)

_CANCELLATION_FIELDS = ('cancelled_by', 'cancellation_reason', 'cancelled_at')

# Fixed once the appointment exists: who, what and when.
_IMMUTABLE_FIELDS = ('patient_id', 'professional_id', 'service_id', 'slot_id',
                     'date', 'start_time', 'end_time', 'affiliation_required')


class AppointmentQuerySet(models.QuerySet):
    def active(self):
        return self.filter(status__in=ACTIVE_STATUSES)

    def holding_slot(self):
        return self.filter(status__in=SLOT_HOLDING_STATUSES)

    def for_patient_user(self, user):
        return self.filter(patient__user=user)

    def for_professional_user(self, user):
        return self.filter(professional__user=user)


class Appointment(models.Model):
    """
    A patient's request for a home visit in one of a professional's
    availability slots. The whole slot is booked: while the appointment is
    Pending, Accepted or Completed no one else can book that slot; once it is Rejected
    or Cancelled the slot is free again. Slots are never deleted or edited
    by booking; "booked" is worked out from the appointments themselves.
    """

    Status = AppointmentStatus

    patient = models.ForeignKey(
        PatientProfile,
        on_delete=models.PROTECT,  # appointments are history
        related_name='appointments',
    )
    professional = models.ForeignKey(
        ProfessionalProfile,
        on_delete=models.PROTECT,
        related_name='appointments',
    )
    service = models.ForeignKey(
        HomeCareService,
        on_delete=models.PROTECT,
        related_name='appointments',
    )
    slot = models.ForeignKey(
        AvailabilitySlot,
        on_delete=models.PROTECT,  # a slot with appointments cannot be deleted
        related_name='appointments',
    )

    # Copied from the slot when booked, so the record keeps the agreed time
    # even if the slot is edited after the appointment ends or is cancelled.
    date = models.DateField('appointment date', help_text='Kampala date.')
    start_time = models.TimeField(help_text='Kampala time.')
    end_time = models.TimeField(help_text='Kampala time.')

    # Where and how to reach the patient for this visit.
    address = models.CharField('home visit address', max_length=255)
    district = models.CharField(max_length=100, db_index=True)
    contact_number = models.CharField(
        'patient contact number',
        max_length=16,
        validators=[phone_number_validator],
        help_text='International format, e.g. +256712345678.',
    )
    notes = models.TextField(
        'notes from the patient',
        max_length=1000,
        blank=True,
        validators=[MaxLengthValidator(1000)],
    )

    status = models.CharField(
        max_length=20,
        choices=AppointmentStatus.choices,
        default=AppointmentStatus.PENDING,
        db_index=True,
    )

    # Cancellation record, kept for history and auditing. Filled in only when
    # the appointment is cancelled, and never changed afterwards.
    cancelled_by = models.CharField(max_length=20, choices=CancelledBy.choices, blank=True)
    cancellation_reason = models.TextField(
        max_length=1000,
        blank=True,
        validators=[MaxLengthValidator(1000)],
        help_text='Required when a professional or administrator cancels.',
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)

    # Grandfathering: appointments requested before hospital affiliation
    # became a booking requirement are False and keep the earlier acceptance
    # rule (current verification only). Every new request is True.
    affiliation_required = models.BooleanField(
        default=True,
        editable=False,
        help_text=(
            'Whether this appointment was requested under the hospital-affiliation '
            'eligibility rule. Earlier appointments keep the earlier rules.'
        ),
    )

    created_at = models.DateTimeField('created at', auto_now_add=True)
    updated_at = models.DateTimeField('updated at', auto_now=True)

    objects = AppointmentQuerySet.as_manager()

    class Meta:
        verbose_name = 'appointment'
        verbose_name_plural = 'appointments'
        ordering = ['-date', '-start_time']
        constraints = [
            # The database guarantee against double booking: one Pending,
            # Accepted or Completed appointment per slot.
            models.UniqueConstraint(
                fields=['slot'],
                condition=Q(status__in=SLOT_HOLDING_STATUSES),
                name='appointments_one_active_per_slot',
                violation_error_message='This time slot has already been booked.',
            ),
            models.CheckConstraint(
                condition=Q(status__in=AppointmentStatus.values),
                name='appointments_status_valid',
            ),
            models.CheckConstraint(
                condition=Q(end_time__gt=models.F('start_time')),
                name='appointments_end_after_start',
            ),
            # Cancelled appointments record who cancelled and when; others don't.
            models.CheckConstraint(
                condition=(
                    Q(status=AppointmentStatus.CANCELLED,
                      cancelled_by__in=CancelledBy.values, cancelled_at__isnull=False)
                    | (~Q(status=AppointmentStatus.CANCELLED)
                       & Q(cancelled_by='', cancellation_reason='', cancelled_at__isnull=True))
                ),
                name='appointments_cancellation_recorded',
            ),
            models.CheckConstraint(
                condition=~Q(cancelled_by__in=REASON_REQUIRED_FROM) | ~Q(cancellation_reason=''),
                name='appointments_cancellation_reason_given',
            ),
        ]
        indexes = [
            models.Index(fields=['professional', 'status'], name='appt_pro_status_idx'),
            models.Index(fields=['patient', 'status'], name='appt_patient_status_idx'),
        ]

    def __str__(self):
        return (
            f'{self.service} for {self.patient.user} with {self.professional.user} '
            f'on {self.date:%Y-%m-%d} {self.start_time:%H:%M} ({self.get_status_display()})'
        )

    # -- Helpers ----------------------------------------------------------

    @property
    def start_datetime(self):
        return datetime.combine(self.date, self.start_time, tzinfo=KAMPALA)

    @property
    def end_datetime(self):
        return datetime.combine(self.date, self.end_time, tzinfo=KAMPALA)

    @property
    def is_active(self):
        return self.status in ACTIVE_STATUSES

    # -- Validation -------------------------------------------------------

    def clean_fields(self, exclude=None):
        if not self.pk and self.slot_id:
            # The appointment time is the slot's time.
            slot = AvailabilitySlot.objects.filter(pk=self.slot_id).first()
            if slot:
                self.date, self.start_time, self.end_time = slot.date, slot.start_time, slot.end_time
        self.address = ' '.join((self.address or '').split())
        self.district = ' '.join((self.district or '').split())
        self.contact_number = (self.contact_number or '').replace(' ', '')
        self.notes = (self.notes or '').strip()
        self.cancellation_reason = (self.cancellation_reason or '').strip()
        if self.status == AppointmentStatus.CANCELLED and self.cancelled_at is None:
            self.cancelled_at = timezone.now()
        super().clean_fields(exclude=exclude)

    def clean(self):
        super().clean()
        previous = type(self).objects.filter(pk=self.pk).first() if self.pk else None
        if previous is None:
            errors = self._booking_errors()
        else:
            errors = self._change_errors(previous)
        if errors:
            raise ValidationError(errors)

    def _booking_errors(self):
        """Rules for a new request."""
        if not (self.patient_id and self.professional_id and self.service_id and self.slot_id):
            return {}  # missing fields are reported by field validation
        from professionals.eligibility import PATIENT_MESSAGES, check_eligibility

        errors = {}
        if self.status != AppointmentStatus.PENDING:
            errors['status'] = 'A new appointment starts as Pending.'
        if not self.affiliation_required:
            errors['affiliation_required'] = 'New appointments follow the hospital-affiliation rule.'
        if any(getattr(self, f) for f in _CANCELLATION_FIELDS):
            errors['cancellation_reason'] = 'A new appointment has no cancellation details.'

        patient_user = User.objects.filter(patient_profile__pk=self.patient_id).first()
        if not (patient_user and patient_user.is_active and patient_user.is_patient):
            errors['patient'] = 'Only active patients can book appointments.'

        # The one shared rule for new bookings. The service check below
        # reports a missing service more precisely, so it is not repeated here.
        missing = [m for m in check_eligibility(self.professional).missing if m != 'has_service']
        if missing:
            errors['professional'] = PATIENT_MESSAGES[missing[0]]

        offered = ProfessionalService.objects.active().filter(
            professional_id=self.professional_id, service_id=self.service_id,
        ).exists()
        if not offered:
            errors['service'] = 'This professional does not offer this service.'

        slot = self.slot
        if slot.professional_id != self.professional_id:
            errors['slot'] = 'This time slot belongs to another professional.'
        elif not slot.is_available:
            errors['slot'] = 'This time slot is not available.'
        elif slot.start_datetime <= kampala_now():
            errors['slot'] = 'This time slot has already started or passed.'
        elif slot.appointments.filter(status__in=SLOT_HOLDING_STATUSES).exists():
            errors['slot'] = 'This time slot has already been booked.'
        elif self._patient_clashes().exists():
            errors['slot'] = 'You already have an appointment at this time.'
        return errors

    def _patient_clashes(self):
        return (
            type(self).objects.holding_slot()
            .filter(patient_id=self.patient_id, date=self.date,
                    start_time__lt=self.end_time, end_time__gt=self.start_time)
            .exclude(pk=self.pk)
        )

    def _change_errors(self, previous):
        errors = {}
        for field in _IMMUTABLE_FIELDS:
            if getattr(self, field) != getattr(previous, field):
                errors[field.removesuffix('_id')] = (
                    'This cannot be changed after booking. Cancel and book again instead.'
                )
        if self.status not in ALLOWED_TRANSITIONS[previous.status]:
            errors['status'] = (
                f'A {previous.get_status_display()} appointment cannot be changed to '
                f'{self.get_status_display()}.'
            )
        elif self.status != previous.status:
            now = kampala_now()
            if self.status == AppointmentStatus.ACCEPTED and self.start_datetime <= now:
                errors['status'] = 'This appointment time has passed; it can no longer be accepted.'
            if self.status == AppointmentStatus.COMPLETED and self.start_datetime > now:
                errors['status'] = 'An appointment can only be completed once its visit time has started.'
        if previous.status not in ACTIVE_STATUSES:
            details = ('address', 'district', 'contact_number', 'notes') + _CANCELLATION_FIELDS
            if any(getattr(self, f) != getattr(previous, f) for f in details):
                errors['status'] = 'A closed appointment cannot be edited.'
        elif self.status == AppointmentStatus.CANCELLED:
            errors.update(self._cancellation_errors())
        elif any(getattr(self, f) for f in _CANCELLATION_FIELDS):
            errors['cancellation_reason'] = 'Only a cancelled appointment has cancellation details.'
        return errors

    def _cancellation_errors(self):
        errors = {}
        if not self.cancelled_by:
            errors['cancelled_by'] = 'Record who cancelled the appointment.'
        elif self.cancelled_by in REASON_REQUIRED_FROM and not self.cancellation_reason:
            errors['cancellation_reason'] = 'Give a reason for cancelling this appointment.'
        return errors

    def save(self, *args, **kwargs):
        with transaction.atomic():
            if not self.pk and self.slot_id:
                # Lock the slot (and the patient) so two requests for the same
                # slot, or two overlapping requests by one patient, are checked
                # one after the other instead of both passing.
                list(AvailabilitySlot.objects.select_for_update().filter(pk=self.slot_id))
                list(PatientProfile.objects.select_for_update().filter(pk=self.patient_id))
            self.full_clean()
            super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Appointments are kept as history; cancel them instead of deleting.')
