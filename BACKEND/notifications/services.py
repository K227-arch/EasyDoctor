"""
Reading notifications. Future views and APIs should use these functions:
each user only ever sees and changes their own notifications. Another
user's notification is reported as not found.
"""

from django.utils import timezone

from .models import Notification


def _can_have_notifications(user):
    return bool(user and user.is_authenticated and user.is_active)


def user_notifications(acting_user, unread_only=False):
    if not _can_have_notifications(acting_user):
        return Notification.objects.none()
    qs = Notification.objects.for_user(acting_user).select_related('appointment')
    return qs.unread() if unread_only else qs


def unread_count(acting_user):
    return user_notifications(acting_user, unread_only=True).count()


def get_notification(acting_user, pk):
    """Raises Notification.DoesNotExist unless it belongs to the acting user."""
    return user_notifications(acting_user).get(pk=pk)


def mark_as_read(acting_user, pk):
    """Mark one of the user's notifications as read. Reading it again changes nothing."""
    notification = get_notification(acting_user, pk)
    if not notification.is_read:
        Notification.objects.filter(pk=notification.pk, is_read=False).update(
            is_read=True, read_at=timezone.now(),
        )
        notification.refresh_from_db()
    return notification


def mark_all_as_read(acting_user):
    """Mark all of the user's unread notifications as read. Returns how many changed."""
    return user_notifications(acting_user, unread_only=True).update(
        is_read=True, read_at=timezone.now(),
    )
