"""
Messages between a patient and a professional about one appointment.

The chat opens when the professional accepts the appointment. Photos can be
medical (a wound, a prescription), so they are kept in private storage and
only served to the two people in the chat (messaging.views.message_photo).
"""

import uuid
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import FileSystemStorage
from django.core.validators import FileExtensionValidator
from django.db import models
from django.db.models import Q
from django.utils.deconstruct import deconstructible

from professionals.validators import validate_profile_picture_content as validate_image_content

MAX_TEXT_LENGTH = 2000
MAX_PHOTO_MB = 5


@deconstructible
class PrivateStorage(FileSystemStorage):
    """Files under PRIVATE_MEDIA_ROOT (read when used, so tests can move it), with no public URL."""

    @property
    def base_location(self):
        return self._value_or_setting(self._location, settings.PRIVATE_MEDIA_ROOT)

    @property
    def location(self):
        return str(Path(self.base_location).resolve())

    def url(self, name):
        raise ValueError('Private files have no public URL; use the access-checked view.')


private_storage = PrivateStorage()


def photo_upload_to(instance, filename):
    # Random names: uploaded file names can contain personal details.
    return f'chat_photos/{uuid.uuid4().hex}{Path(filename).suffix.lower()}'


def validate_photo_size(file):
    if not getattr(file, '_committed', True) and file.size > MAX_PHOTO_MB * 1024 * 1024:
        raise ValidationError(f'Photos must be {MAX_PHOTO_MB} MB or smaller.')


class Message(models.Model):
    appointment = models.ForeignKey(
        'appointments.Appointment', on_delete=models.CASCADE, related_name='messages',
    )
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='sent_messages')
    text = models.TextField(max_length=MAX_TEXT_LENGTH, blank=True)
    photo = models.ImageField(
        upload_to=photo_upload_to, storage=private_storage, blank=True,
        validators=[
            FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp']),
            validate_photo_size,
            validate_image_content,
        ],
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    edited_at = models.DateTimeField(null=True, blank=True)
    # Deleted messages stay as "This message was deleted", without content.
    deleted_at = models.DateTimeField(null=True, blank=True)
    # When the other person first loaded it.
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['created_at', 'id']
        constraints = [
            models.CheckConstraint(
                condition=Q(deleted_at__isnull=False) | ~Q(text='') | ~Q(photo=''),
                name='messaging_message_has_content',
                violation_error_message='Write a message or add a photo.',
            ),
        ]

    def __str__(self):
        return f'Message {self.pk} on appointment {self.appointment_id}'

    def clean(self):
        super().clean()
        # Only spaces is no message (messaging_message_has_content then refuses it).
        self.text = self.text.strip()

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    @property
    def is_deleted(self):
        return self.deleted_at is not None
