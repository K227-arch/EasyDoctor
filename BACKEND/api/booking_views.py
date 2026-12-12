"""
Booking endpoints for the React app: a professional's profile, the booking
form, and the booking fee waiting page.

Each one reuses the code behind the matching patient page (patients.views),
so the rules (who can be found, which times can be booked, the booking fee,
payment checks) are not repeated here.
"""

from django.conf import settings
from django.contrib import messages
from django.http import Http404
from django.urls import reverse
from django.utils import dateformat
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.response import Response
from rest_framework.views import APIView

from discovery.search import get_discoverable_professional
from patients.forms import AppointmentRequestForm
from patients.models import PatientProfile
from patients.views import (
    appointment_request_initial,
    payment_state,
    professional_profile,
    submit_appointment_request,
)
from payments.models import BookingPayment
from payments.services import get_patient_payment, payments_enabled, refresh_payment

from .forms_schema import form_schema
from .patient_views import PatientOnly, _initials


def professional_summary(professional):
    user = professional.user
    return {
        'id': professional.pk,
        'full_name': user.get_full_name(),
        'first_name': user.first_name,
        'initials': _initials(user),
        'profile_picture_url': professional.profile_picture.url if professional.profile_picture else None,
        'professional_title': professional.get_professional_title_display(),
    }


def _service_groups(professional, payments):
    """The offered services by category, in the page's order ({% regroup %})."""
    groups = []
    for assignment in professional.discovery_services:
        service = assignment.service
        if not groups or groups[-1]['category'] != service.category.name:
            groups.append({'category': service.category.name, 'services': []})
        item = {'id': service.pk, 'name': service.name}
        if payments:
            item['price'] = service.price
            item['booking_fee'] = service.booking_fee
        groups[-1]['services'].append(item)
    return groups


@method_decorator(never_cache, name='dispatch')
class ProfessionalDetailView(APIView):
    """GET: what /patient/professionals/<pk>/ shows (never contact details)."""

    permission_classes = [PatientOnly]

    def get(self, request, pk):
        professional, slots, payments = professional_profile(pk)
        return Response({
            **professional_summary(professional),
            'bio': professional.bio,
            'qualification': professional.qualification,
            'years_of_experience': professional.years_of_experience,
            'district': professional.district,
            'practice_type': professional.get_practice_type_display(),
            'affiliations': [{
                'hospital': a.hospital.name,
                'facility_type': a.hospital.get_facility_type_display(),
                'district': a.hospital.district,
                'position': a.position,
                'department': a.department,
            } for a in professional.discovery_affiliations],
            'service_groups': _service_groups(professional, payments),
            # Formatted as the template does: date:"D j M", time:"H:i", date:"j F".
            'slots': [{
                'id': slot.pk,
                'date': dateformat.format(slot.date, 'D j M'),
                'long_date': dateformat.format(slot.date, 'j F'),
                'start_time': dateformat.time_format(slot.start_time, 'H:i'),
                'end_time': dateformat.time_format(slot.end_time, 'H:i'),
            } for slot in slots],
            'payments_enabled': payments,
            'booking_fee_percent': settings.BOOKING_FEE_PERCENT,
        })


@method_decorator(never_cache, name='dispatch')
class AppointmentRequestView(APIView):
    """
    GET (with ?slot= and ?service= as the old page): the booking form.
    POST (JSON, the form's fields): validate and act on it as the old page
    does. Answers {"next_url": ...} when done, or 400 with the form and its
    errors. A patient without a profile gets {"redirect": profile page},
    with the same message as the old page.
    """

    permission_classes = [PatientOnly]

    def _setup(self, request, pk):
        profile = PatientProfile.objects.filter(user=request.user).first()
        if profile is None:
            messages.info(request, 'Please complete your profile before managing appointments.')
            return None, None, Response({'redirect': reverse('patients:profile')})
        professional = get_discoverable_professional(pk)
        if professional is None:
            raise Http404('Professional not found.')
        return profile, professional, None

    def _page(self, professional, form, payments, status=200):
        return Response({
            'professional': professional_summary(professional),
            'form': form_schema(form),
            'has_open_slots': form.fields['slot'].queryset.exists(),
            'payments_enabled': payments,
            'booking_fee_percent': settings.BOOKING_FEE_PERCENT,
        }, status=status)

    def get(self, request, pk):
        profile, professional, redirect = self._setup(request, pk)
        if redirect:
            return redirect
        payments = payments_enabled()
        form = AppointmentRequestForm(
            initial=appointment_request_initial(request, profile), professional=professional, payments=payments,
        )
        return self._page(professional, form, payments)

    def post(self, request, pk):
        _profile, professional, redirect = self._setup(request, pk)
        if redirect:
            return redirect
        payments = payments_enabled()
        form = AppointmentRequestForm(request.data, professional=professional, payments=payments)
        if form.is_valid():
            next_url = submit_appointment_request(request, professional, form, payments)
            if next_url:
                return Response({'next_url': next_url})
        return self._page(professional, form, payments, status=400)


@method_decorator(never_cache, name='dispatch')
class BookingPaymentView(APIView):
    """
    GET: the booking fee waiting page, checked again every few seconds.
    Asks MakyPay for news first. When the payment is paid or has failed the
    answer has next_url, and the message waits for the page it leads to.
    """

    permission_classes = [PatientOnly]

    def get(self, request, reference):
        try:
            payment = get_patient_payment(request.user, reference)
        except BookingPayment.DoesNotExist:
            raise Http404('Payment not found.')
        state = payment_state(refresh_payment(payment))
        if state['state'] == 'paid':
            messages.success(request, state['message'])
        elif state['state'] == 'failed':
            messages.error(request, state['message'])
        slot = payment.slot
        return Response({
            **state,
            'reference': payment.display_reference,
            'professional': payment.professional.user.get_full_name(),
            'service': payment.service.name,
            'when': (f"{dateformat.format(slot.date, 'D j M Y')}, "
                     f"{dateformat.time_format(slot.start_time, 'H:i')}–{dateformat.time_format(slot.end_time, 'H:i')}"),
            'amount': payment.amount,
            'fee_percent': payment.fee_percent,
            'service_price': payment.service_price,
            'support': {'phone': settings.SUPPORT_PHONE, 'email': settings.SUPPORT_EMAIL},
        })
