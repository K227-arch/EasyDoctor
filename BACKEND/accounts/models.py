from django.contrib.auth.models import AbstractUser
from django.core.validators import RegexValidator
from django.db import models
from django.db.models.functions import Lower

from .managers import UserManager

phone_number_validator = RegexValidator(
    regex=r'^\+[1-9]\d{7,14}$',
    message='Enter the phone number in international format, e.g. +256712345678.',
)


class User(AbstractUser):
    """
    EasyDoctor account. Users log in with their email address.

    Role-specific details (patient profile, professional profile) belong in
    separate models linked to this one, not here.
    """

    class Role(models.TextChoices):
        PATIENT = 'patient', 'Patient'
        HEALTHCARE_PROFESSIONAL = 'healthcare_professional', 'Healthcare Professional'
        ADMINISTRATOR = 'administrator', 'Administrator'

    # Inherited from AbstractUser and kept as-is: id, password, last_login,
    # is_superuser, is_staff, is_active, date_joined, groups, user_permissions.

    username = None  # removed: email is the login identifier

    email = models.EmailField('email address', unique=True)
    first_name = models.CharField('first name', max_length=150)
    last_name = models.CharField('last name', max_length=150)
    phone_number = models.CharField(
        'phone number',
        max_length=16,
        blank=True,
        validators=[phone_number_validator],
        help_text='International format, e.g. +256712345678.',
    )
    role = models.CharField(
        max_length=32,
        choices=Role.choices,
        default=Role.PATIENT,
        db_index=True,
    )
    updated_at = models.DateTimeField('updated at', auto_now=True)
    preferred_language = models.CharField(
        max_length=3,
        choices=[
            ('eng', 'English'),
            ('ach', 'Acholi'),
            ('lgg', 'Lugbara'),
            ('lug', 'Luganda'),
            ('nyn', 'Runyankole'),
            ('teo', 'Ateso'),
            ('swa', 'Swahili'),
        ],
        default='eng',
    )

    USERNAME_FIELD = 'email'
    # Asked for by `createsuperuser` in addition to email and password.
    REQUIRED_FIELDS = ['first_name', 'last_name']

    objects = UserManager()

    class Meta:
        verbose_name = 'user'
        verbose_name_plural = 'users'
        ordering = ['email']
        constraints = [
            # Database-level guarantee that emails are unique regardless of case.
            models.UniqueConstraint(
                Lower('email'),
                name='accounts_user_email_ci_unique',
                violation_error_message='A user with that email address already exists.',
            ),
        ]

    def __str__(self):
        return self.email

    def clean(self):
        super().clean()
        self.email = self.__class__.objects.normalize_email(self.email)

    @property
    def is_patient(self):
        return self.role == self.Role.PATIENT

    @property
    def is_healthcare_professional(self):
        return self.role == self.Role.HEALTHCARE_PROFESSIONAL

    @property
    def is_administrator(self):
        return self.role == self.Role.ADMINISTRATOR
