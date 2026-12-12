"""
Minimal client for the MakyPay mobile money API
(https://wire.makylegacy.com/api-docs, spec: https://wire-api.makylegacy.com/llms.txt).

Only the two calls booking payments need:
  collect()          POST /collections/collect-money   send a payment prompt to a phone
  get_transaction()  GET  /transactions/{reference}    read a payment's current status

Sandbox or live is decided by the API key, not the URL. Requests use HTTP
Basic auth (API key and secret) and form-encoded bodies. Keys stay on the
server; they are never sent to the browser.

Uses only the standard library, so there is nothing extra to install.
"""

import base64
import json
import logging
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 20

# Transaction statuses, as MakyPay reports them.
STATUS_PROCESSING = 'processing'
STATUS_COMPLETED = 'completed'
STATUS_FAILED = 'failed'
STATUS_CANCELLED = 'cancelled'
# Sandbox keys report this instead of a real outcome; no money moves.
STATUS_SANDBOX = 'sandbox'


class MakyPayError(Exception):
    """A request MakyPay refused or that could not be completed."""

    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code

    @property
    def is_rate_limited(self):
        # 429: a prompt was sent to this phone recently (5 minutes, or
        # 60 seconds after a failed attempt).
        return self.status_code == 429


def _auth_header():
    credentials = f'{settings.MAKYPAY_API_KEY}:{settings.MAKYPAY_API_SECRET}'
    return 'Basic ' + base64.b64encode(credentials.encode()).decode()


def _error_message(body):
    """MakyPay errors put the reason in `detail` (a string, list or object)."""
    try:
        detail = json.loads(body).get('detail')
    except (ValueError, AttributeError):
        return ''
    if isinstance(detail, str):
        return detail
    if isinstance(detail, dict):
        return detail.get('message') or detail.get('error_code') or ''
    if isinstance(detail, list):  # 422 validation errors
        return '; '.join(str(item.get('msg', item)) if isinstance(item, dict) else str(item) for item in detail)
    return ''


def _request(method, path, data=None):
    url = settings.MAKYPAY_BASE_URL.rstrip('/') + path
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    request = urllib.request.Request(url, data=body, method=method, headers={
        'Authorization': _auth_header(),
        'Accept': 'application/json',
        **({'Content-Type': 'application/x-www-form-urlencoded'} if body is not None else {}),
    })
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode() or '{}')
    except urllib.error.HTTPError as error:
        raw = error.read().decode(errors='replace')
        message = _error_message(raw) or f'MakyPay returned HTTP {error.code}.'
        logger.warning('MakyPay %s %s failed: %s %s', method, path, error.code, message)
        raise MakyPayError(message, error.code) from error
    except (urllib.error.URLError, TimeoutError, ValueError) as error:
        logger.warning('MakyPay %s %s could not be completed: %s', method, path, error)
        raise MakyPayError('The payment service could not be reached.') from error


def collect(*, reference, phone_number, amount, description, callback_url=''):
    """
    Send a mobile money payment prompt to `phone_number` (Ugandan, any of
    0772123456 / 256772123456 / +256772123456). `amount` is whole UGX
    (500 to 10,000,000). `reference` must be a new UUID v4 string.

    EasyDoctor pays MakyPay's transaction fee (charge_payer=business), so the
    patient is asked for exactly `amount`. `callback_url` (HTTPS) is where
    MakyPay posts the result; leave it empty when the site is not public.

    Returns MakyPay's `data` object: {'transaction': {'uuid', 'reference',
    'status', ...}, 'collection': {...}, ...}.
    """
    data = {
        'method': 'mobile_money',
        'country': 'UG',
        'reference': reference,
        'phone_number': phone_number.lstrip('+'),
        'amount': int(amount),
        'description': description[:255],
        'charge_payer': 'business',
    }
    if callback_url:
        data['callback_url'] = callback_url
    response = _request('POST', '/collections/collect-money', data)
    return response.get('data') or {}


def get_transaction(reference):
    """
    Current state of one of our transactions, by our reference or MakyPay's
    uuid. Returns MakyPay's `data` object: {'transaction': {'status', ...},
    'details': {...}}.
    """
    response = _request('GET', '/transactions/' + urllib.parse.quote(str(reference), safe=''))
    return response.get('data') or {}
