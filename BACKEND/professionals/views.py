"""
The healthcare professional dashboard. Every page is for signed-in
healthcare professionals only (role_required) and works through the owning
apps' services, so access rules and business rules are not repeated here:

- verification.services: whether the professional is currently verified;
- discovery.search: whether patients can find them;
- services.selection: choosing the services they offer;
- availability.services: their own availability slots;
- appointments.services: their own appointments and the actions on them
  (accept, reject, cancel, complete, with the locking and checks there);
- notifications.services: their own notifications;
- hospitals.services: requesting a hospital affiliation for themselves.

Professionals can never change their verification status or approve or
reject their own hospital affiliations; both are administrator actions.
"""

from dataclasses import dataclass

from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Prefetch, Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from accounts.forms import StyledPasswordChangeForm
from accounts.models import User
from accounts.permissions import role_required
from appointments.models import SLOT_HOLDING_STATUSES, Appointment, AppointmentStatus
from appointments.services import (
    accept_appointment,
    complete_appointment,
    get_appointment,
    professional_appointments,
    professional_cancel_appointment,
    reject_appointment,
)
from availability.models import AvailabilitySlot, kampala_now
from availability.services import create_slot, delete_slot, my_slots, set_slot_availability, update_slot
from config.presentation import category_icon
from discovery.search import eligible_professionals
from hospitals.services import request_affiliation
from notifications.models import Notification
from notifications.services import mark_all_as_read, mark_as_read, unread_count, user_notifications
from services.models import ServiceCategory
from services.selection import selectable_services, selected_service_ids, set_professional_services
from verification.models import FINAL_STATUSES, OPEN_STATUSES, VerificationStatus
from verification.services import get_current_verification

from accounts.forms import LanguagePreferenceForm

from .forms import (
    AffiliationRequestForm,
    AvailabilitySlotForm,
    ProfessionalCancelForm,
    ProfessionalContactForm,
    ProfessionalProfileForm,
    ServiceSelectionForm,
)
from .models import ProfessionalProfile

ON_DASHBOARD = 5
SLOTS_PER_PAGE = 20
NOTIFICATIONS_PER_PAGE = 20

professional_required = role_required(User.Role.HEALTHCARE_PROFESSIONAL)


# -- Verification summary -------------------------------------------------------


@dataclass(frozen=True)
class VerificationState:
    """What the professional is told about their verification (never reviewers' notes)."""

    status: str              # 'verified', 'pending', 'rejected' or 'expired'
    label: str
    under_review: bool = False
    recheck_pending: bool = False  # expired, and a new check is already waiting
    licence_expiry_date: object = None

    @property
    def is_verified(self):
        return self.status == 'verified'


def verification_state(profile):
    """
    Pending verification, Verified, Rejected or Expired, for the registration
    details on the profile today. "Verified" comes only from
    verification.services (a current, unexpired Verified record).
    """
    current = get_current_verification(profile)
    if current is not None:
        return VerificationState('verified', 'Verified', licence_expiry_date=current.licence_expiry_date)

    records = profile.verification_records.filter(
        registration_number=profile.registration_number,
        professional_council=profile.professional_council,
    ).order_by('-created_at', '-pk')
    latest = records.first()
    last_decision = records.filter(status__in=FINAL_STATUSES).first()
    # A Verified record that no longer counts means its licence date has passed.
    lapsed = last_decision is not None and last_decision.status in (
        VerificationStatus.EXPIRED, VerificationStatus.VERIFIED,
    )

    if latest is None:
        return VerificationState('pending', 'Pending verification')
    if latest.status in OPEN_STATUSES:
        if lapsed:
            return VerificationState('expired', 'Expired', recheck_pending=True)
        return VerificationState(
            'pending', 'Pending verification',
            under_review=latest.status == VerificationStatus.UNDER_REVIEW,
        )
    if latest.status == VerificationStatus.REJECTED:
        return VerificationState('rejected', 'Rejected')
    return VerificationState('expired', 'Expired')


def booking_readiness(profile, state):
    """
    What patients need before they can find and book this professional.
    `visible` uses the same rule as patient search (discovery.search).
    """
    has_services = bool(selected_service_ids(profile))
    has_open_slots = AvailabilitySlot.objects.open().filter(professional=profile).exists()
    visible = eligible_professionals().filter(pk=profile.pk).exists()
    return {
        'verified': state.is_verified,
        'has_services': has_services,
        'has_open_slots': has_open_slots,
        'visible': visible,
        'bookable': visible and has_open_slots,
    }


# -- Helpers ------------------------------------------------------------------------


def _profile(request):
    return ProfessionalProfile.objects.filter(user=request.user).first()


def _render(request, template_name, context, active):
    """Render a dashboard page with what the sidebar and top bar need."""
    profile = context.get('profile', None) or _profile(request)
    pending = 0
    if profile is not None:
        pending = professional_appointments(request.user, status=AppointmentStatus.PENDING).count()
    return render(request, template_name, {
        **context,
        'profile': profile,
        'active_nav': active,
        'unread_notifications': unread_count(request.user),
        'pending_requests': pending,
    })


def _require_profile(request):
    """
    Every professional registers with a profile. An account created without
    one (e.g. in the admin) cannot manage a practice until an administrator
    adds it, because the registration details must be verified.
    """
    if _profile(request) is None:
        messages.info(
            request,
            'Your professional profile has not been set up yet. Please contact an EasyDoctor administrator.',
        )
        return redirect('professionals:dashboard')
    return None


def _not_started():
    now = kampala_now()
    return Q(date__gt=now.date()) | Q(date=now.date(), start_time__gt=now.time())


def _mark_started(appointments):
    """List the appointments, noting which visit times have started (Kampala time)."""
    now = kampala_now()
    listed = list(appointments)
    for appointment in listed:
        appointment.has_started = appointment.start_datetime <= now
    return listed


def _add_errors(form, error):
    """Show a ValidationError from the services on the form fields it names."""
    if hasattr(error, 'error_dict'):
        for field, field_errors in error.message_dict.items():
            form.add_error(field if field in form.fields else None, field_errors)
    else:
        form.add_error(None, error.messages)


def _error_text(error, default):
    return ' '.join(getattr(error, 'messages', [])) or default


def _safe_return(request, url_name, also=()):
    """
    Go back to the page the form was on: the list page (with its query
    string) or one of the `also` pages. Anything else, such as an outside
    address, falls back to the list page.
    """
    base = reverse(url_name)
    target = request.POST.get('next', '')
    if target == base or (target.startswith(base + '?') and '//' not in target):
        return target
    if target in {reverse(name) for name in also}:
        return target
    return base


# -- Overview -----------------------------------------------------------------------


@never_cache
@professional_required
def dashboard(request):
    profile = _profile(request)
    context = {'profile': profile}
    if profile is not None:
        state = verification_state(profile)
        appointments = professional_appointments(request.user)
        recent_requests = _mark_started(
            appointments.filter(status=AppointmentStatus.PENDING).order_by('-created_at')[:ON_DASHBOARD]
        )
        upcoming_visits = _mark_started(
            appointments.filter(_not_started(), status=AppointmentStatus.ACCEPTED)
            .order_by('date', 'start_time')[:ON_DASHBOARD]
        )
        context.update({
            'verification': state,
            'readiness': booking_readiness(profile, state),
            'stats': appointments.aggregate(
                pending=Count('pk', filter=Q(status=AppointmentStatus.PENDING)),
                accepted=Count('pk', filter=Q(status=AppointmentStatus.ACCEPTED)),
                upcoming=Count('pk', filter=Q(status=AppointmentStatus.ACCEPTED) & _not_started()),
            ),
            'recent_requests': recent_requests,
            'upcoming_visits': upcoming_visits,
        })
    return _render(request, 'professionals/dashboard.html', context, active='overview')


# -- Profile ---------------------------------------------------------------------------


@never_cache
@professional_required
def profile(request):
    if (response := _require_profile(request)) is not None:
        return response
    professional = _profile(request)
    if request.method == 'POST':
        contact_form = ProfessionalContactForm(request.POST, instance=request.user)
        profile_form = ProfessionalProfileForm(request.POST, request.FILES, instance=professional)
        if all([contact_form.is_valid(), profile_form.is_valid()]):
            with transaction.atomic():
                contact_form.save()
                profile_form.save()
            messages.success(request, 'Your profile has been updated.')
            return redirect('professionals:profile')
        # Keep showing the saved photo, not a rejected upload.
        professional.refresh_from_db()
    else:
        contact_form = ProfessionalContactForm(instance=request.user)
        profile_form = ProfessionalProfileForm(instance=professional)
    return _render(request, 'professionals/profile.html', {
        'profile': professional,
        'verification': verification_state(professional),
        'contact_form': contact_form,
        'profile_form': profile_form,
        'language_form': LanguagePreferenceForm(instance=request.user),
    }, active='profile')


@sensitive_post_parameters('old_password', 'new_password1', 'new_password2')
@never_cache
@professional_required
def change_password(request):
    if request.method == 'POST':
        form = StyledPasswordChangeForm(request.user, request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)  # stay signed in on this device
            messages.success(request, 'Your password has been changed.')
            return redirect('professionals:profile' if _profile(request) else 'professionals:dashboard')
    else:
        form = StyledPasswordChangeForm(request.user)
    return _render(request, 'professionals/change_password.html', {'form': form}, active='profile')


# -- Services ----------------------------------------------------------------------------


@never_cache
@professional_required
def services(request):
    if (response := _require_profile(request)) is not None:
        return response
    professional = _profile(request)

    if request.method == 'POST':
        form = ServiceSelectionForm(request.POST)
        if form.is_valid():
            try:
                added, removed = set_professional_services(professional, form.cleaned_data['services'])
            except ValidationError as error:
                _add_errors(form, error)
            else:
                if added or removed:
                    messages.success(request, _services_message(added, removed))
                else:
                    messages.info(request, 'No changes were made to your services.')
                return redirect('professionals:services')
        selected = {int(pk) for pk in request.POST.getlist('services') if pk.isdigit()}
    else:
        form = ServiceSelectionForm()
        selected = selected_service_ids(professional)

    # The nine catalogue categories with their selectable services, in catalogue order.
    by_category = {}
    for service in selectable_services():
        by_category.setdefault(service.category_id, []).append(service)
    categories = []
    for category in ServiceCategory.objects.active():
        category_services = by_category.get(category.pk, [])
        if category_services:
            categories.append({
                'category': category,
                'icon': category_icon(category.name),
                'services': category_services,
                'selected_count': sum(1 for s in category_services if s.pk in selected),
            })
    offered = selected_service_ids(professional)  # what is saved, even after a failed POST
    current = [s for c in categories for s in c['services'] if s.pk in offered]
    return _render(request, 'professionals/services.html', {
        'form': form,
        'categories': categories,
        'selected': selected,
        'current_services': current,
    }, active='services')


def _services_message(added, removed):
    parts = []
    if added:
        parts.append(f'{added} service{"s" if added != 1 else ""} added')
    if removed:
        parts.append(f'{removed} service{"s" if removed != 1 else ""} removed')
    return 'Your services have been updated: ' + ' and '.join(parts) + '.'


@require_POST
@professional_required
def remove_service(request, pk):
    if (response := _require_profile(request)) is not None:
        return response
    professional = _profile(request)
    current = selected_service_ids(professional)
    if pk not in current:
        raise Http404('You do not offer this service.')
    try:
        set_professional_services(professional, current - {pk})
    except ValidationError as error:
        messages.error(request, _error_text(error, 'This service could not be removed.'))
    else:
        messages.success(request, 'The service has been removed from your profile.')
    return redirect('professionals:services')


# -- Availability ---------------------------------------------------------------------------


AVAILABILITY_VIEWS = [
    ('upcoming', 'Upcoming'),
    ('past', 'Past'),
    ('history', 'With appointments'),
]


def _with_appointments(slots):
    """Attach each slot's appointments, newest first, as slot.history."""
    return slots.prefetch_related(Prefetch(
        'appointments',
        queryset=Appointment.objects.select_related('patient__user', 'service').order_by('-created_at'),
        to_attr='history',
    ))


def _describe(slots):
    now = kampala_now()
    for slot in slots:
        slot.holding = next((a for a in slot.history if a.status in SLOT_HOLDING_STATUSES), None)
        slot.ended = slot.end_datetime <= now
    return slots


@never_cache
@professional_required
def availability(request):
    if (response := _require_profile(request)) is not None:
        return response

    if request.method == 'POST':
        form = AvailabilitySlotForm(request.POST)
        if form.is_valid():
            try:
                slot = create_slot(request.user, **form.slot_values())
            except ValidationError as error:
                _add_errors(form, error)
            else:
                messages.success(
                    request,
                    f'Slot added for {slot.date:%A %d %B %Y}, {slot.start_time:%H:%M}–{slot.end_time:%H:%M}.',
                )
                return redirect('professionals:availability')
    else:
        form = AvailabilitySlotForm()

    show = request.GET.get('show', 'upcoming')
    if show not in dict(AVAILABILITY_VIEWS):
        show = 'upcoming'
    mine = my_slots(request.user)
    counts = {
        'upcoming': mine.upcoming().count(),
        'past': mine.past().count(),
        'history': mine.filter(appointments__isnull=False).distinct().count(),
    }
    if show == 'upcoming':
        listed = mine.upcoming().order_by('date', 'start_time')
    elif show == 'past':
        listed = mine.past().order_by('-date', '-start_time')
    else:
        listed = mine.filter(appointments__isnull=False).distinct().order_by('-date', '-start_time')
    page = Paginator(_with_appointments(listed), SLOTS_PER_PAGE).get_page(request.GET.get('page'))
    _describe(page.object_list)

    return _render(request, 'professionals/availability.html', {
        'form': form,
        'page': page,
        'show': show,
        'tabs': [{'value': v, 'label': label, 'count': counts[v]} for v, label in AVAILABILITY_VIEWS],
        'today': kampala_now().date(),
    }, active='availability')


def _own_slot(request, pk):
    """One of the professional's own slots; anyone else's is not found."""
    try:
        return _with_appointments(my_slots(request.user)).get(pk=pk)
    except AvailabilitySlot.DoesNotExist:
        raise Http404('Slot not found.')


@never_cache
@professional_required
def edit_slot(request, pk):
    if (response := _require_profile(request)) is not None:
        return response
    slot = _describe([_own_slot(request, pk)])[0]
    lock_times = slot.holding is not None
    initial = {'date': slot.date, 'start_time': slot.start_time,
               'end_time': slot.end_time, 'is_available': slot.is_available}

    if request.method == 'POST':
        form = AvailabilitySlotForm(request.POST, initial=initial, editing=True, lock_times=lock_times)
        if form.is_valid():
            try:
                update_slot(request.user, slot, **form.slot_values())
            except ValidationError as error:
                _add_errors(form, error)
            else:
                messages.success(request, 'The slot has been updated.')
                return redirect('professionals:availability')
    else:
        form = AvailabilitySlotForm(initial=initial, editing=True, lock_times=lock_times)

    return _render(request, 'professionals/slot_edit.html', {
        'slot': slot,
        'form': form,
    }, active='availability')


@require_POST
@professional_required
def toggle_slot(request, pk):
    slot = _own_slot(request, pk)
    make_available = not slot.is_available
    try:
        set_slot_availability(request.user, slot, make_available)
    except ValidationError as error:
        messages.error(request, _error_text(error, 'This slot could not be changed.'))
    else:
        if make_available:
            messages.success(request, 'The slot is available to patients again.')
        else:
            messages.success(
                request,
                'The slot has been marked unavailable. Any appointment already made for it is not affected.',
            )
    return redirect(_safe_return(request, 'professionals:availability'))


@require_POST
@professional_required
def remove_slot(request, pk):
    slot = _own_slot(request, pk)
    try:
        delete_slot(request.user, slot)  # refused for slots with appointment history
    except ValidationError as error:
        messages.error(request, _error_text(error, 'This slot could not be removed.'))
    else:
        messages.success(request, 'The slot has been removed.')
    return redirect(_safe_return(request, 'professionals:availability'))


# -- Appointments ---------------------------------------------------------------------------


STATUS_TABS = list(AppointmentStatus.choices)


@never_cache
@professional_required
def appointments(request):
    if (response := _require_profile(request)) is not None:
        return response
    status = request.GET.get('status', AppointmentStatus.PENDING)
    if status not in AppointmentStatus.values:
        status = AppointmentStatus.PENDING
    mine = professional_appointments(request.user)
    # order_by() clears the model's default ordering so the GROUP BY is by status only.
    counts = {row['status']: row['n'] for row in mine.order_by().values('status').annotate(n=Count('pk'))}
    tabs = [{'value': value, 'label': label, 'count': counts.get(value, 0)} for value, label in STATUS_TABS]

    listed = professional_appointments(request.user, status=status)
    if status in (AppointmentStatus.PENDING, AppointmentStatus.ACCEPTED):
        listed = listed.order_by('date', 'start_time')  # soonest first
    else:
        listed = listed.order_by('-date', '-start_time')
    listed = _mark_started(listed)

    profile = _profile(request)
    return _render(request, 'professionals/appointments.html', {
        'profile': profile,
        'appointments': listed,
        'tabs': tabs,
        'status': status,
        'verification': verification_state(profile),
    }, active='appointments')


def _own_appointment(request, pk):
    try:
        return get_appointment(request.user, pk)  # only the professional's own
    except Appointment.DoesNotExist:
        raise Http404('Appointment not found.')


def _appointment_action(request, pk, action, success_message):
    appointment = _own_appointment(request, pk)
    try:
        action(request.user, appointment)
    except (ValidationError, PermissionDenied, Appointment.DoesNotExist) as error:
        messages.error(request, _error_text(error, 'This appointment could not be updated.'))
    else:
        messages.success(request, success_message(appointment))
    return redirect(_safe_return(request, 'professionals:appointments', also=['professionals:dashboard']))


def _patient_name(appointment):
    return appointment.patient.user.get_full_name()


@require_POST
@professional_required
def accept(request, pk):
    return _appointment_action(
        request, pk, accept_appointment,
        lambda a: f'You accepted the visit with {_patient_name(a)}. The patient has been notified.',
    )


@require_POST
@professional_required
def reject(request, pk):
    return _appointment_action(
        request, pk, reject_appointment,
        lambda a: f'You declined the request from {_patient_name(a)}. The patient has been notified.',
    )


@require_POST
@professional_required
def complete(request, pk):
    return _appointment_action(
        request, pk, complete_appointment,
        lambda a: f'The visit with {_patient_name(a)} has been marked as completed.',
    )


@require_POST
@professional_required
def cancel(request, pk):
    appointment = _own_appointment(request, pk)
    form = ProfessionalCancelForm(request.POST)
    if not form.is_valid():
        messages.error(request, ' '.join(e for errors in form.errors.values() for e in errors))
    else:
        try:
            professional_cancel_appointment(request.user, appointment, form.cleaned_data['reason'])
        except (ValidationError, PermissionDenied, Appointment.DoesNotExist) as error:
            messages.error(request, _error_text(error, 'This appointment could not be cancelled.'))
        else:
            messages.success(
                request, f'The appointment with {_patient_name(appointment)} has been cancelled. '
                'The patient has been notified.',
            )
    return redirect(_safe_return(request, 'professionals:appointments', also=['professionals:dashboard']))


# -- Notifications -----------------------------------------------------------------------------


@never_cache
@professional_required
def notifications(request):
    show_unread = request.GET.get('show') == 'unread'
    listed = user_notifications(request.user, unread_only=show_unread)
    page = Paginator(listed, NOTIFICATIONS_PER_PAGE).get_page(request.GET.get('page'))
    return _render(request, 'professionals/notifications.html', {
        'page': page,
        'show_unread': show_unread,
    }, active='notifications')


@require_POST
@professional_required
def notification_read(request, pk):
    try:
        mark_as_read(request.user, pk)  # only the professional's own
    except Notification.DoesNotExist:
        raise Http404('Notification not found.')
    return redirect(_notifications_return(request))


@require_POST
@professional_required
def notifications_read_all(request):
    changed = mark_all_as_read(request.user)
    if changed:
        messages.success(request, f'{changed} notification{"s" if changed != 1 else ""} marked as read.')
    return redirect(_notifications_return(request))


def _notifications_return(request):
    url = reverse('professionals:notifications')
    return f'{url}?show=unread' if request.POST.get('show') == 'unread' else url


# -- Hospital affiliations ----------------------------------------------------------------------


@never_cache
@professional_required
def affiliations(request):
    """
    The professional's own affiliations, and a form to request a new one.
    A request always starts as Pending; only administrators approve or
    reject it (hospitals.services.request_affiliation).
    """
    if (response := _require_profile(request)) is not None:
        return response
    professional = _profile(request)

    if request.method == 'POST':
        form = AffiliationRequestForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            try:
                affiliation = request_affiliation(
                    request.user, hospital=data['hospital'], position=data['position'],
                    department=data['department'], start_date=data['start_date'],
                )
            except ValidationError as error:
                _add_errors(form, error)
            else:
                messages.success(
                    request,
                    f'Your affiliation request with {affiliation.hospital.name} was sent. '
                    'EasyDoctor will review it.',
                )
                return redirect('professionals:affiliations')
    else:
        form = AffiliationRequestForm()

    listed = professional.hospital_affiliations.select_related('hospital').order_by('-start_date', 'hospital__name')
    return _render(request, 'professionals/affiliations.html', {
        'profile': professional,
        'affiliations': listed,
        'form': form,
    }, active='affiliations')
