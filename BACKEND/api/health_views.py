"""
Lightweight health check endpoint — no auth, no DB query.
Used by the frontend keep-alive ping to prevent Render free tier from sleeping.
"""
from django.utils import timezone
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView


class HealthView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response({'status': 'ok', 'time': timezone.now().isoformat()})
