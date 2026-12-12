from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator, MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from accounts.models import phone_number_validator
from professionals.models import ProfessionalProfile
from professionals.validators import normalize_registration_number, registration_number_validator

from .validators import (
    image_extension_validator,
    logo_upload_to,
    validate_image_content,
    validate_logo_size,
    validate_not_in_future,
)


class ApprovalStatus(models.TextChoices):
    """Review status shared by hospitals and affiliations. New records start as Pending."""

    PENDING = 'pending', 'Pending'
    APPROVED = 'approved', 'Approved'
    REJECTED = 'rejected', 'Rejected'


class ReviewableMixin:
    """approve()/reject() for models with an ApprovalStatus `status` field.

    Permission checks happen where the request is known (the admin); these
    methods only change and validate the record.
    """

    def approve(self):
        self._set_status(ApprovalStatus.APPROVED)

    def reject(self):
        self._set_status(ApprovalStatus.REJECTED)

    def _set_status(self, status):
        previous = self.status
        self.status = status
        try:
            self.save()
        except ValidationError:
            self.status = previous
            raise

    @property
    def is_approved(self):
        return self.status == ApprovalStatus.APPROVED


class HospitalQuerySet(models.QuerySet):
    def approved(self):
        """Hospitals that may be shown as verified facilities."""
        return self.filter(status=ApprovalStatus.APPROVED)


class Hospital(ReviewableMixin, models.Model):
    class FacilityType(models.TextChoices):
        NATIONAL_REFERRAL = 'national_referral', 'National Referral Hospital'
        REGIONAL_REFERRAL = 'regional_referral', 'Regional Referral Hospital'
        GENERAL_HOSPITAL = 'general_hospital', 'General Hospital'
        HEALTH_CENTRE_IV = 'health_centre_iv', 'Health Centre IV'
        HEALTH_CENTRE_III = 'health_centre_iii', 'Health Centre III'
        HEALTH_CENTRE_II = 'health_centre_ii', 'Health Centre II'
        CLINIC = 'clinic', 'Clinic'
        DIAGNOSTIC_CENTRE = 'diagnostic_centre', 'Diagnostic or Laboratory Centre'
        OTHER = 'other', 'Other'

    # Basic information
    name = models.CharField(max_length=200)
    facility_type = models.CharField(max_length=30, choices=FacilityType.choices)
    registration_number = models.CharField(
        max_length=50,
        blank=True,
        validators=[registration_number_validator],
        help_text='Facility registration or licence number, where applicable.',
    )
    description = models.TextField(
        max_length=2000,
        blank=True,
        validators=[MaxLengthValidator(2000)],
        help_text='Brief description (up to 2000 characters).',
    )
    logo = models.ImageField(
        upload_to=logo_upload_to,
        blank=True,
        validators=[image_extension_validator, validate_logo_size, validate_image_content],
        help_text='Optional. JPG, PNG or WEBP, up to 2 MB.',
    )

    # Contact information
    email = models.EmailField('official email')
    phone_number = models.CharField(
        'phone number',
        max_length=16,
        validators=[phone_number_validator],
        help_text='International format, e.g. +256414123456.',
    )
    website = models.URLField(blank=True)

    # Location
    district = models.CharField(max_length=100, db_index=True)
    address = models.CharField('physical address', max_length=255)
    latitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True,
        validators=[MinValueValidator(-90), MaxValueValidator(90)],
    )
    longitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True,
        validators=[MinValueValidator(-180), MaxValueValidator(180)],
    )

    # Management
    status = models.CharField(
        max_length=20,
        choices=ApprovalStatus.choices,
        default=ApprovalStatus.PENDING,
        db_index=True,
    )
    created_at = models.DateTimeField('created at', auto_now_add=True)
    updated_at = models.DateTimeField('updated at', auto_now=True)

    objects = HospitalQuerySet.as_manager()

    class Meta:
        ordering = ['name']
        permissions = [
            ('review_hospital', 'Can approve or reject hospitals'),
        ]
        constraints = [
            models.UniqueConstraint(
                Lower('name'), Lower('district'),
                name='hospitals_unique_name_per_district',
                violation_error_message='A facility with this name already exists in this district.',
            ),
            models.UniqueConstraint(
                fields=['registration_number'],
                condition=~Q(registration_number=''),
                name='hospitals_unique_registration_number',
                violation_error_message='A facility with this registration number already exists.',
            ),
            models.CheckConstraint(
                condition=(
                    Q(latitude__isnull=True, longitude__isnull=True)
                    | Q(latitude__isnull=False, longitude__isnull=False)
                ),
                name='hospitals_coordinates_both_or_neither',
                violation_error_message='Enter both latitude and longitude, or neither.',
            ),
            models.CheckConstraint(
                condition=Q(latitude__isnull=True) | Q(latitude__gte=-90, latitude__lte=90),
                name='hospitals_latitude_range',
            ),
            models.CheckConstraint(
                condition=Q(longitude__isnull=True) | Q(longitude__gte=-180, longitude__lte=180),
                name='hospitals_longitude_range',
            ),
            models.CheckConstraint(
                condition=Q(status__in=ApprovalStatus.values),
                name='hospitals_hospital_status_valid',
            ),
        ]

    def __str__(self):
        return self.name

    def clean_fields(self, exclude=None):
        # Normalize before validation so equal values compare equal.
        self.name = ' '.join((self.name or '').split())
        self.district = (self.district or '').strip()
        self.address = (self.address or '').strip()
        self.email = (self.email or '').strip().lower()
        self.registration_number = normalize_registration_number(self.registration_number or '')
        super().clean_fields(exclude=exclude)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


class HospitalAffiliationQuerySet(models.QuerySet):
    # Statuses that block a second affiliation with the same hospital.
    ACTIVE_STATUSES = (ApprovalStatus.PENDING, ApprovalStatus.APPROVED)

    def active(self):
        return self.filter(status__in=self.ACTIVE_STATUSES)

    def approved(self):
        """Affiliations that may be shown publicly: both it and its hospital are approved."""
        return self.filter(
            status=ApprovalStatus.APPROVED,
            hospital__status=ApprovalStatus.APPROVED,
        )


class HospitalAffiliation(ReviewableMixin, models.Model):
    """
    Links a professional to a facility where they work.

    A professional may have any number of these records, and may have none at
    all in the database (for example straight after registering). But to be
    discoverable by patients and to receive new bookings, a professional must
    have at least one APPROVED affiliation with an APPROVED hospital
    (professionals.eligibility). Having no affiliation is not an eligible
    alternative.

    Professionals request an affiliation themselves (hospitals.services); it
    always starts as Pending, and only administrators with the
    review_hospitalaffiliation permission approve or reject it. Approval is
    independent of licence verification: neither satisfies the other.
    """

    hospital = models.ForeignKey(
        Hospital,
        on_delete=models.PROTECT,  # keep affiliation history; a hospital with affiliations can't be deleted
        related_name='affiliations',
    )
    professional = models.ForeignKey(
        ProfessionalProfile,
        on_delete=models.CASCADE,
        related_name='hospital_affiliations',
    )
    position = models.CharField(max_length=100, help_text='e.g. Consultant Physician, Ward Nurse.')
    department = models.CharField(max_length=100, blank=True)
    status = models.CharField(
        max_length=20,
        choices=ApprovalStatus.choices,
        default=ApprovalStatus.PENDING,
        db_index=True,
    )
    start_date = models.DateField(validators=[validate_not_in_future])
    created_at = models.DateTimeField('created at', auto_now_add=True)

    objects = HospitalAffiliationQuerySet.as_manager()

    class Meta:
        ordering = ['hospital__name', 'professional__user__last_name']
        permissions = [
            ('review_hospitalaffiliation', 'Can approve or reject hospital affiliations'),
        ]
        constraints = [
            # One pending or approved affiliation per professional per hospital.
            # Rejected ones don't count, so a professional can apply again.
            models.UniqueConstraint(
                fields=['hospital', 'professional'],
                condition=Q(status__in=HospitalAffiliationQuerySet.ACTIVE_STATUSES),
                name='hospitals_unique_active_affiliation',
                violation_error_message=(
                    'This professional already has a pending or approved affiliation with this hospital.'
                ),
            ),
            models.CheckConstraint(
                condition=Q(status__in=ApprovalStatus.values),
                name='hospitals_affiliation_status_valid',
            ),
        ]

    def __str__(self):
        return f'{self.professional.user} at {self.hospital}'

    def clean_fields(self, exclude=None):
        self.position = ' '.join((self.position or '').split())
        self.department = ' '.join((self.department or '').split())
        super().clean_fields(exclude=exclude)

    def clean(self):
        super().clean()
        if not self.hospital_id:
            return  # reported by field validation
        hospital_status = (
            Hospital.objects.filter(pk=self.hospital_id).values_list('status', flat=True).first()
        )
        if hospital_status == ApprovalStatus.REJECTED and self.status != ApprovalStatus.REJECTED:
            raise ValidationError({'hospital': 'This hospital was rejected; it cannot take affiliations.'})
        if self.status == ApprovalStatus.APPROVED and hospital_status != ApprovalStatus.APPROVED:
            raise ValidationError(
                {'status': 'An affiliation can only be approved once its hospital is approved.'}
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)
