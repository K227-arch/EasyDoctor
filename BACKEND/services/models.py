from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from professionals.models import ProfessionalProfile


def _collapse_spaces(value):
    return ' '.join((value or '').split())


# -- Catalogue ------------------------------------------------------------


class ServiceCategoryQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_active=True)


class ServiceCategory(models.Model):
    """A group of home healthcare services, e.g. Wound Care and Dressing."""

    name = models.CharField(max_length=120)
    description = models.TextField(
        max_length=1000,
        blank=True,
        validators=[MaxLengthValidator(1000)],
    )
    display_order = models.PositiveSmallIntegerField(
        default=0,
        help_text='Categories are listed in this order (lowest first).',
    )
    is_active = models.BooleanField(
        'active',
        default=True,
        help_text='Inactive categories, and all their services, cannot be selected by professionals.',
    )
    created_at = models.DateTimeField('created at', auto_now_add=True)
    updated_at = models.DateTimeField('updated at', auto_now=True)

    objects = ServiceCategoryQuerySet.as_manager()

    class Meta:
        verbose_name = 'service category'
        verbose_name_plural = 'service categories'
        ordering = ['display_order', 'name']
        constraints = [
            models.UniqueConstraint(
                Lower('name'),
                name='services_unique_category_name',
                violation_error_message='A service category with this name already exists.',
            ),
        ]

    def __str__(self):
        return self.name

    def clean_fields(self, exclude=None):
        self.name = _collapse_spaces(self.name)
        self.description = (self.description or '').strip()
        super().clean_fields(exclude=exclude)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


class HomeCareServiceQuerySet(models.QuerySet):
    def selectable(self):
        """Services a professional may choose: the service and its category are both active."""
        return self.filter(is_active=True, category__is_active=True)

    def offered_by(self, professional):
        return self.filter(professional_assignments__professional=professional)


class HomeCareService(models.Model):
    """One service in the home healthcare catalogue, e.g. Dressing changes."""

    category = models.ForeignKey(
        ServiceCategory,
        on_delete=models.PROTECT,  # deactivate a category instead of deleting it
        related_name='services',
    )
    name = models.CharField(max_length=200)
    description = models.TextField(
        max_length=1000,
        blank=True,
        validators=[MaxLengthValidator(1000)],
    )
    is_active = models.BooleanField(
        'active',
        default=True,
        help_text='Inactive services stay in the catalogue but cannot be newly selected by professionals.',
    )
    price = models.PositiveIntegerField(
        'price (UGX)',
        null=True,
        blank=True,
        help_text=(
            'Price of one home visit for this service, in whole Uganda shillings. '
            'The booking fee is a percentage of it. Services without a price cannot '
            'be booked while booking payments are switched on.'
        ),
    )
    created_at = models.DateTimeField('created at', auto_now_add=True)
    updated_at = models.DateTimeField('updated at', auto_now=True)

    objects = HomeCareServiceQuerySet.as_manager()

    class Meta:
        verbose_name = 'home care service'
        verbose_name_plural = 'home care services'
        ordering = ['category__display_order', 'category__name', 'id']
        constraints = [
            models.UniqueConstraint(
                'category', Lower('name'),
                name='services_unique_service_name_per_category',
                violation_error_message='This category already has a service with this name.',
            ),
        ]

    def __str__(self):
        return self.name

    @property
    def is_selectable(self):
        return self.is_active and self.category.is_active

    def clean_fields(self, exclude=None):
        self.name = _collapse_spaces(self.name)
        self.description = (self.description or '').strip()
        super().clean_fields(exclude=exclude)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


# -- Professional <-> service ---------------------------------------------


class ProfessionalServiceQuerySet(models.QuerySet):
    def active(self):
        """Assignments whose service (and its category) is currently active."""
        return self.filter(service__is_active=True, service__category__is_active=True)


class ProfessionalService(models.Model):
    """
    A home healthcare service that a professional offers. Professionals start
    with none; they (or an administrator) choose them.

    If a service or category is later deactivated, existing assignments are
    kept but no longer count as active (see ProfessionalServiceQuerySet.active).
    """

    professional = models.ForeignKey(
        ProfessionalProfile,
        on_delete=models.CASCADE,
        related_name='service_assignments',
    )
    service = models.ForeignKey(
        HomeCareService,
        on_delete=models.PROTECT,  # a service in use cannot be deleted; deactivate it instead
        related_name='professional_assignments',
    )
    created_at = models.DateTimeField('selected at', auto_now_add=True)

    objects = ProfessionalServiceQuerySet.as_manager()

    class Meta:
        verbose_name = 'professional service'
        verbose_name_plural = 'professional services'
        ordering = ['professional__user__email', 'service__category__display_order', 'service__id']
        constraints = [
            models.UniqueConstraint(
                fields=['professional', 'service'],
                name='services_unique_professional_service',
                violation_error_message='This professional already offers this service.',
            ),
        ]

    def __str__(self):
        return f'{self.professional.user} - {self.service}'

    def clean(self):
        super().clean()
        if not self.service_id:
            return  # reported by field validation
        previous_service_id = (
            type(self).objects.filter(pk=self.pk).values_list('service_id', flat=True).first()
            if self.pk else None
        )
        # Only a newly chosen service must be active; an existing assignment
        # stays valid if its service is deactivated later.
        if self.service_id != previous_service_id:
            if not HomeCareService.objects.selectable().filter(pk=self.service_id).exists():
                raise ValidationError(
                    {'service': 'This service is not active in the catalogue and cannot be selected.'}
                )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)
