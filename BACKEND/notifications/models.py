from django.conf import settings
from django.db import models
from django.db.models import Q


class NotificationType(models.TextChoices):
    # To patients
    APPOINTMENT_SUBMITTED = 'appointment_submitted', 'Appointment request submitted'
    APPOINTMENT_ACCEPTED = 'appointment_accepted', 'Appointment accepted'
    APPOINTMENT_REJECTED = 'appointment_rejected', 'Appointment rejected'
    CANCELLED_BY_PROFESSIONAL = 'cancelled_by_professional', 'Appointment cancelled by professional'
    APPOINTMENT_COMPLETED = 'appointment_completed', 'Appointment completed'
    # To professionals
    NEW_APPOINTMENT_REQUEST = 'new_appointment_request', 'New appointment request'
    CANCELLED_BY_PATIENT = 'cancelled_by_patient', 'Appointment cancelled by patient'
    # To both
    APPOINTMENT_REMINDER = 'appointment_reminder', 'Appointment reminder'
    CANCELLED_BY_ADMINISTRATOR = 'cancelled_by_administrator', 'Appointment cancelled by administrator'
    # Booking payments (payments app)
    BOOKING_FEE_RECEIVED = 'booking_fee_received', 'Booking fee received'
    PAYMENT_NEEDS_ATTENTION = 'payment_needs_attention', 'Paid booking needs attention'
    # Chat (messaging app)
    NEW_MESSAGE = 'new_message', 'New message'


class NotificationQuerySet(models.QuerySet):
    def for_user(self, user):
        return self.filter(recipient=user)

    def unread(self):
        return self.filter(is_read=False)


class Notification(models.Model):
    """
    An in-app message to one user. This record is the in-app channel; other
    channels (email, SMS, push) can deliver the same notification later
    (see notifications/channels.py). Notifications are history: they are
    kept when the related appointment changes or is cancelled.
    """

    Type = NotificationType

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notifications',
    )
    title = models.CharField(max_length=150)
    message = models.TextField(max_length=2000)
    notification_type = models.CharField(
        max_length=40, choices=NotificationType.choices, db_index=True,
    )
    appointment = models.ForeignKey(
        'appointments.Appointment',
        on_delete=models.SET_NULL,  # keep the notification if the link ever goes
        null=True,
        blank=True,
        related_name='notifications',
    )
    # Identifies the event this notification is about, e.g.
    # "appointment:12:accepted". Unique per recipient, so repeating or
    # retrying an action can never notify the same person twice.
    event_key = models.CharField(max_length=100, editable=False)
    is_read = models.BooleanField('read', default=False, db_index=True)
    created_at = models.DateTimeField('created at', auto_now_add=True)
    read_at = models.DateTimeField('read at', null=True, blank=True)

    objects = NotificationQuerySet.as_manager()

    class Meta:
        verbose_name = 'notification'
        verbose_name_plural = 'notifications'
        ordering = ['-created_at', '-pk']
        constraints = [
            models.UniqueConstraint(
                fields=['recipient', 'event_key'],
                name='notifications_one_per_event_per_recipient',
            ),
            models.CheckConstraint(
                condition=Q(notification_type__in=NotificationType.values),
                name='notifications_type_valid',
            ),
            models.CheckConstraint(
                condition=Q(is_read=False, read_at__isnull=True) | Q(is_read=True, read_at__isnull=False),
                name='notifications_read_at_matches_is_read',
            ),
        ]
        indexes = [
            models.Index(fields=['recipient', 'is_read'], name='notif_recipient_read_idx'),
        ]

    def __str__(self):
        return f'{self.recipient}: {self.title}'
