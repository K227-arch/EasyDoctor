import uuid
from pathlib import Path

from django.core.exceptions import ValidationError
from django.utils import timezone

# Image checks shared with professional profile pictures: allowed extensions,
# and "is this really an image" (both only check newly uploaded files).
from professionals.validators import (  # noqa: F401  (re-exported for models)
    profile_picture_extension_validator as image_extension_validator,
    validate_profile_picture_content as validate_image_content,
)

MAX_LOGO_MB = 2


def validate_logo_size(file):
    is_new_upload = not getattr(file, '_committed', True)
    if is_new_upload and file.size > MAX_LOGO_MB * 1024 * 1024:
        raise ValidationError(f'Logo must be {MAX_LOGO_MB} MB or smaller.')


def logo_upload_to(instance, filename):
    return f'hospitals/logos/{uuid.uuid4().hex}{Path(filename).suffix.lower()}'


def validate_not_in_future(value):
    if value > timezone.localdate():
        raise ValidationError('This date cannot be in the future.')
