"""
The patient dashboard. Every page is for signed-in patients only
(role_required) and works through the owning apps' services, so access
rules and business rules are not repeated here:

- appointments.services: listing, requesting and cancelling appointments
  (patients only ever see and change their own);
- notifications.services: listing and reading notifications (own only);
- discovery.search: which professionals patients may see, and the filters.
"""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Prefetch, Q
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from accounts.models import User
from accounts.permissions import role_required
from appointments.models import Appointment, AppointmentStatus
from appointments.services import (
    cancel_appointment,
    get_appointment,
    patient_appointments,
    request_appointment,
)
from availability.models import kampala_now
from config.presentation import category_icon
from discovery.search import get_discoverable_professional, search_professionals, with_discovery_details
from notifications.models import Notification
from notifications.services import mark_all_as_read, mark_as_read, unread_count, user_notifications
from payments.models import BookingPayment
from payments.services import (
    approval_deadline, booking_fee, get_patient_payment, payments_enabled, refresh_payment,
    start_booking_payment,
)
from services.models import HomeCareService, ServiceCategory

from accounts.forms import LanguagePreferenceForm

from .forms import (
    AppointmentRequestForm,
    CancelAppointmentForm,
    PatientAccountForm,
    PatientProfessionalSearchForm,
    PatientProfileForm,
    StyledPasswordChangeForm,
    filter_by_name,
)
from .models import PatientProfile

PROFESSIONALS_PER_PAGE = 12
NOTIFICATIONS_PER_PAGE = 20
UPCOMING_ON_DASHBOARD = 3

patient_required = role_required(User.Role.PATIENT)


# -- Helpers ------------------------------------------------------------------


def _render(request, template_name, context, active):
    """Render a dashboard page with what the sidebar and top bar need."""
    return render(request, template_name, {
        **context,
        'active_nav': active,
        'unread_notifications': unread_count(request.user),
    })


def _profile(request):
    return PatientProfile.objects.filter(user=request.user).first()


def _require_profile(request):
    """
    Appointments need a patient profile (the default visit district). An
    account created without one (e.g. in the admin) is asked to complete it.
    """
    if _profile(request) is None:
        messages.info(request, 'Please complete your profile before managing appointments.')
        return redirect('patients:profile')
    return None


def _not_started():
    """Appointments whose visit has not started yet (Kampala time)."""
    now = kampala_now()
    return Q(date__gt=now.date()) | Q(date=now.date(), start_time__gt=now.time())


def _add_errors(form, error):
    """Show a ValidationError from the services on the form fields it names."""
    if hasattr(error, 'error_dict'):
        for field, field_errors in error.message_dict.items():
            form.add_error(field if field in form.fields else None, field_errors)
    else:
        form.add_error(None, error.messages)


# -- Overview -----------------------------------------------------------------


def dashboard_overview(user, profile):
    """
    The overview's counts and next visits. Shared by the page below and the
    JSON API (api.patient_views), so both count and list exactly the same.
    """
    stats = {'upcoming': 0, 'pending': 0, 'completed': 0}
    next_visits = []
    if profile is not None:
        appointments = patient_appointments(user)
        stats = appointments.aggregate(
            upcoming=Count('pk', filter=Q(status=AppointmentStatus.ACCEPTED) & _not_started()),
            pending=Count('pk', filter=Q(status=AppointmentStatus.PENDING)),
            completed=Count('pk', filter=Q(status=AppointmentStatus.COMPLETED)),
        )
        next_visits = list(
            appointments.active().filter(_not_started())
            .order_by('date', 'start_time')[:UPCOMING_ON_DASHBOARD]
        )
    return stats, next_visits


@never_cache
@patient_required
def dashboard(request):
    profile = _profile(request)
    stats, next_visits = dashboard_overview(request.user, profile)
    return _render(request, 'patients/dashboard.html', {
        'profile': profile,
        'stats': stats,
        'next_visits': next_visits,
    }, active='overview')


# -- Find healthcare -----------------------------------------------------------


@never_cache
@patient_required
def find_healthcare(request):
    """The service catalogue from the database, each service linking to matching professionals."""
    categories = ServiceCategory.objects.active().prefetch_related(
        Prefetch('services', queryset=HomeCareService.objects.filter(is_active=True).order_by('id'),
                 to_attr='active_services'),
    )
    for category in categories:
        category.icon = category_icon(category.name)
    return _render(request, 'patients/find_healthcare.html', {'categories': categories}, active='services')


# -- Find professionals ----------------------------------------------------------


def professional_search_results(query):
    """
    Run the patient professional search for a query string (request.GET).
    Shared by the page below and the JSON API (api.patient_views), so both
    apply exactly the same form, filters, name search and page size.
    """
    # Every filter is optional, so an empty query string is valid and lists everyone eligible.
    form = PatientProfessionalSearchForm(query)
    page = None
    if form.is_valid():
        filters = form.search_filters()
        professionals = filter_by_name(search_professionals(**filters), form.name_terms())
        paginator = Paginator(
            with_discovery_details(professionals, filters['available_date']), PROFESSIONALS_PER_PAGE,
        )
        page = paginator.get_page(form.cleaned_data['page'])
    # Presentation only: how many filters in the collapsible panel are set
    # (for the badge on the Filters button), and whether one of them has an
    # error, in which case the panel starts open so the error can be seen.
    panel_filters = [name for name in PANEL_FILTERS if query.get(name, '').strip()]
    return {
        'form': form,
        'page': page,
        'filters_applied': any(v for k, v in query.items() if k != 'page'),
        'active_filter_count': len(panel_filters),
        'filters_open': any(form.errors.get(name) for name in PANEL_FILTERS),
    }


@never_cache
@patient_required
def professional_search(request):
    return _render(request, 'patients/professional_search.html',
                   professional_search_results(request.GET), active='professionals')


# Search filters shown in the collapsible panel (the name search sits outside it).
PANEL_FILTERS = ('service', 'district', 'professional_title', 'practice_type',
                 'available', 'available_date')


def professional_profile(pk):
    """
    A professional patients may discover (verified, current licence), with
    the times not started yet and whether booking payments are on (then each
    offered service carries its booking_fee). Shared with the JSON API.
    """
    professional = get_discoverable_professional(pk)
    if professional is None:
        raise Http404('Professional not found.')
    now = kampala_now()
    slots = [slot for slot in professional.discovery_slots if slot.start_datetime > now]
    payments = payments_enabled()
    if payments:
        for assignment in professional.discovery_services:
            assignment.service.booking_fee = booking_fee(assignment.service)
    return professional, slots, payments


@never_cache
@patient_required
def professional_detail(request, pk):
    """Only professionals patients may discover (verified, current licence) are shown."""
    professional, slots, payments = professional_profile(pk)
    return _render(request, 'patients/professional_detail.html', {
        'professional': professional,
        'slots': slots,
        'payments_enabled': payments,
        'booking_fee_percent': settings.BOOKING_FEE_PERCENT,
    }, active='professionals')


def appointment_request_initial(request, profile):
    """The booking form's starting values: the patient's own details, plus ?slot= and ?service=."""
    initial = {
        'address': profile.address,
        'district': profile.district,
        'contact_number': request.user.phone_number,
    }
    slot_id = request.GET.get('slot', '')
    if slot_id.isdigit():
        initial['slot'] = int(slot_id)
    service_id = request.GET.get('service', '')
    if service_id.isdigit():
        initial['service'] = int(service_id)
    return initial


def submit_appointment_request(request, professional, form, payments):
    """
    Act on a valid booking form: start the booking fee payment (payments on)
    or send the request straight away. Returns the URL to go to next, or None
    when the services refused and their errors were added to the form.
    Shared with the JSON API.
    """
    data = form.cleaned_data
    details = {
        'professional': professional,
        'slot': data['slot'],
        'service': data['service'],
        'address': data['address'],
        'district': data['district'],
        'contact_number': data['contact_number'],
        'notes': data['notes'],
    }
    try:
        if payments:
            payment = start_booking_payment(request.user, accepted_fee_terms=data['accept_fee'], **details)
        else:
            request_appointment(request.user, **details)
    except ValidationError as error:
        _add_errors(form, error)
        return None
    if payments:
        return reverse('patients:booking-payment', kwargs={'reference': payment.reference})
    messages.success(
        request,
        f'Your request has been sent to {professional.user.get_full_name()}. '
        'You will be notified when they respond.',
    )
    return f"{reverse('patients:appointments')}?status={AppointmentStatus.PENDING}"


@never_cache
@patient_required
def request_appointment_view(request, pk):
    if (response := _require_profile(request)) is not None:
        return response
    professional = get_discoverable_professional(pk)
    if professional is None:
        raise Http404('Professional not found.')

    profile = _profile(request)
    payments = payments_enabled()
    if request.method == 'POST':
        form = AppointmentRequestForm(request.POST, professional=professional, payments=payments)
        if form.is_valid():
            next_url = submit_appointment_request(request, professional, form, payments)
            if next_url:
                return redirect(next_url)
    else:
        form = AppointmentRequestForm(
            initial=appointment_request_initial(request, profile), professional=professional, payments=payments,
        )

    return _render(request, 'patients/request_appointment.html', {
        'professional': professional,
        'form': form,
        'payments_enabled': payments,
        'booking_fee_percent': settings.BOOKING_FEE_PERCENT,
    }, active='professionals')


def payment_state(payment):
    """What the waiting page shows for a payment, in words for patients, and where to go next."""
    name = payment.professional.user.get_full_name()
    amount = f'UGX {payment.amount:,}'
    if payment.status == BookingPayment.Status.PROCESSING:
        seconds_left = max(0, int((approval_deadline(payment) - timezone.now()).total_seconds()))
        if payment.provider_status == 'sandbox':
            return {'state': 'waiting', 'seconds_left': seconds_left, 'message': (
                f'Test mode: a payment of {amount} from {payment.phone_number} is being simulated. '
                'No prompt is sent and no money moves; it will be approved automatically in a few seconds.'
            )}
        return {'state': 'waiting', 'seconds_left': seconds_left, 'message': (
            f'A payment request for {amount} has been sent to {payment.phone_number}. '
            'Check your phone and enter your mobile money PIN to approve it.'
        )}
    if payment.status == BookingPayment.Status.COMPLETED and payment.appointment_id:
        return {
            'state': 'paid',
            'message': (
                f'Payment of {amount} received (reference {payment.display_reference}). '
                f'Your request has been sent to {name}.'
            ),
            'next_url': f"{reverse('patients:appointments')}?status={AppointmentStatus.PENDING}",
        }
    if payment.status == BookingPayment.Status.COMPLETED:
        return {'state': 'paid_unbooked', 'message': (
            f'We received your payment of {amount}, but the appointment could not be made because '
            'the time was booked by someone else first. Our team has been alerted and will contact you. '
            f'Your payment reference is {payment.display_reference}.'
        )}
    # Not approved within the time limit, declined, cancelled or failed:
    # back to the booking form, with the patient's choices kept, to try again.
    return {
        'state': 'failed',
        'message': 'Payment failed, so your booking was not made. Please try again.',
        'next_url': (
            f"{reverse('patients:request-appointment', args=[payment.professional_id])}"
            f'?slot={payment.slot_id}&service={payment.service_id}'
        ),
    }


@never_cache
@patient_required
def booking_payment(request, reference):
    """Waiting page: the patient approves the booking fee on their phone."""
    try:
        payment = get_patient_payment(request.user, reference)
    except BookingPayment.DoesNotExist:
        raise Http404('Payment not found.')
    payment = refresh_payment(payment)
    state = payment_state(payment)
    if state['state'] == 'paid':
        messages.success(request, state['message'])
        return redirect(state['next_url'])
    if state['state'] == 'failed':
        messages.error(request, state['message'])
        return redirect(state['next_url'])
    return _render(request, 'patients/booking_payment.html', {
        'payment': payment,
        'payment_state': state,
    }, active='professionals')


@never_cache
@patient_required
def booking_payment_status(request, reference):
    """JSON for the waiting page, which checks every few seconds."""
    try:
        payment = get_patient_payment(request.user, reference)
    except BookingPayment.DoesNotExist:
        raise Http404('Payment not found.')
    state = payment_state(refresh_payment(payment))
    # The page follows next_url; the message is shown on the page it lands on.
    if state['state'] == 'paid':
        messages.success(request, state['message'])
    elif state['state'] == 'failed':
        messages.error(request, state['message'])
    return JsonResponse(state)


# -- Appointments ------------------------------------------------------------------


STATUS_TABS = [('', 'All')] + list(AppointmentStatus.choices)


@never_cache
@patient_required
def appointments(request):
    if (response := _require_profile(request)) is not None:
        return response
    status = request.GET.get('status', '')
    if status not in AppointmentStatus.values:
        status = ''
    mine = patient_appointments(request.user)
    # order_by() clears the model's default ordering so the GROUP BY is by status only.
    counts = {row['status']: row['n'] for row in mine.order_by().values('status').annotate(n=Count('pk'))}
    tabs = [
        {'value': value, 'label': label,
         'count': sum(counts.values()) if not value else counts.get(value, 0)}
        for value, label in STATUS_TABS
    ]
    listed = patient_appointments(request.user, status=status or None).order_by('-date', '-start_time')
    return _render(request, 'patients/appointments.html', {
        'appointments': listed,
        'tabs': tabs,
        'status': status,
        'cancel_form': CancelAppointmentForm(),
    }, active='appointments')


@require_POST
@patient_required
def cancel_appointment_view(request, pk):
    try:
        appointment = get_appointment(request.user, pk)  # only the patient's own
    except Appointment.DoesNotExist:
        raise Http404('Appointment not found.')
    form = CancelAppointmentForm(request.POST)
    if not form.is_valid():
        messages.error(request, 'The cancellation reason is too long (1000 characters at most).')
    else:
        try:
            cancel_appointment(request.user, appointment, reason=form.cleaned_data['reason'])
        except (ValidationError, PermissionDenied, Appointment.DoesNotExist) as error:
            messages.error(request, ' '.join(getattr(error, 'messages', [])) or 'This appointment cannot be cancelled.')
        else:
            messages.success(request, 'Your appointment has been cancelled.')
    return redirect(_safe_return(request, reverse('patients:appointments')))


def _safe_return(request, default):
    """Return to the list the form was on (only our own appointments URLs)."""
    target = request.POST.get('next', '')
    appointments_url = reverse('patients:appointments')
    if target == appointments_url or target.startswith(appointments_url + '?status='):
        return target
    return default


# -- Notifications -----------------------------------------------------------------


@never_cache
@patient_required
def notifications(request):
    show_unread = request.GET.get('show') == 'unread'
    listed = user_notifications(request.user, unread_only=show_unread)
    page = Paginator(listed, NOTIFICATIONS_PER_PAGE).get_page(request.GET.get('page'))
    return _render(request, 'patients/notifications.html', {
        'page': page,
        'show_unread': show_unread,
    }, active='notifications')


@require_POST
@patient_required
def notification_read(request, pk):
    try:
        mark_as_read(request.user, pk)  # only the patient's own
    except Notification.DoesNotExist:
        raise Http404('Notification not found.')
    return redirect(_notifications_return(request))


@require_POST
@patient_required
def notifications_read_all(request):
    changed = mark_all_as_read(request.user)
    if changed:
        messages.success(request, f'{changed} notification{"s" if changed != 1 else ""} marked as read.')
    return redirect(_notifications_return(request))


def _notifications_return(request):
    url = reverse('patients:notifications')
    return f'{url}?show=unread' if request.POST.get('show') == 'unread' else url


# -- Profile ---------------------------------------------------------------------------


@never_cache
@patient_required
def profile(request):
    patient_profile = _profile(request) or PatientProfile(user=request.user)
    if request.method == 'POST':
        account_form = PatientAccountForm(request.POST, instance=request.user)
        profile_form = PatientProfileForm(request.POST, instance=patient_profile)
        if all([account_form.is_valid(), profile_form.is_valid()]):
            with transaction.atomic():
                account_form.save()
                profile_form.save()
            messages.success(request, 'Your profile has been updated.')
            return redirect('patients:profile')
    else:
        account_form = PatientAccountForm(instance=request.user)
        profile_form = PatientProfileForm(instance=patient_profile)
    return _render(request, 'patients/profile.html', {
        'account_form': account_form,
        'profile_form': profile_form,
        'language_form': LanguagePreferenceForm(instance=request.user),
    }, active='profile')


@sensitive_post_parameters('old_password', 'new_password1', 'new_password2')
@never_cache
@patient_required
def change_password(request):
    if request.method == 'POST':
        form = StyledPasswordChangeForm(request.user, request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)  # stay signed in on this device
            messages.success(request, 'Your password has been changed.')
            return redirect('patients:profile')
    else:
        form = StyledPasswordChangeForm(request.user)
    return _render(request, 'patients/change_password.html', {'form': form}, active='profile')
