"""
The chat rules. Only the appointment's own patient and professional can
use its chat (appointments.services.get_appointment finds only those).

- The chat opens when the professional accepts the appointment.
- While it is Accepted both can send, and edit or delete their own messages.
- Once the visit is completed or cancelled the chat is read-only.
- A chat never opened (a request declined, or cancelled before it was
  accepted) does not exist.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from appointments.models import Appointment, AppointmentStatus
from appointments.services import get_appointment
from notifications.events import notify
from notifications.models import Notification, NotificationType

from .models import Message

READ_ONLY_STATUSES = (AppointmentStatus.COMPLETED, AppointmentStatus.CANCELLED)


def can_read(appointment):
    if appointment.status == AppointmentStatus.ACCEPTED:
        return True
    if appointment.status == AppointmentStatus.COMPLETED:
        return True
    # Cancelled: only if it had been accepted and the two had started talking.
    return appointment.status == AppointmentStatus.CANCELLED and appointment.messages.exists()


def can_send(appointment):
    return appointment.status == AppointmentStatus.ACCEPTED


def closed_reason(appointment):
    """Why nothing can be sent any more (for the page), or '' while the chat is open."""
    if appointment.status == AppointmentStatus.COMPLETED:
        return 'This visit is completed, so the chat is closed. You can still read it.'
    if appointment.status == AppointmentStatus.CANCELLED:
        return 'This appointment was cancelled, so the chat is closed. You can still read it.'
    return ''


def get_chat(acting_user, appointment_pk):
    """
    The appointment whose chat this user may read. Raises
    Appointment.DoesNotExist (not theirs) or PermissionDenied (no chat yet).
    """
    appointment = get_appointment(acting_user, appointment_pk)
    if not can_read(appointment):
        raise PermissionDenied('The chat opens when the professional accepts the appointment.')
    return appointment


def other_party(appointment, user):
    """The other person in the chat."""
    if appointment.patient.user_id == user.pk:
        return appointment.professional.user
    return appointment.patient.user


def chat_url(appointment, user):
    """The chat page for this user (the patient's or the professional's)."""
    if appointment.patient.user_id == user.pk:
        return f'/patient/appointments/{appointment.pk}/chat/'
    return f'/professional/appointments/{appointment.pk}/chat/'


def open_chat(acting_user, appointment):
    """
    The chat's messages, oldest first. Marks the other person's messages and
    this user's "new message" notifications for the chat as read.
    """
    now = timezone.now()
    appointment.messages.filter(read_at__isnull=True).exclude(sender=acting_user).update(read_at=now)
    Notification.objects.filter(
        recipient=acting_user, appointment=appointment,
        notification_type=NotificationType.NEW_MESSAGE, is_read=False,
    ).update(is_read=True, read_at=now)
    return list(appointment.messages.select_related('sender'))


def unread_messages(user, appointment):
    return appointment.messages.filter(read_at__isnull=True, deleted_at__isnull=True).exclude(sender=user).count()


def _require_open(appointment):
    if not can_send(appointment):
        raise PermissionDenied(closed_reason(appointment) or 'This chat is not open.')


def _notify_new_message(message):
    """
    One "new message" notification per unread burst: if the recipient has not
    yet read the last one for this chat, no new notification is added.
    """
    appointment = message.appointment
    recipient = other_party(appointment, message.sender)
    already_waiting = Notification.objects.filter(
        recipient=recipient, appointment=appointment,
        notification_type=NotificationType.NEW_MESSAGE, is_read=False,
    ).exists()
    if already_waiting:
        return
    sender_name = message.sender.get_full_name()
    preview = 'Sent a photo.' if not message.text else message.text[:140] + ('…' if len(message.text) > 140 else '')
    notify(
        recipient, NotificationType.NEW_MESSAGE,
        f'New message from {sender_name}',
        f'{sender_name} about {appointment.service.name}: {preview}',
        appointment=appointment,
        event_key=f'appointment:{appointment.pk}:message:{message.pk}',
    )


def send_message(acting_user, appointment, *, text='', photo=None):
    _require_open(appointment)
    with transaction.atomic():
        message = Message(appointment=appointment, sender=acting_user, text=text or '')
        if photo:
            message.photo = photo
        message.save()
        _notify_new_message(message)
    return message


def _own_message(acting_user, message_pk):
    try:
        message = Message.objects.select_related('appointment__patient', 'appointment__professional').get(
            pk=message_pk, sender=acting_user,
        )
    except Message.DoesNotExist:
        raise PermissionDenied('You can only change your own messages.')
    # Still one of the user's own appointments (also checks the role).
    get_appointment(acting_user, message.appointment_id)
    if message.is_deleted:
        raise ValidationError('This message was deleted.')
    _require_open(message.appointment)
    return message


def edit_message(acting_user, message_pk, text):
    """Change the text of one's own message (a photo stays as it is)."""
    message = _own_message(acting_user, message_pk)
    message.text = text or ''
    message.edited_at = timezone.now()
    message.save()
    return message


def delete_message(acting_user, message_pk):
    """Delete one's own message: its text and photo are removed for both people."""
    message = _own_message(acting_user, message_pk)
    if message.photo:
        message.photo.delete(save=False)
    message.text = ''
    message.photo = ''
    message.deleted_at = timezone.now()
    message.save()
    return message


def get_photo(acting_user, message_pk):
    """A message with a photo that this user may see (either person in the chat)."""
    try:
        message = Message.objects.get(pk=message_pk, deleted_at__isnull=True)
    except Message.DoesNotExist:
        raise Appointment.DoesNotExist
    get_chat(acting_user, message.appointment_id)
    if not message.photo:
        raise Appointment.DoesNotExist
    return message
