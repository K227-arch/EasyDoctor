import json
import logging

from django.contrib.auth.decorators import login_required
from django.http import StreamingHttpResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

logger = logging.getLogger(__name__)


@login_required
@require_POST
@csrf_protect
def chat_view(request):
    """Accept a JSON message + history and stream the bot's response as SSE."""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, ValueError):
        def _bad_request():
            yield 'data: [ERROR] Invalid request body.\n\n'
        resp = StreamingHttpResponse(_bad_request(), content_type='text/event-stream')
        resp.status_code = 400
        return resp

    message = (body.get('message') or '').strip()
    history = body.get('history', [])

    if not message:
        def _empty():
            yield 'data: [ERROR] Message is empty.\n\n'
        return StreamingHttpResponse(_empty(), content_type='text/event-stream')

    if len(message) > 500:
        message = message[:500]

    if not isinstance(history, list):
        history = []

    from chatbot.engine import generate_response

    def event_stream():
        try:
            for token in generate_response(message, history):
                # Escape newlines inside a single SSE data line.
                safe_token = token.replace('\n', '\\n')
                yield f'data: {safe_token}\n\n'
        except Exception as exc:
            logger.warning('SSE stream error: %s', exc)
            yield 'data: [ERROR] Stream failed.\n\n'
        finally:
            yield 'data: [DONE]\n\n'

    response = StreamingHttpResponse(event_stream(), content_type='text/event-stream')
    response['Cache-Control'] = 'no-cache'
    response['X-Accel-Buffering'] = 'no'
    return response
