"""
When a professional submits registration details (new profile) or changes
their registration number or council, open a new Pending verification.
This never verifies anyone; it only puts the details in the review queue.
"""
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from professionals.models import ProfessionalProfile

from .services import request_verification

_TRACKED_FIELDS = ('registration_number', 'professional_council')


@receiver(pre_save, sender=ProfessionalProfile)
def remember_registration_details(sender, instance, raw=False, **kwargs):
    if raw or not instance.pk:
        instance._previous_registration = None
        return
    instance._previous_registration = (
        sender.objects.filter(pk=instance.pk).values_list(*_TRACKED_FIELDS).first()
    )


@receiver(post_save, sender=ProfessionalProfile)
def open_verification_for_new_details(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    current = tuple(getattr(instance, f) for f in _TRACKED_FIELDS)
    previous = getattr(instance, '_previous_registration', None)
    if created or previous != current:
        request_verification(instance)
