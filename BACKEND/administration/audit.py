"""
Audit trail for dashboard actions.

Uses Django's own admin log (django.contrib.admin.models.LogEntry), so
actions taken here and in the Django admin appear in one history, with the
administrator who took them. Log entries are only ever added, never edited.
"""

from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType


def record(user, obj, message):
    """Log that `user` changed `obj`, e.g. record(admin, hospital, 'Approved hospital.')."""
    LogEntry.objects.log_actions(user.pk, [obj], CHANGE, message)


def record_addition(user, obj, message):
    """Log that `user` created `obj`, e.g. record_addition(admin, hospital, 'Added hospital.')."""
    LogEntry.objects.log_actions(user.pk, [obj], ADDITION, message)


def history(obj):
    """Every admin-log entry for `obj`, newest first."""
    return (
        LogEntry.objects
        .filter(content_type=ContentType.objects.get_for_model(obj), object_id=str(obj.pk))
        .select_related('user')
        .order_by('-action_time', '-pk')
    )
