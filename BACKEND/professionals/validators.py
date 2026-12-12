import re
import uuid
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, RegexValidator
from PIL import Image

# Registration number formats differ between councils, so this accepts the
# common shapes (e.g. "UMDPC/12345", "RN-2019/0456", "A 1234") rather than one
# council's exact format: 3-50 letters, digits, spaces, "/", "-" or ".",
# starting and ending with a letter or digit, and containing at least one digit.
registration_number_validator = RegexValidator(
    regex=r'^(?=.*\d)[A-Z0-9][A-Z0-9/.\- ]{1,48}[A-Z0-9]$',
    flags=re.IGNORECASE,
    message=(
        'Enter a valid registration number: 3-50 letters, digits, spaces, "/", "-" or ".", '
        'including at least one digit.'
    ),
)


def normalize_registration_number(value):
    """Trim, collapse inner whitespace and uppercase, so equal numbers compare equal."""
    return ' '.join(value.split()).upper()


MAX_PROFILE_PICTURE_MB = 2

profile_picture_extension_validator = FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp'])


def _is_new_upload(file):
    # An already-stored picture was checked when it was uploaded; don't
    # re-read it from storage on every later save of the profile.
    return not getattr(file, '_committed', True)


def validate_profile_picture_size(file):
    if _is_new_upload(file) and file.size > MAX_PROFILE_PICTURE_MB * 1024 * 1024:
        raise ValidationError(f'Profile picture must be {MAX_PROFILE_PICTURE_MB} MB or smaller.')


def validate_profile_picture_content(file):
    """Reject files that are not real images, whatever their extension says."""
    if not _is_new_upload(file):
        return
    try:
        file.seek(0)
        with Image.open(file) as image:
            image.verify()
    except Exception:
        raise ValidationError('Upload a valid image. The file is not an image or is corrupted.')
    finally:
        file.seek(0)


def profile_picture_upload_to(instance, filename):
    # Random file names: uploaded names can contain personal details.
    return f'professionals/profile_pictures/{uuid.uuid4().hex}{Path(filename).suffix.lower()}'
