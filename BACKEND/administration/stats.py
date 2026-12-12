"""
Platform statistics for the dashboard overview and the reports page.

Every number is counted from the database at the time of the request; nothing
is estimated, cached or made up. "Verified" always comes from
verification.services (a current, unexpired Verified check of the
professional's present registration details), as everywhere else.
"""

from datetime import date

from django.db.models import Count
from django.db.models.functions import TruncMonth
from django.utils import timezone

from accounts.models import User
from appointments.models import Appointment, AppointmentStatus, CancelledBy
from hospitals.models import ApprovalStatus, Hospital, HospitalAffiliation
from professionals.models import ProfessionalProfile
from verification.models import OPEN_STATUSES, ProfessionalVerification, VerificationStatus
from verification.services import verified_professionals

TOP_SERVICES = 10


# -- Building blocks -----------------------------------------------------------


def with_shares(rows):
    """Add `pct` (share of the largest value, 0-100) to each row, for bar widths."""
    largest = max((row['value'] for row in rows), default=0)
    for row in rows:
        row['pct'] = round(row['value'] * 100 / largest) if largest else 0
    return rows


def last_months(count, today=None):
    """The first day of each of the last `count` months, oldest first, ending this month."""
    today = today or timezone.localdate()
    year, month = today.year, today.month
    months = []
    for _ in range(count):
        months.append(date(year, month, 1))
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return list(reversed(months))


def monthly_counts(queryset, field, months=12, today=None):
    """Rows of {label, value} counting `queryset` by month of `field` (local time)."""
    periods = last_months(months, today)
    counted = (
        queryset
        .filter(**{f'{field}__date__gte': periods[0]})
        .annotate(month=TruncMonth(field))
        .values('month')
        .annotate(total=Count('pk'))
    )
    totals = {row['month'].date() if hasattr(row['month'], 'date') else row['month']: row['total']
              for row in counted}
    return with_shares([
        {'label': period.strftime('%b %Y'), 'value': totals.get(period, 0)} for period in periods
    ])


def choice_counts(queryset, field, choices):
    """Rows of {key, label, value} for every choice, including those with no records."""
    totals = dict(queryset.values_list(field).annotate(total=Count('pk')).values_list(field, 'total'))
    return with_shares([
        {'key': value, 'label': label, 'value': totals.get(value, 0)} for value, label in choices
    ])


# -- Professionals and verification --------------------------------------------


def professionals_awaiting_verification():
    """Professionals with a Pending or Under Review check and no current verification."""
    return (
        ProfessionalProfile.objects
        .filter(verification_records__status__in=OPEN_STATUSES)
        .exclude(pk__in=verified_professionals().values('pk'))
        .distinct()
    )


def verification_summary():
    total = ProfessionalProfile.objects.count()
    verified = verified_professionals().count()
    awaiting = professionals_awaiting_verification().count()
    return {
        'professionals': with_shares([
            {'label': 'Currently verified', 'value': verified},
            {'label': 'Awaiting verification', 'value': awaiting},
            {'label': 'Not verified (rejected, expired or details changed)',
             'value': max(total - verified - awaiting, 0)},
        ]),
        'records': choice_counts(ProfessionalVerification.objects.all(), 'status', VerificationStatus.choices),
        'total_profiles': total,
    }


# -- Overview ------------------------------------------------------------------


def overview():
    """The headline figures on the dashboard overview."""
    users = User.objects.all()
    appointments = Appointment.objects.all()
    hospitals = Hospital.objects.all()
    return {
        'patients': users.filter(role=User.Role.PATIENT).count(),
        'professionals': users.filter(role=User.Role.HEALTHCARE_PROFESSIONAL).count(),
        'verified_professionals': verified_professionals().count(),
        'awaiting_verification': professionals_awaiting_verification().count(),
        'approved_hospitals': hospitals.filter(status=ApprovalStatus.APPROVED).count(),
        'pending_hospitals': hospitals.filter(status=ApprovalStatus.PENDING).count(),
        'pending_affiliations': HospitalAffiliation.objects.filter(status=ApprovalStatus.PENDING).count(),
        'appointments': appointments.count(),
        'pending_appointments': appointments.filter(status=AppointmentStatus.PENDING).count(),
        'completed_appointments': appointments.filter(status=AppointmentStatus.COMPLETED).count(),
    }


def appointment_status_summary():
    return choice_counts(Appointment.objects.all(), 'status', AppointmentStatus.choices)


def cancellation_summary():
    return choice_counts(
        Appointment.objects.filter(status=AppointmentStatus.CANCELLED), 'cancelled_by', CancelledBy.choices,
    )


def most_requested_services(limit=TOP_SERVICES):
    """Home healthcare services by number of appointment requests (any status)."""
    rows = (
        Appointment.objects
        .values('service__name', 'service__category__name')
        .annotate(total=Count('pk'))
        .order_by('-total', 'service__name')[:limit]
    )
    return with_shares([
        {'label': row['service__name'], 'category': row['service__category__name'], 'value': row['total']}
        for row in rows
    ])


def reports(months=12):
    users = User.objects.all()
    patients = users.filter(role=User.Role.PATIENT)
    professionals = users.filter(role=User.Role.HEALTHCARE_PROFESSIONAL)
    since = last_months(1)[0]
    return {
        'months': months,
        'patients': {
            'total': patients.count(),
            'active': patients.filter(is_active=True).count(),
            'this_month': patients.filter(date_joined__date__gte=since).count(),
            'by_month': monthly_counts(patients, 'date_joined', months),
        },
        'professionals': {
            'total': professionals.count(),
            'active': professionals.filter(is_active=True).count(),
            'this_month': professionals.filter(date_joined__date__gte=since).count(),
            'by_month': monthly_counts(professionals, 'date_joined', months),
        },
        'verification': verification_summary(),
        'hospitals': choice_counts(Hospital.objects.all(), 'status', ApprovalStatus.choices),
        'affiliations': choice_counts(HospitalAffiliation.objects.all(), 'status', ApprovalStatus.choices),
        'appointment_statuses': appointment_status_summary(),
        'cancellations': cancellation_summary(),
        'appointments_by_month': monthly_counts(Appointment.objects.all(), 'created_at', months),
        'top_services': most_requested_services(),
        'total_appointments': Appointment.objects.count(),
    }
