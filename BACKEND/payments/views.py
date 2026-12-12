"""
MakyPay webhook. MakyPay posts here when a payment's status changes (when
MAKYPAY_WEBHOOK_URL is set and the site is public).

MakyPay does not yet issue keys to verify webhook signatures, so the body is
never trusted: it is only used to find our payment, whose status is then read
from MakyPay's API (payments.services.refresh_payment). A forged request can
at most make us re-check a payment.
"""

import json
import logging
import uuid

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import BookingPayment
from .services import refresh_payment

logger = logging.getLogger(__name__)


def _payment_from(body):
    try:
        data = json.loads(body or b'{}')
        transaction = data.get('transaction') or {}
    except (ValueError, AttributeError):
        return None
    reference = transaction.get('reference')
    try:
        reference = uuid.UUID(str(reference))
    except (ValueError, TypeError):
        reference = None
    if reference:
        return BookingPayment.objects.filter(reference=reference).first()
    provider_uuid = str(transaction.get('uuid') or '')[:64]
    if provider_uuid:
        return BookingPayment.objects.filter(provider_uuid=provider_uuid).first()
    return None


@csrf_exempt
@require_POST
def makypay_webhook(request):
    payment = _payment_from(request.body)
    if payment is None:
        logger.info('MakyPay webhook for an unknown payment (event %s).', request.headers.get('X-Webhook-Event'))
        # 200 anyway: there is nothing to retry.
        return JsonResponse({'received': True})
    payment.last_checked_at = None  # check now, even if the page checked a moment ago
    refresh_payment(payment)
    return JsonResponse({'received': True})
