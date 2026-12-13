from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator, MaxValueValidator
from django.db import models

from accounts.models import User

from .validators import (
    normalize_registration_number,
    profile_picture_extension_validator,
    profile_picture_upload_to,
    registration_number_validator,
    validate_profile_picture_content,
    validate_profile_picture_size,
)


class ProfessionalProfile(models.Model):
    """
    Practice details for a healthcare professional. Name, email and phone
    live on the linked User and are not repeated here.

    Submitting a registration number does not make a professional verified;
    verification will be a separate, admin-driven step.
    """

    class ProfessionalTitle(models.TextChoices):
        DOCTOR = 'doctor', 'Medical Doctor'
        DENTIST = 'dentist', 'Dental Surgeon'
        NURSE = 'nurse', 'Nurse'
        MIDWIFE = 'midwife', 'Midwife'
        CLINICAL_OFFICER = 'clinical_officer', 'Clinical Officer'
        PHARMACIST = 'pharmacist', 'Pharmacist'
        ALLIED_HEALTH = 'allied_health', 'Allied Health Professional'
        OTHER = 'other', 'Other'

    class ProfessionalCouncil(models.TextChoices):
        UMDPC = 'umdpc', 'Uganda Medical and Dental Practitioners Council (UMDPC)'
        UNMC = 'unmc', 'Uganda Nurses and Midwives Council (UNMC)'
        AHPC = 'ahpc', 'Allied Health Professionals Council (AHPC)'
        PSU = 'psu', 'Pharmaceutical Society of Uganda (PSU)'
        OTHER = 'other', 'Other'

    class PracticeType(models.TextChoices):
        HOSPITAL_AFFILIATED = 'hospital_affiliated', 'Hospital-affiliated'
        INDEPENDENT = 'independent', 'Independent'

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='professional_profile',
        limit_choices_to={'role': User.Role.HEALTHCARE_PROFESSIONAL},
    )

    # Professional information
    professional_title = models.CharField(max_length=30, choices=ProfessionalTitle.choices)
    registration_number = models.CharField(
        max_length=50,
        validators=[registration_number_validator],
        help_text='As issued by the professional council, e.g. UMDPC/12345.',
    )
    professional_council = models.CharField(max_length=20, choices=ProfessionalCouncil.choices)
    qualification = models.CharField(
        max_length=200,
        help_text='Highest relevant qualification, e.g. MBChB, Diploma in Nursing.',
    )
    years_of_experience = models.PositiveSmallIntegerField(
        validators=[MaxValueValidator(70)],
    )
    bio = models.TextField(
        max_length=1000,
        blank=True,
        # max_length on a TextField only limits forms; this also checks saves.
        validators=[MaxLengthValidator(1000)],
        help_text='Short professional description (up to 1000 characters).',
    )
    profile_picture = models.ImageField(
        upload_to=profile_picture_upload_to,
        blank=True,
        validators=[
            profile_picture_extension_validator,
            validate_profile_picture_size,
            validate_profile_picture_content,
        ],
        help_text='Optional. JPG, PNG or WEBP, up to 2 MB.',
    )

    # Location and practice
    district = models.CharField(max_length=100, db_index=True)
    address = models.CharField(
        max_length=255,
        blank=True,
        help_text='Optional practice address.',
    )
    # Legacy: kept so existing values are not lost, but no longer collected,
    # edited, searched or shown. It is not evidence of a hospital affiliation;
    # only approved HospitalAffiliation records are (hospitals app).
    practice_type = models.CharField(
        max_length=30,
        choices=PracticeType.choices,
        blank=True,
        help_text=(
            'Legacy self-declared value, no longer used. Hospital affiliation is '
            'shown only by approved hospital affiliation records.'
        ),
    )

    # System
    created_at = models.DateTimeField('created at', auto_now_add=True)
    updated_at = models.DateTimeField('updated at', auto_now=True)

    class Meta:
        verbose_name = 'professional profile'
        verbose_name_plural = 'professional profiles'
        ordering = ['user__email']
        constraints = [
            # A registration number identifies one professional within a council.
            models.UniqueConstraint(
                fields=['professional_council', 'registration_number'],
                name='professionals_unique_registration_per_council',
                violation_error_message=(
                    'A professional with this registration number is already '
                    'registered with this council.'
                ),
            ),
        ]
        indexes = [
            # Look-ups by registration number alone (e.g. during verification).
            models.Index(fields=['registration_number'], name='professionals_reg_no_idx'),
        ]

    def __str__(self):
        return f'{self.get_professional_title_display()}: {self.user}'

    def clean_fields(self, exclude=None):
        # Normalize before field validation so "  umdpc/123 " is checked (and
        # stored) as "UMDPC/123", and a district of only spaces counts as blank.
        self.registration_number = normalize_registration_number(self.registration_number or '')
        self.district = (self.district or '').strip()
        super().clean_fields(exclude=exclude)

    def clean(self):
        super().clean()
        if self.user_id:
            # Read the role from the database; a missing user is already
            # reported by the field validation.
            role = User.objects.filter(pk=self.user_id).values_list('role', flat=True).first()
            if role is not None and role != User.Role.HEALTHCARE_PROFESSIONAL:
                raise ValidationError(
                    {'user': 'Only users with the Healthcare Professional role can have a professional profile.'}
                )

    def save(self, *args, **kwargs):
        # Validate on every save, not just in forms (same approach as PatientProfile).
        self.full_clean()
        super().save(*args, **kwargs)
