"""
Delivery channels.

Every notification is stored as an in-app Notification record. Extra channels
(email, SMS, push) can be added later by subclassing DeliveryChannel and
listing the class in EXTRA_CHANNELS. They run only after the database
transaction commits, so a failed appointment action never sends anything,
and a delivery failure never undoes the appointment action.

No extra channels are enabled yet.
"""

import logging

from django.db import transaction

logger = logging.getLogger(__name__)


class DeliveryChannel:
    """Base class for an outside delivery channel."""

    name = 'base'

    def deliver(self, notification):
        raise NotImplementedError


# e.g. [EmailChannel, SmsChannel] once those exist.
EXTRA_CHANNELS = []


def dispatch(notification):
    """Queue delivery on every extra channel for after the transaction commits."""
    for channel_class in EXTRA_CHANNELS:
        def send(channel=channel_class(), pk=notification.pk):
            try:
                channel.deliver(type(notification).objects.get(pk=pk))
            except Exception:  # one channel failing must not stop the others
                logger.exception('Delivery of notification %s via %s failed', pk, channel.name)
        transaction.on_commit(send)
