import logging

from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from chatbot.engine import get_response

logger = logging.getLogger(__name__)


class ChatView(APIView):
    """POST /api/chat/ — rule-based navigation assistant. Public: no login required."""
    permission_classes = [AllowAny]

    def post(self, request):
        message = (request.data.get('message') or '').strip()
        if not message:
            return Response({'error': 'Message is empty.'}, status=400)
        if len(message) > 500:
            message = message[:500]
        try:
            answer = get_response(message)
        except Exception as exc:
            logger.warning('Chatbot error: %s', exc)
            answer = 'Sorry, something went wrong. Please try again.'
        return Response({'answer': answer})
