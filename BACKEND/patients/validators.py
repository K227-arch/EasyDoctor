from datetime import date

from django.core.exceptions import ValidationError
from django.utils import timezone

MAX_AGE_YEARS = 130


def validate_date_of_birth(value):
    """A date of birth can't be in the future or implausibly long ago."""
    today = timezone.localdate()
    if value > today:
        raise ValidationError('Date of birth cannot be in the future.')
    if value < date(today.year - MAX_AGE_YEARS, 1, 1):
        raise ValidationError(f'Date of birth cannot be more than {MAX_AGE_YEARS} years ago.')
