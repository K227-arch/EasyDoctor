"""
Patient endpoints for the React app.

Each one reuses the code behind the matching patient page, so the business
rules (who can be found, filters, name search, page size) are not repeated.
"""

from django.core.paginator import Paginator
from django.db.models import Exists, OuterRef
from django.utils import dateformat, timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from messaging import services as messaging_services
from appointments.models import AppointmentStatus
from appointments.services import patient_appointments
from notifications.models import Notification, NotificationType
from notifications.services import unread_count, user_notifications
from patients.models import PatientProfile
from patients.views import NOTIFICATIONS_PER_PAGE, dashboard_overview, professional_search_results

from .forms_schema import form_schema
from .permissions import role_required

PatientOnly = role_required(User.Role.PATIENT)


def _initials(user):
    return f'{user.first_name[:1]}{user.last_name[:1]}'.upper()


def professional_card(profile):
    """What a search result card shows (the same fields as the old card, no contact details)."""
    user = profile.user
    slot = profile.discovery_slots[0] if profile.discovery_slots else None
    return {
        'id': profile.pk,
        'full_name': user.get_full_name(),
        'initials': _initials(user),
        'profile_picture_url': profile.profile_picture.url if profile.profile_picture else None,
        'professional_title': profile.get_professional_title_display(),
        'qualification': profile.qualification,
        'years_of_experience': profile.years_of_experience,
        'district': profile.district,
        'practice_type': profile.get_practice_type_display(),
        'affiliations': [a.hospital.name for a in profile.discovery_affiliations],
        # Formatted as the template does: date:"D j M" and time:"H:i".
        'next_slot': {
            'date': dateformat.format(slot.date, 'D j M'),
            'start_time': dateformat.time_format(slot.start_time, 'H:i'),
        } if slot else None,
    }


def page_data(page):
    if page is None:
        return None
    return {
        'count': page.paginator.count,
        'number': page.number,
        'num_pages': page.paginator.num_pages,
        'previous_page_number': page.previous_page_number() if page.has_previous() else None,
        'next_page_number': page.next_page_number() if page.has_next() else None,
        'results': [professional_card(p) for p in page.object_list],
    }


@method_decorator(never_cache, name='dispatch')
class ProfessionalSearchView(APIView):
    """
    GET with the same query string as /patient/professionals/ (q, service,
    district, professional_title, practice_type, available, available_date,
    page). `page` is null when a filter is invalid; the form then carries
    the errors, as on the old page.
    """

    permission_classes = [PatientOnly]

    def get(self, request):
        result = professional_search_results(request.GET)
        return Response({
            'form': form_schema(result['form']),
            'page': page_data(result['page']),
            'filters_applied': result['filters_applied'],
            'active_filter_count': result['active_filter_count'],
            'filters_open': result['filters_open'],
        })


def visit_row(appointment):
    """One upcoming visit on the overview (formatted as the old appointment card does)."""
    professional = appointment.professional
    return {
        'id': appointment.pk,
        'status': appointment.status,
        'status_label': appointment.get_status_display(),
        'service': appointment.service.name,
        'professional': professional.user.get_full_name(),
        'professional_title': professional.get_professional_title_display(),
        'date': appointment.date.isoformat(),
        'day': dateformat.format(appointment.date, 'd'),
        'month': dateformat.format(appointment.date, 'M'),
        'when': dateformat.format(appointment.date, 'D j M'),
        'start_time': dateformat.time_format(appointment.start_time, 'H:i'),
        'end_time': dateformat.time_format(appointment.end_time, 'H:i'),
        'location': ', '.join(part for part in (appointment.address, appointment.district) if part),
    }


@method_decorator(never_cache, name='dispatch')
class DashboardView(APIView):
    """
    GET: what /patient/dashboard/ shows, from the same code as the old page:
    the visit counts (upcoming, pending, completed), the next visits, and
    whether the patient still has to complete their profile.
    """

    permission_classes = [PatientOnly]

    def get(self, request):
        profile = PatientProfile.objects.filter(user=request.user).first()
        stats, next_visits = dashboard_overview(request.user, profile)
        return Response({
            'has_profile': profile is not None,
            'stats': stats,
            'next_visits': [visit_row(a) for a in next_visits],
        })


def notification_item(notification):
    """One notification, with the appointment details its summary line shows."""
    appointment = notification.appointment
    return {
        'id': notification.pk,
        'type': notification.notification_type,
        'title': notification.title,
        'message': notification.message,
        'is_read': notification.is_read,
        'created_at': notification.created_at.isoformat(),
        'appointment': {
            'id': appointment.pk,
            'status': appointment.status,
            'professional': appointment.professional.user.get_full_name(),
            'service': appointment.service.name,
            'when': f"{dateformat.format(appointment.date, 'D j M')}, "
                    f"{dateformat.time_format(appointment.start_time, 'H:i')}",
        } if appointment else None,
    }


@method_decorator(never_cache, name='dispatch')
class NotificationsView(APIView):
    """
    GET with the same query string as /patient/notifications/ (show=unread,
    page): the patient's own notifications, newest first, 20 a page, as the
    old page. Marking as read stays with the page's existing POST endpoints.
    """

    permission_classes = [PatientOnly]

    def get(self, request):
        show_unread = request.GET.get('show') == 'unread'
        listed = user_notifications(request.user, unread_only=show_unread).select_related(
            'appointment__service', 'appointment__professional__user',
        )
        page = Paginator(listed, NOTIFICATIONS_PER_PAGE).get_page(request.GET.get('page'))
        return Response({
            'show_unread': show_unread,
            'unread_count': unread_count(request.user),
            'page': {
                'count': page.paginator.count,
                'number': page.number,
                'num_pages': page.paginator.num_pages,
                'previous_page_number': page.previous_page_number() if page.has_previous() else None,
                'next_page_number': page.next_page_number() if page.has_next() else None,
                'results': [notification_item(n) for n in page.object_list],
            },
        })


def appointment_item(appointment):
    """One appointment on My Appointments, with what its lifecycle progress needs."""
    professional = appointment.professional
    return {
        'id': appointment.pk,
        'status': appointment.status,
        'status_label': appointment.get_status_display(),
        'is_active': appointment.is_active,
        'service': appointment.service.name,
        'professional': professional.user.get_full_name(),
        'professional_title': professional.get_professional_title_display(),
        'date': appointment.date.isoformat(),
        'day': dateformat.format(appointment.date, 'd'),
        'month': dateformat.format(appointment.date, 'M'),
        # As the old card: date:"l j F Y" and time:"H:i".
        'when': f"{dateformat.format(appointment.date, 'l j F Y')}, "
                f"{dateformat.time_format(appointment.start_time, 'H:i')}–"
                f"{dateformat.time_format(appointment.end_time, 'H:i')}",
        'start_time': dateformat.time_format(appointment.start_time, 'H:i'),
        'location': ', '.join(part for part in (appointment.address, appointment.district) if part),
        'visit_on': dateformat.format(appointment.date, 'j M'),
        'requested_on': dateformat.format(timezone.localtime(appointment.created_at), 'j M'),
        # A cancelled visit was accepted first if the patient was told so
        # (notifications are kept as history; appointments keep no status log).
        'was_accepted': appointment.was_accepted,
        'cancelled_by': appointment.get_cancelled_by_display().lower() if appointment.cancelled_by else '',
        'cancelled_on': dateformat.format(timezone.localtime(appointment.cancelled_at), 'j M Y') if appointment.cancelled_at else '',
        'cancellation_reason': appointment.cancellation_reason,
        'booking_payment': _booking_receipt(appointment),
        'chat': _chat_link(appointment),
    }


def _booking_receipt(appointment):
    """The paid booking fee, as the old card's receipt line (or None)."""
    payment = getattr(appointment, 'booking_payment', None)
    if payment is None or payment.paid_at is None:
        return None
    return {
        'amount': payment.amount,
        'paid_on': dateformat.format(timezone.localtime(payment.paid_at), 'j M Y'),
        'reference': payment.display_reference,
    }


def _chat_link(appointment):
    """The appointment's chat (once the professional has accepted), with unread messages; or None."""
    if not messaging_services.can_read(appointment):
        return None
    patient = appointment.patient.user
    return {
        'url': messaging_services.chat_url(appointment, patient),
        'unread': messaging_services.unread_messages(patient, appointment),
    }


@method_decorator(never_cache, name='dispatch')
class AppointmentsView(APIView):
    """
    GET with the same query string as /patient/appointments/ (status, an
    unknown one shows all): the patient's own appointments, newest first.
    Cancelling stays with the page's existing POST endpoint.
    """

    permission_classes = [PatientOnly]

    def get(self, request):
        if not PatientProfile.objects.filter(user=request.user).exists():
            return Response({'needs_profile': True, 'status': '', 'appointments': []})
        status = request.GET.get('status', '')
        if status not in AppointmentStatus.values:
            status = ''
        accepted = Notification.objects.filter(
            appointment=OuterRef('pk'), notification_type=NotificationType.APPOINTMENT_ACCEPTED,
        )
        listed = (patient_appointments(request.user, status=status or None)
                  .annotate(was_accepted=Exists(accepted))
                  .order_by('-date', '-start_time'))
        return Response({
            'needs_profile': False,
            'status': status,
            'appointments': [appointment_item(a) for a in listed],
        })
