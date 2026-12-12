from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from accounts.models import User

from .validators import validate_date_of_birth


class PatientProfile(models.Model):
    """
    Patient-specific details. Name, email and phone live on the linked User
    and are not repeated here. Medical information does not belong here.
    """

    class Gender(models.TextChoices):
        FEMALE = 'female', 'Female'
        MALE = 'male', 'Male'
        OTHER = 'other', 'Other'
        PREFER_NOT_TO_SAY = 'prefer_not_to_say', 'Prefer not to say'

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='patient_profile',
        limit_choices_to={'role': User.Role.PATIENT},
    )
    date_of_birth = models.DateField(
        'date of birth',
        null=True,
        blank=True,
        validators=[validate_date_of_birth],
    )
    gender = models.CharField(max_length=20, choices=Gender.choices, blank=True)
    district = models.CharField(max_length=100, db_index=True)
    address = models.CharField(
        max_length=255,
        blank=True,
        help_text='Optional extra location details, e.g. village, street or landmark.',
    )
    created_at = models.DateTimeField('created at', auto_now_add=True)
    updated_at = models.DateTimeField('updated at', auto_now=True)

    class Meta:
        verbose_name = 'patient profile'
        verbose_name_plural = 'patient profiles'
        ordering = ['user__email']

    def __str__(self):
        return f'Patient profile: {self.user}'

    def clean(self):
        super().clean()
        self.district = self.district.strip()
        if not self.district:
            raise ValidationError({'district': 'District is required.'})
        if self.user_id:
            # Read the role from the database; a missing user is already
            # reported by the field validation.
            role = User.objects.filter(pk=self.user_id).values_list('role', flat=True).first()
            if role is not None and role != User.Role.PATIENT:
                raise ValidationError(
                    {'user': 'Only users with the Patient role can have a patient profile.'}
                )

    def save(self, *args, **kwargs):
        # Validate on every save, not just in forms, so the patient-role rule
        # and field validation also apply to code that creates profiles.
        self.full_clean()
        super().save(*args, **kwargs)
