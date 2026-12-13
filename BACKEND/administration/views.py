"""
The EasyDoctor administrator dashboard.

Every page is for administrators only (see access.py) and every change goes
through the owning app's model methods or services, so business rules live
in one place and are not repeated here:

- accounts: activating / deactivating accounts (nothing is ever deleted);
- verification: ProfessionalVerification.record_decision() and
  verification.services (manual checks on the official portal only);
- hospitals: Hospital / HospitalAffiliation approve() and reject();
- services: activating or deactivating catalogue categories and services;
- appointments: appointments.services.administrator_cancel_appointment();
- notifications: read-only.

Each change is written to Django's admin log with the administrator who made it.
"""

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import CharField, Count, Prefetch, Q
from django.db.models.functions import Cast
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST, require_safe

from accounts.models import User
from appointments.models import ACTIVE_STATUSES, Appointment, AppointmentStatus, CancelledBy
from appointments.services import ADMIN_CANCELLATION_LOG_PREFIX, administrator_cancel_appointment
from hospitals.models import ApprovalStatus, Hospital, HospitalAffiliation
from notifications.models import Notification
from payments.models import BookingPayment, PaymentStatus
from professionals.models import ProfessionalProfile
from professionals.views import verification_state
from services.models import HomeCareService, ServiceCategory
from verification.models import OFFICIAL_PORTAL_URL, OPEN_STATUSES, ProfessionalVerification, VerificationStatus
from verification.services import is_professional_verified, request_verification

from . import audit, stats
from .access import ACTION_PERMISSIONS, administrator_required, allowed_actions, allowed_sections, check_action
from .forms import (
    AffiliationFilterForm,
    AppointmentFilterForm,
    CancelAppointmentForm,
    HospitalFilterForm,
    NotificationFilterForm,
    UserFilterForm,
    VerificationDecisionForm,
    VerificationFilterForm,
    PaymentFilterForm,
)

PER_PAGE = 25
ON_OVERVIEW = 5


# -- Helpers ----------------------------------------------------------------------


def _render(request, template, active_nav, context=None):
    context = dict(context or {})
    context.update({
        'active_nav': active_nav,
        'sections': allowed_sections(request.user),
        'can': allowed_actions(request.user),
        'badges': pending_badges(),
        'portal_url': OFFICIAL_PORTAL_URL,
    })
    return render(request, template, context)


def pending_badges():
    """Pending work counts for the sidebar badges (also used by the JSON API)."""
    return {
        'verification': ProfessionalVerification.objects.open().count(),
        'hospitals': (Hospital.objects.filter(status=ApprovalStatus.PENDING).count()
                      + HospitalAffiliation.objects.filter(status=ApprovalStatus.PENDING).count()),
        'appointments': Appointment.objects.filter(status=AppointmentStatus.PENDING).count(),
        'payments': BookingPayment.objects.filter(
            status=PaymentStatus.COMPLETED, appointment__isnull=True,
        ).count(),
    }


def _paginate(request, queryset):
    return Paginator(queryset, PER_PAGE).get_page(request.GET.get('page'))


def _search(queryset, text, fields):
    """Keep rows where every word of `text` appears in at least one of `fields`."""
    for term in (text or '').split():
        condition = Q()
        for field in fields:
            condition |= Q(**{f'{field}__icontains': term})
        queryset = queryset.filter(condition)
    return queryset


def _redirect_back(request, default):
    target = request.POST.get('next', '')
    if target and url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure()):
        return redirect(target)
    return redirect(default)


def _error_text(error):
    return ' '.join(error.messages)


USER_NAME_FIELDS = ('first_name', 'last_name', 'email')


def _prefixed(prefix, fields=USER_NAME_FIELDS):
    return [f'{prefix}__{field}' for field in fields]


# -- Overview --------------------------------------------------------------------


@administrator_required()
def dashboard(request):
    sections = allowed_sections(request.user)
    context = {
        'stats': stats.overview(),
        'appointment_statuses': stats.appointment_status_summary(),
        'appointments_by_month': stats.monthly_counts(Appointment.objects.all(), 'created_at', months=6),
    }
    if sections['verification']:
        context['awaiting'] = (
            ProfessionalVerification.objects.open()
            .select_related('professional__user').order_by('created_at')[:ON_OVERVIEW]
        )
    if sections['hospitals']:
        context['pending_hospitals'] = (
            Hospital.objects.filter(status=ApprovalStatus.PENDING).order_by('created_at')[:ON_OVERVIEW]
        )
    if sections['affiliations']:
        context['pending_affiliations'] = (
            HospitalAffiliation.objects.filter(status=ApprovalStatus.PENDING)
            .select_related('hospital', 'professional__user').order_by('created_at')[:ON_OVERVIEW]
        )
    return _render(request, 'administration/dashboard.html', 'overview', context)


# -- Users -------------------------------------------------------------------------


@administrator_required('users')
def users(request):
    form = UserFilterForm(request.GET)
    queryset = User.objects.select_related('patient_profile', 'professional_profile').order_by('-date_joined', '-pk')
    queryset = _search(queryset, form.value('q'), USER_NAME_FIELDS + ('phone_number',))
    if role := form.value('role'):
        queryset = queryset.filter(role=role)
    if status := form.value('status'):
        queryset = queryset.filter(is_active=(status == 'active'))
    role_counts = dict(User.objects.values_list('role').annotate(n=Count('pk')).values_list('role', 'n'))
    return _render(request, 'administration/users.html', 'users', {
        'form': form,
        'page_obj': _paginate(request, queryset),
        'role_counts': [(label, role_counts.get(value, 0)) for value, label in User.Role.choices],
    })


def _can_change_status(acting_user, target):
    """Administrators never deactivate themselves; only superusers change superusers."""
    if target.pk == acting_user.pk:
        return False
    if target.is_superuser and not acting_user.is_superuser:
        return False
    return acting_user.has_perm('accounts.change_user')


@administrator_required('users')
def user_detail(request, pk):
    account = get_object_or_404(
        User.objects.select_related('patient_profile', 'professional_profile'), pk=pk,
    )
    context = {
        'account': account,
        'can_change_status': _can_change_status(request.user, account),
        'history': audit.history(account)[:20],
    }
    patient = getattr(account, 'patient_profile', None)
    professional = getattr(account, 'professional_profile', None)
    if patient:
        appointments = patient.appointments.all()
        context['patient'] = patient
    elif professional:
        appointments = professional.appointments.all()
        context.update({
            'professional': professional,
            'verification': verification_state(professional),
            'latest_check': professional.verification_records.order_by('-created_at', '-pk').first(),
            'affiliations': professional.hospital_affiliations.select_related('hospital'),
            'services_offered': professional.service_assignments.select_related('service__category'),
        })
    else:
        appointments = Appointment.objects.none()
    context['appointment_counts'] = stats.choice_counts(appointments, 'status', AppointmentStatus.choices)
    context['recent_appointments'] = appointments.select_related(
        'service', 'patient__user', 'professional__user',
    ).order_by('-date', '-start_time')[:ON_OVERVIEW]
    return _render(request, 'administration/user_detail.html', 'users', context)


@require_POST
@administrator_required('users')
def user_set_active(request, pk):
    check_action(request.user, 'change_user_status')
    account = get_object_or_404(User, pk=pk)
    if not _can_change_status(request.user, account):
        raise PermissionDenied
    active = request.POST.get('active') == '1'
    if account.is_active != active:
        with transaction.atomic():
            account.is_active = active
            account.save(update_fields=['is_active', 'updated_at'])
            audit.record(request.user, account, 'Activated account.' if active else 'Deactivated account.')
        messages.success(request, f'{account.get_full_name()} has been {"activated" if active else "deactivated"}.')
    return redirect('administration:user-detail', pk=account.pk)


# -- Professional verification -------------------------------------------------------

VERIFICATION_TABS = (
    ('awaiting', 'Awaiting verification', Q(status__in=OPEN_STATUSES)),
    ('verified', 'Verified', Q(status=VerificationStatus.VERIFIED)),
    ('rejected', 'Rejected', Q(status=VerificationStatus.REJECTED)),
    ('expired', 'Expired', Q(status=VerificationStatus.EXPIRED)),
    ('all', 'All records', Q()),
)


@administrator_required('verification')
def verifications(request):
    form = VerificationFilterForm(request.GET)
    tab = request.GET.get('tab', 'awaiting')
    if tab not in {key for key, _, _ in VERIFICATION_TABS}:
        tab = 'awaiting'
    base = ProfessionalVerification.objects.select_related('professional__user', 'checked_by')
    base = _search(base, form.value('q'), _prefixed('professional__user') + ['registration_number'])
    if council := form.value('council'):
        base = base.filter(professional_council=council)

    tabs = [
        {'key': key, 'label': label, 'count': base.filter(condition).count()}
        for key, label, condition in VERIFICATION_TABS
    ]
    condition = dict((key, cond) for key, _, cond in VERIFICATION_TABS)[tab]
    # The queue is worked oldest first; decided records newest first.
    ordering = ('created_at', 'pk') if tab == 'awaiting' else ('-created_at', '-pk')
    return _render(request, 'administration/verifications.html', 'verification', {
        'form': form,
        'tab': tab,
        'tabs': tabs,
        'page_obj': _paginate(request, base.filter(condition).order_by(*ordering)),
    })


def _decision_errors_to_form(form, error):
    field_map = {'verification_notes': 'notes', 'status': 'status',
                 'source_reference': 'source_reference', 'licence_expiry_date': 'licence_expiry_date'}
    if hasattr(error, 'error_dict'):
        for field, messages_ in error.message_dict.items():
            form.add_error(field_map.get(field), messages_)
    else:
        form.add_error(None, error.messages)


@administrator_required('verification')
def verification_detail(request, pk):
    record = get_object_or_404(
        ProfessionalVerification.objects.select_related('professional__user', 'checked_by'), pk=pk,
    )
    professional = record._get_professional()
    can_review = request.user.has_perm(ACTION_PERMISSIONS['review_verification'])
    is_open = record.status in OPEN_STATUSES

    form = VerificationDecisionForm(request.POST or None)
    if request.method == 'POST':
        check_action(request.user, 'review_verification')
        if not is_open:
            messages.error(request, 'This verification has already been decided and is part of the '
                                    'history. Start a new check instead.')
            return redirect('administration:verification-detail', pk=record.pk)
        if form.is_valid():
            data = form.cleaned_data
            try:
                with transaction.atomic():
                    record.record_decision(
                        status=data['status'], checked_by=request.user,
                        source_reference=data['source_reference'], notes=data['notes'],
                        licence_expiry_date=data['licence_expiry_date'],
                    )
                    audit.record(request.user, record, f'Recorded verification result: {record.get_status_display()}.')
            except ValidationError as error:
                _decision_errors_to_form(form, error)
            else:
                messages.success(request, f'Verification recorded as {record.get_status_display()}.')
                return redirect('administration:verification-detail', pk=record.pk)

    context = {
        'record': record,
        'professional': professional,
        'form': form if (is_open and can_review) else None,
        'is_open': is_open,
        'history': audit.history(record)[:20],
    }
    if professional:
        current_records = professional.verification_records.filter(
            registration_number=professional.registration_number,
            professional_council=professional.professional_council,
        )
        context.update({
            'state': verification_state(professional),
            'other_records': professional.verification_records.exclude(pk=record.pk)
                                         .select_related('checked_by').order_by('-created_at', '-pk'),
            'affiliations': professional.hospital_affiliations.select_related('hospital'),
            'services_offered': professional.service_assignments.select_related('service__category'),
            'can_open_new_check': can_review and not (
                current_records.open().exists() or is_professional_verified(professional)
            ),
        })
    return _render(request, 'administration/verification_detail.html', 'verification', context)


@require_POST
@administrator_required('verification')
def verification_new_check(request, professional_pk):
    """Open a new Pending check (verification.services.request_verification)."""
    check_action(request.user, 'review_verification')
    professional = get_object_or_404(ProfessionalProfile, pk=professional_pk)
    record = request_verification(professional)
    if record is None:
        messages.info(request, 'This professional already has an open check or a current verification.')
        return _redirect_back(request, reverse('administration:verifications'))
    audit.record(request.user, record, 'Opened a new verification check.')
    messages.success(request, 'A new verification check has been opened.')
    return redirect('administration:verification-detail', pk=record.pk)


# -- Hospitals and affiliations ----------------------------------------------------------


@administrator_required('hospitals')
def hospitals(request):
    form = HospitalFilterForm(request.GET)
    queryset = Hospital.objects.annotate(
        approved_professionals=Count('affiliations', filter=Q(affiliations__status=ApprovalStatus.APPROVED)),
        pending_affiliations=Count('affiliations', filter=Q(affiliations__status=ApprovalStatus.PENDING)),
    ).order_by('name')
    queryset = _search(queryset, form.value('q'), ('name', 'registration_number', 'district'))
    if district := form.value('district'):
        queryset = queryset.filter(district__iexact=' '.join(district.split()))
    if status := form.value('status'):
        queryset = queryset.filter(status=status)
    if facility_type := form.value('facility_type'):
        queryset = queryset.filter(facility_type=facility_type)
    return _render(request, 'administration/hospitals.html', 'hospitals', {
        'form': form,
        'page_obj': _paginate(request, queryset),
        'status_counts': stats.choice_counts(Hospital.objects.all(), 'status', ApprovalStatus.choices),
    })


@administrator_required('hospitals')
def hospital_detail(request, pk):
    hospital = get_object_or_404(Hospital, pk=pk)
    affiliations = list(
        hospital.affiliations.select_related('professional__user')
        .order_by('status', 'professional__user__last_name')
    )
    for affiliation in affiliations:
        affiliation.professional_verified = is_professional_verified(affiliation.professional)
    return _render(request, 'administration/hospital_detail.html', 'hospitals', {
        'hospital': hospital,
        'affiliations': affiliations,
        'history': audit.history(hospital)[:20],
    })


_REVIEW_ACTIONS = {'approve': 'Approved', 'reject': 'Rejected'}


@require_POST
@administrator_required('hospitals')
def hospital_review(request, pk):
    check_action(request.user, 'review_hospital')
    hospital = get_object_or_404(Hospital, pk=pk)
    action = request.POST.get('action')
    if action not in _REVIEW_ACTIONS:
        messages.error(request, 'Choose approve or reject.')
    else:
        try:
            with transaction.atomic():
                getattr(hospital, action)()  # Hospital.approve() / reject()
                audit.record(request.user, hospital, f'{_REVIEW_ACTIONS[action]} hospital registration.')
        except ValidationError as error:
            messages.error(request, f'{hospital} was not changed: {_error_text(error)}')
        else:
            messages.success(request, f'{hospital} has been {_REVIEW_ACTIONS[action].lower()}.')
    return _redirect_back(request, reverse('administration:hospital-detail', args=[hospital.pk]))


AFFILIATION_TABS = (
    ('pending', 'Pending', Q(status=ApprovalStatus.PENDING)),
    ('approved', 'Approved', Q(status=ApprovalStatus.APPROVED)),
    ('rejected', 'Rejected', Q(status=ApprovalStatus.REJECTED)),
    ('all', 'All', Q()),
)


@administrator_required('affiliations')
def affiliations(request):
    form = AffiliationFilterForm(request.GET)
    tab = request.GET.get('tab', 'pending')
    if tab not in {key for key, _, _ in AFFILIATION_TABS}:
        tab = 'pending'
    base = HospitalAffiliation.objects.select_related('hospital', 'professional__user')
    base = _search(base, form.value('q'), _prefixed('professional__user') + ['hospital__name'])
    tabs = [{'key': k, 'label': label, 'count': base.filter(c).count()} for k, label, c in AFFILIATION_TABS]
    condition = dict((k, c) for k, _, c in AFFILIATION_TABS)[tab]
    return _render(request, 'administration/affiliations.html', 'affiliations', {
        'form': form,
        'tab': tab,
        'tabs': tabs,
        'page_obj': _paginate(request, base.filter(condition).order_by('created_at', 'pk')),
    })


@require_POST
@administrator_required('affiliations')
def affiliation_review(request, pk):
    check_action(request.user, 'review_affiliation')
    affiliation = get_object_or_404(HospitalAffiliation.objects.select_related('hospital', 'professional__user'), pk=pk)
    action = request.POST.get('action')
    if action not in _REVIEW_ACTIONS:
        messages.error(request, 'Choose approve or reject.')
    else:
        try:
            with transaction.atomic():
                getattr(affiliation, action)()  # HospitalAffiliation.approve() / reject()
                audit.record(request.user, affiliation, f'{_REVIEW_ACTIONS[action]} affiliation request.')
        except ValidationError as error:
            messages.error(request, f'Affiliation not changed: {_error_text(error)}')
        else:
            messages.success(request, f'Affiliation of {affiliation} {_REVIEW_ACTIONS[action].lower()}.')
    return _redirect_back(request, reverse('administration:affiliations'))


# -- Service catalogue ---------------------------------------------------------------


@require_safe
@administrator_required('services')
def services(request):
    categories = ServiceCategory.objects.order_by('display_order', 'name').prefetch_related(
        Prefetch(
            'services',
            queryset=HomeCareService.objects.annotate(
                professional_count=Count('professional_assignments', distinct=True),
                appointment_count=Count('appointments', distinct=True),
            ).order_by('id'),
        )
    )
    return _render(request, 'administration/services.html', 'services', {'categories': categories})


def _set_active(request, obj, label):
    active = request.POST.get('active') == '1'
    if obj.is_active != active:
        with transaction.atomic():
            obj.is_active = active
            obj.save()  # validated by the model
            audit.record(request.user, obj, f'{"Activated" if active else "Deactivated"} {label}.')
        messages.success(request, f'{obj} {"activated" if active else "deactivated"}.')


@require_POST
@administrator_required('services')
def category_set_active(request, pk):
    check_action(request.user, 'change_category')
    _set_active(request, get_object_or_404(ServiceCategory, pk=pk), 'service category')
    return redirect('administration:services')


@require_POST
@administrator_required('services')
def service_set_active(request, pk):
    check_action(request.user, 'change_service')
    _set_active(request, get_object_or_404(HomeCareService, pk=pk), 'service')
    return redirect('administration:services')


# -- Appointments ------------------------------------------------------------------


@administrator_required('appointments')
def appointments(request):
    form = AppointmentFilterForm(request.GET)
    queryset = Appointment.objects.select_related(
        'patient__user', 'professional__user', 'service__category',
    ).order_by('-date', '-start_time', '-pk')
    text = form.value('q') or ''
    if text.strip().lstrip('#').isdigit():
        queryset = queryset.filter(pk=int(text.strip().lstrip('#')))
    else:
        queryset = _search(queryset, text, ('service__name', 'service__category__name', 'district'))
    queryset = _search(queryset, form.value('patient'), _prefixed('patient__user'))
    queryset = _search(queryset, form.value('professional'), _prefixed('professional__user'))
    if status := form.value('status'):
        queryset = queryset.filter(status=status)
    if date_from := form.value('date_from'):
        queryset = queryset.filter(date__gte=date_from)
    if date_to := form.value('date_to'):
        queryset = queryset.filter(date__lte=date_to)
    return _render(request, 'administration/appointments.html', 'appointments', {
        'form': form,
        'page_obj': _paginate(request, queryset),
        'status_counts': stats.appointment_status_summary(),
    })


def cancelling_administrator(appointment):
    """The administrator account that cancelled the appointment, from the admin log, if known."""
    if appointment.cancelled_by != CancelledBy.ADMINISTRATOR:
        return None
    entry = (
        audit.history(appointment)
        .filter(change_message__startswith=ADMIN_CANCELLATION_LOG_PREFIX)
        .first()
    )
    return entry.user if entry else None


@administrator_required('appointments')
def appointment_detail(request, pk):
    appointment = get_object_or_404(
        Appointment.objects.select_related(
            'patient__user', 'professional__user', 'service__category', 'slot',
        ),
        pk=pk,
    )
    can_cancel = (
        appointment.status in ACTIVE_STATUSES
        and request.user.has_perm(ACTION_PERMISSIONS['cancel_appointment'])
    )
    return _render(request, 'administration/appointment_detail.html', 'appointments', {
        'appointment': appointment,
        'cancelled_by_admin_user': cancelling_administrator(appointment),
        'cancel_form': CancelAppointmentForm() if can_cancel else None,
        'notifications': appointment.notifications.select_related('recipient').order_by('created_at', 'pk'),
        'history': audit.history(appointment)[:20],
    })


@require_POST
@administrator_required('appointments')
def appointment_cancel(request, pk):
    check_action(request.user, 'cancel_appointment')
    appointment = get_object_or_404(Appointment, pk=pk)
    form = CancelAppointmentForm(request.POST)
    if not form.is_valid():
        messages.error(request, 'Give a reason for cancelling this appointment.')
    else:
        try:
            administrator_cancel_appointment(request.user, appointment, form.cleaned_data['reason'])
        except ValidationError as error:
            messages.error(request, f'The appointment was not cancelled: {_error_text(error)}')
        else:
            messages.success(request, 'The appointment has been cancelled. The patient and the '
                                      'professional have been notified.')
    return redirect('administration:appointment-detail', pk=appointment.pk)


# -- Notifications (read-only) ---------------------------------------------------------


@require_safe
@administrator_required('notifications')
def notifications(request):
    form = NotificationFilterForm(request.GET)
    queryset = Notification.objects.select_related('recipient', 'appointment').order_by('-created_at', '-pk')
    queryset = _search(queryset, form.value('recipient'), _prefixed('recipient'))
    if notification_type := form.value('notification_type'):
        queryset = queryset.filter(notification_type=notification_type)
    if read := form.value('read'):
        queryset = queryset.filter(is_read=(read == 'read'))
    if date_from := form.value('date_from'):
        queryset = queryset.filter(created_at__date__gte=date_from)
    if date_to := form.value('date_to'):
        queryset = queryset.filter(created_at__date__lte=date_to)
    return _render(request, 'administration/notifications.html', 'notifications', {
        'form': form,
        'page_obj': _paginate(request, queryset),
    })


# -- Booking payments --------------------------------------------------------------------


@require_safe
@administrator_required('payments')
def payments(request):
    """Booking fees paid by mobile money. Read-only: payments are what MakyPay reported."""
    form = PaymentFilterForm(request.GET)
    queryset = BookingPayment.objects.select_related(
        'patient__user', 'professional__user', 'service', 'appointment',
    ).order_by('-created_at')
    if text := form.value('q'):
        reference = text.strip().upper().removeprefix('EDP-').lower()
        if len(reference) >= 4 and all(c in '0123456789abcdef' for c in reference):
            queryset = queryset.annotate(_reference=Cast('reference', CharField())).filter(
                Q(_reference__istartswith=reference) | Q(provider_uuid__istartswith=reference)
            )
        else:
            queryset = _search(queryset, text, _prefixed('patient__user') + ['phone_number'])
    if status := form.value('status'):
        queryset = queryset.filter(status=status)
    if form.value('attention'):
        queryset = queryset.filter(status=PaymentStatus.COMPLETED, appointment__isnull=True)
    if date_from := form.value('date_from'):
        queryset = queryset.filter(created_at__date__gte=date_from)
    if date_to := form.value('date_to'):
        queryset = queryset.filter(created_at__date__lte=date_to)
    # Sandbox (test) payments moved no money: they are listed but not counted.
    paid = BookingPayment.objects.filter(status=PaymentStatus.COMPLETED).exclude(provider_status='sandbox')
    return _render(request, 'administration/payments.html', 'payments', {
        'form': form,
        'page_obj': _paginate(request, queryset),
        'totals': {
            'paid_count': paid.count(),
            'paid_amount': sum(paid.values_list('amount', flat=True)),
            'needs_attention': paid.filter(appointment__isnull=True).count(),
        },
    })


# -- Reports -----------------------------------------------------------------------------


@administrator_required()
def reports(request):
    return _render(request, 'administration/reports.html', 'reports', {'report': stats.reports()})
