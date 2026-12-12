import json
import logging

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from .engine import get_response

logger = logging.getLogger(__name__)


@login_required
@require_POST
@csrf_protect
def chat_view(request):
    """Accept a JSON message and return a navigation answer immediately."""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, ValueError):
        return JsonResponse({'error': 'Invalid request body.'}, status=400)

    message = (body.get('message') or '').strip()
    if not message:
        return JsonResponse({'error': 'Message is empty.'}, status=400)

    if len(message) > 500:
        message = message[:500]

    try:
        answer = get_response(message)
    except Exception as exc:
        logger.warning('Chatbot error: %s', exc)
        answer = 'Sorry, something went wrong. Please try again.'

    return JsonResponse({'answer': answer})
