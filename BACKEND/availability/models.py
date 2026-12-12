from datetime import datetime
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import F, Q
from django.utils import timezone

from professionals.models import ProfessionalProfile

# Slot dates and times are local Kampala wall-clock times (EAT, UTC+3, no
# daylight saving). They are stored as plain date and time values and always
# interpreted in this zone, whatever the server's own timezone is.
KAMPALA = ZoneInfo('Africa/Kampala')


def kampala_now():
    return timezone.now().astimezone(KAMPALA)


class AvailabilitySlotQuerySet(models.QuerySet):
    def upcoming(self, now=None):
        """Slots that have not ended yet (Kampala time)."""
        now = now or kampala_now()
        return self.filter(
            Q(date__gt=now.date()) | Q(date=now.date(), end_time__gt=now.time())
        )

    def past(self, now=None):
        now = now or kampala_now()
        return self.exclude(pk__in=self.upcoming(now).values('pk'))

    def booked(self):
        """Slots held by a Pending, Accepted or Completed appointment."""
        from appointments.models import SLOT_HOLDING_STATUSES

        return self.filter(appointments__status__in=SLOT_HOLDING_STATUSES).distinct()

    def open(self, now=None):
        """Upcoming slots the professional has marked as available and nobody has booked."""
        return (
            self.upcoming(now)
            .filter(is_available=True)
            .exclude(pk__in=AvailabilitySlot.objects.booked().values('pk'))
        )

    def bookable(self, now=None):
        """
        What patients may see: open slots of professionals who are eligible
        for new bookings (professionals.eligibility). Slots of ineligible
        professionals are kept, just not shown; they become visible again once
        the professional is eligible.
        """
        # Imported here to keep the eligibility rule in one place.
        from professionals.eligibility import eligible_professionals

        return self.open(now).filter(professional__in=eligible_professionals())


class AvailabilitySlot(models.Model):
    """
    A period on one date when a professional can make home visits.

    Being available says nothing about verification: patients only see the
    slots of currently verified professionals (see AvailabilitySlotQuerySet.bookable).
    """

    professional = models.ForeignKey(
        ProfessionalProfile,
        on_delete=models.CASCADE,
        related_name='availability_slots',
    )
    date = models.DateField(help_text='Kampala date.')
    start_time = models.TimeField(help_text='Kampala time.')
    end_time = models.TimeField(help_text='Kampala time; must be later than the start time.')
    is_available = models.BooleanField(
        'available',
        default=True,
        help_text='Untick to keep the slot but stop offering it to patients.',
    )
    created_at = models.DateTimeField('created at', auto_now_add=True)
    updated_at = models.DateTimeField('updated at', auto_now=True)

    objects = AvailabilitySlotQuerySet.as_manager()

    class Meta:
        verbose_name = 'availability slot'
        verbose_name_plural = 'availability slots'
        ordering = ['date', 'start_time', 'professional__user__email']
        constraints = [
            models.CheckConstraint(
                condition=Q(end_time__gt=F('start_time')),
                name='availability_end_after_start',
                violation_error_message='The end time must be later than the start time.',
            ),
        ]
        indexes = [
            models.Index(fields=['professional', 'date'], name='availability_pro_date_idx'),
            models.Index(fields=['date', 'is_available'], name='availability_date_open_idx'),
        ]

    def __str__(self):
        return (
            f'{self.professional.user} - {self.date:%Y-%m-%d} '
            f'{self.start_time:%H:%M}-{self.end_time:%H:%M}'
        )

    # -- Helpers ----------------------------------------------------------

    @property
    def start_datetime(self):
        return datetime.combine(self.date, self.start_time, tzinfo=KAMPALA)

    @property
    def end_datetime(self):
        return datetime.combine(self.date, self.end_time, tzinfo=KAMPALA)

    @property
    def has_ended(self):
        return self.end_datetime <= kampala_now()

    @property
    def is_booked(self):
        """True while a Pending, Accepted or Completed appointment holds this slot."""
        if not self.pk:
            return False
        return type(self).objects.booked().filter(pk=self.pk).exists()

    @property
    def is_bookable(self):
        """Mirrors AvailabilitySlotQuerySet.bookable for one slot."""
        from professionals.eligibility import is_professional_eligible

        return (
            self.is_available
            and not self.has_ended
            and not self.is_booked
            and is_professional_eligible(self.professional)
        )

    def overlapping_slots(self):
        """Other slots of the same professional on the same date that overlap this one."""
        return (
            type(self).objects
            .filter(
                professional_id=self.professional_id,
                date=self.date,
                start_time__lt=self.end_time,
                end_time__gt=self.start_time,
            )
            .exclude(pk=self.pk)
        )

    # -- Validation -------------------------------------------------------

    def clean(self):
        super().clean()
        errors = {}
        previous = type(self).objects.filter(pk=self.pk).first() if self.pk else None

        if previous and self.professional_id != previous.professional_id:
            errors['professional'] = 'A slot cannot be moved to another professional.'

        if self.date and self.start_time and self.end_time:
            if self.end_time <= self.start_time:
                errors['end_time'] = 'The end time must be later than the start time.'

            # Past dates and times are only refused when they are being set;
            # an old slot can still be marked unavailable or removed.
            times_changed = previous is None or (
                (self.date, self.start_time, self.end_time)
                != (previous.date, previous.start_time, previous.end_time)
            )
            if times_changed and previous is not None and self.is_booked:
                errors['start_time'] = (
                    'This slot has been booked; its time cannot be changed.'
                )
            if times_changed and not errors:
                now = kampala_now()
                if self.date < now.date():
                    errors['date'] = 'Availability cannot be set for a date in the past.'
                elif self.date == now.date() and self.end_time <= now.time():
                    errors['end_time'] = 'This time has already passed today.'

            if not errors and self.professional_id and self.overlapping_slots().exists():
                clash = self.overlapping_slots().order_by('start_time').first()
                errors['start_time'] = (
                    f'This overlaps another slot on this date '
                    f'({clash.start_time:%H:%M}-{clash.end_time:%H:%M}).'
                )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        # Lock the professional's profile row so two slots saved at the same
        # moment cannot both pass the overlap check.
        with transaction.atomic():
            if self.professional_id:
                list(ProfessionalProfile.objects.select_for_update().filter(pk=self.professional_id))
            self.full_clean()
            super().save(*args, **kwargs)
