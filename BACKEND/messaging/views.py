"""Chat photos, served only to the two people in the chat (never from MEDIA_URL)."""

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from appointments.models import Appointment

from .services import get_photo


@never_cache
@require_safe
@login_required
def message_photo(request, pk):
    try:
        message = get_photo(request.user, pk)
    except (Appointment.DoesNotExist, PermissionDenied):
        raise Http404('Photo not found.')
    response = FileResponse(message.photo.open('rb'))
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response
