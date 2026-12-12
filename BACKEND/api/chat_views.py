"""
Chat endpoints for the React chat page (messaging app). Patients and
professionals use the same endpoints; messaging.services decides who may
read and send, so the rules live in one place.

The page asks GET every few seconds for the whole chat (a chat about one
visit is short), so edits and deletions show up too, without WebSockets.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.utils import dateformat, timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from appointments.models import Appointment
from messaging import services
from messaging.models import MAX_PHOTO_MB, MAX_TEXT_LENGTH


def _initials(user):
    return f'{user.first_name[:1]}{user.last_name[:1]}'.upper()


def message_item(message, user):
    created = timezone.localtime(message.created_at)
    mine = message.sender_id == user.pk
    return {
        'id': message.pk,
        'mine': mine,
        'sender': message.sender.get_full_name(),
        'text': message.text,
        'photo_url': f'/messaging/photos/{message.pk}/' if message.photo and not message.is_deleted else None,
        'created_at': message.created_at.isoformat(),
        'day': dateformat.format(created, 'l j F'),
        'time': dateformat.time_format(created, 'H:i'),
        'edited': message.edited_at is not None and not message.is_deleted,
        'deleted': message.is_deleted,
        'read': mine and message.read_at is not None,
    }


def _error(error):
    if isinstance(error, ValidationError):
        return Response({'detail': ' '.join(error.messages)}, status=400)
    return Response({'detail': str(error) or 'You cannot do that.'}, status=403)


@method_decorator(never_cache, name='dispatch')
class ChatView(APIView):
    """
    GET: the chat of one appointment (marks the other person's messages read).
    POST (multipart: text, photo): send a message while the chat is open.
    """

    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def _chat(self, request, pk):
        try:
            return services.get_chat(request.user, pk)
        except Appointment.DoesNotExist:
            raise Http404('Appointment not found.')

    def get(self, request, pk):
        try:
            appointment = self._chat(request, pk)
        except PermissionDenied as error:
            return _error(error)
        messages = services.open_chat(request.user, appointment)
        other = services.other_party(appointment, request.user)
        is_patient = appointment.patient.user_id == request.user.pk
        professional = appointment.professional
        return Response({
            'appointment': {
                'id': appointment.pk,
                'service': appointment.service.name,
                'when': (f"{dateformat.format(appointment.date, 'D j M Y')}, "
                         f"{dateformat.time_format(appointment.start_time, 'H:i')}–"
                         f"{dateformat.time_format(appointment.end_time, 'H:i')}"),
                'status': appointment.status,
                'status_label': appointment.get_status_display(),
            },
            'other': {
                'full_name': other.get_full_name(),
                'initials': _initials(other),
                'picture_url': (professional.profile_picture.url
                                if is_patient and professional.profile_picture else None),
                'role': professional.get_professional_title_display() if is_patient else 'Patient',
            },
            'back_url': (f'/patient/appointments/?status={appointment.status}#appointment-{appointment.pk}'
                         if is_patient else f'/professional/appointments/?status={appointment.status}'),
            'can_send': services.can_send(appointment),
            'closed_reason': services.closed_reason(appointment),
            'max_text_length': MAX_TEXT_LENGTH,
            'max_photo_mb': MAX_PHOTO_MB,
            'messages': [message_item(m, request.user) for m in messages],
        })

    def post(self, request, pk):
        try:
            appointment = self._chat(request, pk)
            message = services.send_message(
                request.user, appointment,
                text=request.data.get('text', ''), photo=request.FILES.get('photo'),
            )
        except (PermissionDenied, ValidationError) as error:
            return _error(error)
        return Response(message_item(message, request.user), status=201)


@method_decorator(never_cache, name='dispatch')
class MessageView(APIView):
    """PATCH {"text": ...}: edit one's own message. DELETE: delete it."""

    def patch(self, request, pk):
        try:
            message = services.edit_message(request.user, pk, request.data.get('text', ''))
        except Appointment.DoesNotExist:
            raise Http404('Message not found.')
        except (PermissionDenied, ValidationError) as error:
            return _error(error)
        return Response(message_item(message, request.user))

    def delete(self, request, pk):
        try:
            message = services.delete_message(request.user, pk)
        except Appointment.DoesNotExist:
            raise Http404('Message not found.')
        except (PermissionDenied, ValidationError) as error:
            return _error(error)
        return Response(message_item(message, request.user))
