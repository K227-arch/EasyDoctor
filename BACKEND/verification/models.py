from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from professionals.models import ProfessionalProfile
from professionals.validators import normalize_registration_number, registration_number_validator

OFFICIAL_PORTAL_URL = 'https://www.ehealthlicense.go.ug/'
REVIEW_PERMISSION = 'verification.review_professionalverification'


class VerificationStatus(models.TextChoices):
    PENDING = 'pending', 'Pending'
    UNDER_REVIEW = 'under_review', 'Under Review'
    VERIFIED = 'verified', 'Verified'
    REJECTED = 'rejected', 'Rejected'
    EXPIRED = 'expired', 'Expired'


# Statuses meaning "not decided yet".
OPEN_STATUSES = (VerificationStatus.PENDING, VerificationStatus.UNDER_REVIEW)
# Statuses an administrator records after checking the source.
DECISION_STATUSES = (
    VerificationStatus.UNDER_REVIEW, VerificationStatus.VERIFIED, VerificationStatus.REJECTED,
)
# Decided records are history: they are never edited, except that a
# Verified record may later be marked Expired.
FINAL_STATUSES = (
    VerificationStatus.VERIFIED, VerificationStatus.REJECTED, VerificationStatus.EXPIRED,
)
ALLOWED_TRANSITIONS = {
    VerificationStatus.PENDING: {
        VerificationStatus.PENDING, VerificationStatus.UNDER_REVIEW,
        VerificationStatus.VERIFIED, VerificationStatus.REJECTED,
    },
    VerificationStatus.UNDER_REVIEW: {
        VerificationStatus.UNDER_REVIEW, VerificationStatus.VERIFIED, VerificationStatus.REJECTED,
    },
    VerificationStatus.VERIFIED: {VerificationStatus.VERIFIED, VerificationStatus.EXPIRED},
    VerificationStatus.REJECTED: {VerificationStatus.REJECTED},
    VerificationStatus.EXPIRED: {VerificationStatus.EXPIRED},
}


class ProfessionalVerificationQuerySet(models.QuerySet):
    def open(self):
        return self.filter(status__in=OPEN_STATUSES)

    def current(self, on_date=None):
        """
        Verifications that count *now*: Verified, licence not expired, and for
        the registration number and council the professional has today.
        """
        on_date = on_date or timezone.localdate()
        return self.filter(
            status=VerificationStatus.VERIFIED,
            registration_number=F('professional__registration_number'),
            professional_council=F('professional__professional_council'),
        ).filter(Q(licence_expiry_date__isnull=True) | Q(licence_expiry_date__gte=on_date))

    def expired_but_marked_verified(self, on_date=None):
        on_date = on_date or timezone.localdate()
        return self.filter(status=VerificationStatus.VERIFIED, licence_expiry_date__lt=on_date)


class ProfessionalVerification(models.Model):
    """
    One check of one professional's registration. Each decision is kept as
    its own record; a new check means a new record, so history is preserved.

    Checks are done manually by an administrator on the official portal.
    There is no automatic integration with the portal.
    """

    class Method(models.TextChoices):
        MANUAL_PORTAL_CHECK = 'manual_portal_check', 'Manual check on the Uganda eHealth Professionals Portal'
        OTHER = 'other', 'Other'

    # Professional information. Registration number and council are a copy
    # of what was checked, so the record stays accurate if the profile
    # changes later, or is deleted (the link is then cleared, not the record).
    professional = models.ForeignKey(
        ProfessionalProfile,
        on_delete=models.SET_NULL,
        null=True,
        related_name='verification_records',
    )
    registration_number = models.CharField(
        max_length=50,
        blank=True,
        validators=[registration_number_validator],
        help_text="Leave empty to copy it from the professional's profile.",
    )
    professional_council = models.CharField(
        max_length=20,
        choices=ProfessionalProfile.ProfessionalCouncil.choices,
        blank=True,
        help_text="Leave empty to copy it from the professional's profile.",
    )

    # Verification information
    status = models.CharField(
        max_length=20,
        choices=VerificationStatus.choices,
        default=VerificationStatus.PENDING,
        db_index=True,
    )
    verification_method = models.CharField(
        max_length=30, choices=Method.choices, default=Method.MANUAL_PORTAL_CHECK,
    )
    source_reference = models.CharField(
        max_length=255,
        blank=True,
        help_text=f'What was checked, e.g. "{OFFICIAL_PORTAL_URL} - search by registration number".',
    )
    verification_notes = models.TextField(
        blank=True,
        help_text='Explain the outcome. Required when rejecting.',
    )
    checked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,  # keep the record if the admin account is removed
        null=True,
        blank=True,
        related_name='verifications_checked',
        limit_choices_to={'is_staff': True},
    )
    checked_at = models.DateTimeField(null=True, blank=True)
    licence_expiry_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField('created at', auto_now_add=True)
    updated_at = models.DateTimeField('updated at', auto_now=True)

    objects = ProfessionalVerificationQuerySet.as_manager()

    class Meta:
        verbose_name = 'professional verification'
        verbose_name_plural = 'professional verifications'
        ordering = ['-created_at']
        permissions = [
            ('review_professionalverification', 'Can record professional verification decisions'),
        ]
        constraints = [
            # At most one undecided check per professional for the same details.
            models.UniqueConstraint(
                fields=['professional', 'registration_number', 'professional_council'],
                condition=Q(status__in=OPEN_STATUSES),
                name='verification_one_open_check_per_registration',
                violation_error_message=(
                    'This professional already has a pending or under-review verification '
                    'for this registration number and council.'
                ),
            ),
            models.CheckConstraint(
                condition=Q(status__in=VerificationStatus.values),
                name='verification_status_valid',
            ),
            # A decision must say who made it and when.
            models.CheckConstraint(
                condition=Q(status__in=[VerificationStatus.PENDING, VerificationStatus.EXPIRED])
                | Q(checked_by__isnull=False, checked_at__isnull=False),
                name='verification_decision_has_checker',
            ),
        ]
        indexes = [
            models.Index(fields=['registration_number'], name='verification_reg_no_idx'),
        ]

    def __str__(self):
        return f'{self.registration_number} ({self.get_status_display()})'

    # -- Status helpers -------------------------------------------------

    def _get_professional(self):
        """The linked profile, or None if unset or missing."""
        if not self.professional_id:
            return None
        try:
            return self.professional
        except ProfessionalProfile.DoesNotExist:
            return None

    @property
    def matches_current_profile(self):
        professional = self._get_professional()
        return bool(
            professional
            and self.registration_number == professional.registration_number
            and self.professional_council == professional.professional_council
        )

    @property
    def is_licence_expired(self):
        return bool(self.licence_expiry_date and self.licence_expiry_date < timezone.localdate())

    @property
    def is_current(self):
        """True only for a Verified, unexpired check of the profile's current details."""
        return (
            self.status == VerificationStatus.VERIFIED
            and not self.is_licence_expired
            and self.matches_current_profile
        )

    # -- Validation -----------------------------------------------------

    def clean_fields(self, exclude=None):
        professional = self._get_professional()
        if professional:
            if not self.registration_number:
                self.registration_number = professional.registration_number
            if not self.professional_council:
                self.professional_council = professional.professional_council
        self.registration_number = normalize_registration_number(self.registration_number or '')
        self.source_reference = (self.source_reference or '').strip()
        self.verification_notes = (self.verification_notes or '').strip()
        super().clean_fields(exclude=exclude)

    def clean(self):
        super().clean()
        errors = {}
        previous = (
            type(self).objects.filter(pk=self.pk).first() if self.pk else None
        )

        if previous is None:
            if not self.professional_id:
                errors['professional'] = 'Choose the professional being verified.'
            if self.status == VerificationStatus.EXPIRED:
                errors['status'] = 'A new verification cannot start as Expired.'
        else:
            errors.update(self._history_errors(previous))

        if not self.registration_number:
            errors['registration_number'] = 'Registration number is required.'
        if not self.professional_council:
            errors['professional_council'] = 'Professional council is required.'

        if self.status in DECISION_STATUSES:
            errors.update(self._decision_errors())

        if errors:
            raise ValidationError(errors)

    def _history_errors(self, previous):
        errors = {}
        if self.status not in ALLOWED_TRANSITIONS[previous.status]:
            errors['status'] = (
                f'A {previous.get_status_display()} verification cannot be changed to '
                f'{self.get_status_display()}. Create a new verification record instead.'
            )
        for field in ('registration_number', 'professional_council'):
            if getattr(self, field) != getattr(previous, field):
                errors[field] = 'Details being verified cannot change. Create a new verification record.'
        if previous.professional_id and self.professional_id != previous.professional_id:
            errors['professional'] = 'The professional of a verification record cannot change.'
        if previous.status in FINAL_STATUSES:
            # Only Verified -> Expired is allowed; nothing else may be edited.
            locked = ('verification_method', 'source_reference', 'verification_notes',
                      'checked_by_id', 'checked_at', 'licence_expiry_date')
            if any(getattr(self, f) != getattr(previous, f) for f in locked):
                errors['status'] = (
                    'This decision is part of the verification history and cannot be edited. '
                    'Create a new verification record instead.'
                )
        return errors

    def _decision_errors(self):
        errors = {}
        checker = self.checked_by
        if checker is None or self.checked_at is None:
            errors['checked_by'] = 'A decision must record who checked it and when.'
        elif not (checker.is_active and checker.is_staff and checker.has_perm(REVIEW_PERMISSION)):
            errors['checked_by'] = 'Only authorised administrators can record verification decisions.'
        elif self._get_professional() and checker.pk == self.professional.user_id:
            errors['checked_by'] = 'Professionals cannot verify themselves.'
        if self.checked_at and self.checked_at > timezone.now():
            errors['checked_at'] = 'Check time cannot be in the future.'

        if self.status in (VerificationStatus.VERIFIED, VerificationStatus.REJECTED):
            if not self.source_reference:
                errors['source_reference'] = 'Record the source you checked.'
        if self.status == VerificationStatus.REJECTED and not self.verification_notes:
            errors['verification_notes'] = 'Explain why the verification was rejected.'
        if self.status == VerificationStatus.VERIFIED:
            if not self.matches_current_profile:
                errors['registration_number'] = (
                    "These details no longer match the professional's profile; "
                    'verify the current details in a new record.'
                )
            if self.is_licence_expired:
                errors['licence_expiry_date'] = 'The licence has already expired; it cannot be verified.'
        return errors

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Verification records are history and cannot be deleted.')

    # -- Workflow -------------------------------------------------------

    def record_decision(self, *, status, checked_by, source_reference='', notes='',
                        licence_expiry_date=None,
                        method=Method.MANUAL_PORTAL_CHECK):
        """Record an administrator's result (Under Review, Verified or Rejected)."""
        if status not in DECISION_STATUSES:
            raise ValidationError({'status': 'Choose Under Review, Verified or Rejected.'})
        snapshot = {f: getattr(self, f) for f in (
            'status', 'checked_by', 'checked_at', 'source_reference',
            'verification_notes', 'licence_expiry_date', 'verification_method',
        )}
        self.status = status
        self.checked_by = checked_by
        self.checked_at = timezone.now()
        self.verification_method = method
        if source_reference:
            self.source_reference = source_reference
        if notes:
            self.verification_notes = notes
        if licence_expiry_date is not None:
            self.licence_expiry_date = licence_expiry_date
        try:
            self.save()
        except ValidationError:
            for field, value in snapshot.items():
                setattr(self, field, value)
            raise
        return self

    def mark_expired(self):
        self.status = VerificationStatus.EXPIRED
        self.save()
        return self
